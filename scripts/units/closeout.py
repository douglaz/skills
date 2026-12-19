#!/usr/bin/env python3
"""Open, land, or file follow-ups for a committed cfastlane packet."""
import argparse
from contextlib import contextmanager, suppress
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from urllib.parse import urlsplit


HERE = Path(__file__).resolve().parent
PR = HERE.parents[1] / "skills/pr-with-codex-bot-review/scripts"

PR_FIELDS = "number,url,state,baseRefName,headRefName,headRefOid"
STATUS = ("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none")
REBASE = ("rebase", "--no-update-refs", "--no-autostash", "--no-fork-point", "--onto")


def run(*args, cwd=None, capture=False, binary=False, data=None, env=None, check=True):
    return subprocess.run(args, cwd=cwd, check=check, text=not binary, env=env,
                          stdin=subprocess.DEVNULL if data is None else None, input=data,
                          stdout=subprocess.PIPE if capture else None)


def read(*args, cwd=None):
    return run(*args, cwd=cwd, capture=True).stdout.strip()


def git(cwd, *args):
    return read("git", *args, cwd=cwd)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def clean(path):
    require(not git(path, *STATUS), f"dirty checkout: {path}")


def ref(branch):
    name = f"refs/heads/{branch}"
    read("git", "check-ref-format", name)
    require(not branch.startswith("-"), f"invalid branch: {branch}")
    return name


def valid_tip(value):
    require(re.fullmatch(r"[0-9a-f]{40}", value), f"expected a full commit ID, got {value!r}")
    return value


def save(path, content):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(content)
    temp.replace(path)


def gh_json(cwd, *args):
    return json.loads(read("gh", *args, cwd=cwd))


def repo_info(cwd, repo):
    return gh_json(cwd, "repo", "view", repo, "--json", "nameWithOwner,url,defaultBranchRef,isFork")


def default_branch(info):
    branch = info["defaultBranchRef"]["name"]
    ref(branch)
    return branch


def fetch_base(cwd, url, base):
    upstream = f"refs/remotes/upstream/{base}"
    git(cwd, "fetch", url + ".git", f"+{ref(base)}:{upstream}")
    return valid_tip(git(cwd, "rev-parse", "--verify", upstream))


def origin_info(cwd):
    urls = git(cwd, "remote", "get-url", "--push", "--all", "origin").splitlines()
    require(len(urls) == 1, "origin needs exactly one push URL")
    return repo_info(cwd, urls[0])


def check_push_branch(branch, base, forge, origin):
    require(branch not in (base, default_branch(forge), default_branch(origin)),
            f"refusing to push {branch}: it is the target or a default branch")


def existing_pr(cwd, repo, branch, origin):
    pulls = gh_json(cwd, "pr", "list", "-R", repo, "--state", "open", "--head", branch,
                    "--limit", "1000", "--json", PR_FIELDS + ",headRepository,headRepositoryOwner")
    # --head filters only on the unqualified ref; other forks can use the same branch name.
    matches = [pull for pull in pulls if pull["headRefName"] == branch
               and ((pull.get("headRepositoryOwner") or {}).get("login", "") + "/"
                    + (pull.get("headRepository") or {}).get("name", "")).lower() == origin.lower()]
    require(len(matches) <= 1, f"multiple open PRs from {origin}:{branch}")
    return matches[0] if matches else None


def check_pr(pull, base, branch, tip):
    require(pull["baseRefName"] == base and pull["headRefName"] == branch
            and pull["headRefOid"] == tip,
            f"PR {pull['number']} has a different target, branch or tip: {pull['url']}")


def publish(cwd, *, repo, origin, base, branch, tip, title, body, pull):
    if pull:
        print(f"Existing PR {pull['url']}", flush=True)
        check_pr(pull, base, branch, tip)
        return pull
    current_origin = origin_info(cwd)
    require(current_origin["nameWithOwner"].lower() == origin.lower(), "push repository changed")
    check_push_branch(branch, base, repo_info(cwd, repo), current_origin)
    run("git", "push", "--no-follow-tags", "origin", f"{tip}:{ref(branch)}", cwd=cwd)
    head = branch if origin.lower() == repo.lower() else f"{origin.split('/')[0]}:{branch}"
    url = read("gh", "pr", "create", "-R", repo, "--base", base, "--head", head,
               "--title", title, "--body-file", body, cwd=cwd)
    pull = gh_json(cwd, "pr", "view", url, "-R", repo, "--json", PR_FIELDS)
    check_pr(pull, base, branch, tip)
    require(pull["state"] == "OPEN", f"PR {url} is no longer open")
    print(f"PR {pull['url']}", flush=True)
    return pull


def same_patch(worktree, scratch, old_base, old_tip, new_base, new_tip):
    patch = run("git", "diff", "--binary", "--full-index", "--no-ext-diff", "--no-textconv",
                "--no-renames", "--ignore-submodules=none", old_base, old_tip,
                cwd=worktree, capture=True, binary=True).stdout
    env = dict(os.environ, GIT_INDEX_FILE=str(scratch / "index"))
    run("git", "read-tree", new_base, cwd=worktree, env=env)
    if patch:
        result = run("git", "apply", "--cached", "--binary", "--whitespace=nowarn",
                     cwd=worktree, env=env, data=patch, binary=True, check=False)
        require(result.returncode == 0, "reviewed patch does not apply unchanged to the new base")
    expected = run("git", "write-tree", cwd=worktree, env=env, capture=True).stdout.strip()
    require(git(worktree, "rev-parse", f"{new_tip}^{{tree}}") == expected and new_tip != new_base,
            "rebase changed or emptied the reviewed patch")


def protect_ignored_files(w, base, tip):
    # Git's rebase can overwrite ignored files at the new base or during replay.
    ignored = run("git", "ls-files", "--others", "--ignored", "--exclude-standard", "-z",
                  cwd=w, capture=True, binary=True).stdout.split(b"\0")[:-1]
    if not ignored:
        return
    ignored_dirs = set()
    for path in ignored:
        parent = path.rpartition(b"/")[0]
        while parent:
            ignored_dirs.add(parent)
            parent = parent.rpartition(b"/")[0]
    ignored = set(ignored)
    for tree in [base, *git(w, "log", "--format=%T", f"{base}..{tip}").splitlines()]:
        entries = run("git", "ls-tree", "-rtz", "--format=%(objectmode) %(path)", tree,
                      cwd=w, capture=True, binary=True).stdout.split(b"\0")[:-1]
        for entry in entries:
            mode, path = entry.split(b" ", 1)
            require(path not in ignored and (mode == b"040000" or path not in ignored_dirs),
                    f"rebase would overwrite ignored worktree path {os.fsdecode(path)!r}")


class Packet:
    def __init__(self, directory):
        self.dir = directory
        self.config = json.loads((directory / "config.json").read_text())
        self.worktree = Path(self.config["worktree"]).resolve()
        self.file = self.dir / "closeout.json"
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.gate = self.config.get("gate_command")
        self.drop = self.config.get("gate_path_drop")
        self.health = self.config.get("after_merge_command")
        for key, argv in (("gate_command", self.gate), ("after_merge_command", self.health)):
            require(argv is None or (isinstance(argv, list) and argv and
                    all(isinstance(arg, str) for arg in argv) and argv[0]), f"{key} needs a command array")
        if self.drop is not None:
            re.compile(self.drop)

    def record(self, **values):
        self.state.update(values)
        save(self.file, json.dumps(self.state, indent=2) + "\n")

    def open(self):
        w = self.worktree
        clean(w)
        branch = git(w, "symbolic-ref", "--short", "HEAD")
        reviewed = valid_tip((self.dir / "candidate").read_text().strip())
        old_base = valid_tip((self.dir / "base").read_text().strip())
        head = git(w, "rev-parse", "HEAD")
        repo = self.config.get("forge_repo") or git_repo(w)
        forge = repo_info(w, repo)
        repo = forge["nameWithOwner"]
        require(forge["isFork"] is False,
                "receiving repository is a fork; use the manual close-out for that target")
        origin = origin_info(w)
        base = self.config.get("base_branch") or default_branch(forge)
        check_push_branch(branch, base, forge, origin)
        main = next(iter(worktrees(w)))
        fresh_base = fetch_base(w, forge["url"], base)
        identity = dict(repo=repo, origin=origin["nameWithOwner"], base=base, branch=branch,
                        main=str(main), upstream=forge["url"], reviewed=reviewed, base_tip=fresh_base,
                        gate=self.gate, path_drop=self.drop)
        title = (self.dir / "commit-subject.txt").read_text().strip()
        body = self.dir / "pr-body.md"
        require(title and body.is_file(), "write commit-subject.txt and pr-body.md before opening the PR")
        require(self.dir != w and w not in self.dir.parents and
                main not in self.dir.parents and self.dir != main,
                "packet and unit directories must be outside the checkouts")
        require(re.fullmatch(r"[/A-Za-z0-9._@+=,:-]+", str(self.dir)),
                "packet path cannot be used by launch-unit.sh")
        if self.state:
            require(all(self.state[key] == value for key, value in identity.items()),
                    "packet, gate configuration or upstream base changed after opening began")
            tip = valid_tip(self.state["tip"])
            require(head == tip, "packet HEAD moved since it was recorded")
        else:
            require(head == reviewed, "packet HEAD differs from close.py candidate")
            git(w, "merge-base", "--is-ancestor", old_base, reviewed)
            tip = reviewed
            if old_base != fresh_base:
                tip = self.prove_rebase(old_base, reviewed, fresh_base)

        pull = existing_pr(w, repo, branch, origin["nameWithOwner"])
        if pull:
            check_pr(pull, base, branch, tip)
        if "pr" in self.state:
            require(pull is not None and pull["number"] == self.state["pr"],
                    "recorded pull request is no longer open")
        self.check_range(fresh_base, tip, head)
        require(fetch_base(w, forge["url"], base) == fresh_base,
                "upstream base moved during preparation; refresh the packet before pushing")
        if head != tip:
            expected = tip
            tip = self.rebase(old_base, fresh_base, branch, head, expected)
            if tip != expected:
                self.check_range(fresh_base, tip, tip)
        clean(w)
        require(git(w, "symbolic-ref", "HEAD") == ref(branch) and git(w, "rev-parse", "HEAD") == tip,
                "packet checkout changed while preparing the PR")
        self.record(**identity, tip=tip)
        pull = publish(w, repo=repo, origin=origin["nameWithOwner"], base=base, branch=branch,
                       tip=tip, title=title, body=body, pull=pull)
        self.record(pr=pull["number"], pr_url=pull["url"])
        save(self.dir / "pr", f"{pull['number']}\n{tip}\n")
        self.start_units()

    def prove_rebase(self, old_base, reviewed, fresh_base):
        w = self.worktree
        with self.temporary_checkout(reviewed) as checkout:
            result = run("git", *REBASE, fresh_base, old_base,
                         cwd=checkout, check=False)
            require(result.returncode == 0, "rebase failed; packet worktree was left at its original tip")
            tip = git(checkout, "rev-parse", "HEAD")
            same_patch(w, checkout.parent, old_base, reviewed, fresh_base, tip)
        return tip

    def rebase(self, old_base, fresh_base, branch, original, expected):
        w = self.worktree
        tree = git(w, "rev-parse", f"{expected}^{{tree}}")
        protect_ignored_files(w, fresh_base, expected)
        for name in ("rebase-merge", "rebase-apply"):
            path = git(w, "rev-parse", "--path-format=absolute", "--git-path", name)
            require(not Path(path).exists(), "a rebase is already in progress in the packet worktree")
        clean(w)
        require(git(w, "symbolic-ref", "HEAD") == ref(branch)
                and git(w, "rev-parse", "HEAD") == original,
                "packet checkout changed while preparing the rebase")
        result = run("git", *REBASE, fresh_base, old_base, cwd=w, check=False)
        try:
            require(result.returncode == 0, "Git refused the packet rebase")
            tip = git(w, "rev-parse", "HEAD")
            require(git(w, "symbolic-ref", "HEAD") == ref(branch)
                    and git(w, "rev-parse", "HEAD^{tree}") == tree
                    and tip != fresh_base and git(w, "merge-base", tip, fresh_base) == fresh_base,
                    "packet rebase result differs from the isolated rebase")
            clean(w)
        except (ValueError, subprocess.CalledProcessError) as error:
            run("git", "rebase", "--abort", cwd=w, check=False)
            raise ValueError(f"{error}; inspect the packet checkout before trying again") from error
        print(f"Rebased onto {fresh_base} with unchanged patch", flush=True)
        return tip

    @contextmanager
    def temporary_checkout(self, tip):
        with tempfile.TemporaryDirectory(prefix="prepare-", dir=self.dir) as tmp:
            checkout = Path(tmp) / "checkout"
            result = run("git", "worktree", "add", "--detach", checkout, tip, cwd=self.worktree,
                         capture=True, check=False)
            try:
                require(result.returncode == 0 and git(checkout, "rev-parse", "HEAD") == tip,
                        "could not create the isolated checkout")
                yield checkout
            finally:
                if checkout in worktrees(self.worktree):
                    git(self.worktree, "worktree", "remove", "--force", checkout)

    def check_range(self, base, tip, head):
        cfg = self.dir / "commit-check.json"
        if cfg.exists():
            config = json.loads(cfg.read_text())
            worktree = Path(config["worktree"]).resolve()
            require(worktree == self.worktree, "commit-check.json names a different checkout")
            if tip == head:
                run(sys.executable, "-I", HERE / "check-commit-range.py", cfg, base)
            else:
                with self.temporary_checkout(tip) as checkout:
                    config["worktree"] = str(checkout)
                    copy = checkout.parent / cfg.name
                    copy.write_text(json.dumps(config))
                    run(sys.executable, "-I", HERE / "check-commit-range.py", copy, base)

    def watch_repo(self):
        # GH_REPO also overrides any default repository selected by a clone's remotes.
        host = urlsplit(self.state["upstream"]).hostname
        return f"{host}/{self.state['repo']}" if host else self.state["repo"]

    def unit_dir(self, kind):
        return self.dir / self.state[f"{kind}_dir"]

    def start_units(self):
        if self.gate:
            self.start("gate", self.gate)
        if "watch_dir" not in self.state:
            self.record(ci_watch=True)
        self.start("watch", [shutil.which("env"), "GH_REPO=" + self.watch_repo(), PR / "pr-watch",
                             str(self.state["pr"]), "--repo", self.state["repo"], "--tip", self.state["tip"]])

    def start(self, kind, command):
        if f"{kind}_dir" not in self.state:
            directory = Path(tempfile.mkdtemp(prefix=f"{kind}-", dir=self.dir))
            checkout = directory / "checkout"
            try:
                clone_at(self.worktree, checkout, self.state["tip"])
            except (OSError, ValueError, subprocess.SubprocessError):
                shutil.rmtree(directory)
                raise
            self.record(**{f"{kind}_dir": directory.name})
        directory = self.unit_dir(kind)
        print(f"Wait for {kind}: {directory}", flush=True)
        if self.state.get(f"{kind}_started"):
            return
        require(not (directory / "unit").exists(),
                f"{kind} launch status is uncertain; inspect {directory} before retrying")
        checkout = directory / "checkout"
        if kind == "gate":
            program, *args = command
            # systemd-run resolves the executable before applying the working directory.
            if "/" in program and not os.path.isabs(program):
                command = [os.path.join(checkout, program), *args]
            if self.drop is not None:
                path = ":".join(p for p in os.environ["PATH"].split(":") if not re.search(self.drop, p))
                if "=" in command[0] and os.path.isabs(command[0]):
                    # env would parse this executable path as a variable assignment.
                    command = ["/bin/sh", "-c", 'exec "$@"', "sh", *command]
                command = [shutil.which("env"), f"PATH={path}", *command]
        env = dict(os.environ, FASTLANE_CWD=str(checkout))
        run(HERE / "launch-unit.sh", "--kind", "other", "cfastlane-" + directory.name,
            directory, "--", *command, env=env)
        self.record(**{f"{kind}_started": True})

    def require_success(self, kind):
        require(self.state.get(f"{kind}_started"), f"{kind} was not launched")
        directory = self.unit_dir(kind)
        path = directory / "exit"
        require(path.is_file() and path.read_text().split() == ["success", "exited", "0"],
                f"{kind} has no successful exit: {path}")

    def check_detached_holds(self, repo, repairs):
        if "detached_state" not in self.config:
            require(not repairs, "--repairs requires detached_state. There are no configured holds to repair.")
            return
        state = self.config["detached_state"]
        require(isinstance(state, str) and Path(state).is_absolute(),
                "detached_state must be an absolute directory path")
        state = str(Path(state).resolve())
        script = HERE / "detached.py"
        result = run(sys.executable, "-I", script, "--state", state, "holds", "--repo", repo, "--ids",
                     capture=True, check=False)
        open_holds = result.stdout.splitlines()
        require(result.returncode == (3 if open_holds else 0)
                and all(re.fullmatch(r"[0-9a-f]{32}", hold) for hold in open_holds),
                f"could not read detached run holds for {repo}")
        invalid = [hold for hold in repairs if hold not in open_holds]
        blocking = [hold for hold in open_holds if hold not in repairs]
        problems = []
        if invalid:
            problems.append(f"No open detached run hold for {repo}: {', '.join(map(repr, invalid))}.")
        if blocking:
            problems.append(f"Detached run holds block landing for {repo}: {', '.join(blocking)}. "
                            "For a repair PR, pass --repairs ID[,ID...] with the hold IDs it repairs.")
        require(not problems, " ".join(problems))
        return state

    def check_recorded_repairs(self, repairs):
        require(repairs is None or set(repairs) == set(self.state.get("repairs", [])),
                "--repairs does not match the hold IDs recorded for the merge request: "
                + ", ".join(map(repr, repairs or [])))

    def release_repair_holds(self, pr):
        state = self.state
        if not state.get("repairs") or state.get("repair_releases_attempted"):
            return
        merge = state.get("merge_commit")
        reason = f"Repair landed in PR {pr} at {merge or 'MERGE_COMMIT'}"
        for hold in state["repairs"]:
            command = [sys.executable, "-I", str(HERE / "detached.py"), "--state", state["repair_state"],
                       "release", hold, "--reason", reason]
            failure = "replace MERGE_COMMIT with the PR's merge commit"
            if merge:
                try:
                    run(*command)
                except (OSError, subprocess.CalledProcessError) as error:
                    failure = (f"release exited {error.returncode}"
                               if isinstance(error, subprocess.CalledProcessError) else str(error))
                else:
                    continue
            print(f"Could not release detached run hold {hold} ({failure}). "
                  f"To finish, run {shlex.join(command)}", file=sys.stderr)
        self.record(repair_releases_attempted=True)

    def land(self, wait, repairs=None):
        state = self.state
        require(state.get("pr"), "open and wait on the packet's pull request first")
        require(state["gate"] == self.gate and state["path_drop"] == self.drop,
                "gate configuration changed since opening")
        repo, pr, tip = state["repo"], str(state["pr"]), state["tip"]
        base, branch = state["base"], state["branch"]
        main, w = Path(state["main"]), self.worktree
        evidence = self.dir / f"gate-{pr}.json"
        require(not state.get("filed"), "follow-ups already published")
        if state.get("accepted") or state.get("confirmed"):
            self.check_recorded_repairs(repairs)
        if not state.get("confirmed"):
            if self.gate:
                self.require_success("gate")
                require(git(self.unit_dir("gate") / "checkout", "rev-parse", "HEAD") == tip,
                        "gate checkout is no longer at the recorded tip")
            watch = self.unit_dir("watch")
            if not state.get("ci_watch"):
                # The current watcher is read-only. Retire a legacy watcher before using its checkout.
                require((watch / "exit").is_file(), f"stop the previous watch before landing: {watch}")
            self.check_landing_checkouts(main, w, base, branch, tip)
            if not state.get("accepted"):
                self.request_merge(main, watch / "checkout", evidence, repairs)
            else:
                print(f"Merge request already accepted. Gate evidence: {evidence}", flush=True)
            confirm = (PR / "confirm-landing", repo, pr, tip, "--expected-base", base, "--wait", str(wait))
            if state.get("repairs"):
                result = run(*confirm, cwd=main, capture=True, check=False)
                print(result.stdout, end="", flush=True)
                result.check_returncode()
                confirmed = git(main, "rev-parse", "HEAD")
                # The confirmation reports the verified merge commit separately from the base tip.
                summary = result.stdout.strip().rpartition("\n")[2]
                match = re.fullmatch(rf"{re.escape(base)} at {confirmed}; "
                                     rf"landed tree at ([0-9a-f]{{40}}) equals reviewed tip {tip}", summary)
                self.record(confirmed=confirmed, merge_commit=match[1] if match else None)
            else:
                run(*confirm, cwd=main)
                self.record(confirmed=git(main, "rev-parse", "HEAD"))
        else:
            clean(main)
            require(git(main, "symbolic-ref", "HEAD") == ref(base)
                    and git(main, "rev-parse", "HEAD") == state["confirmed"],
                    "main checkout moved after confirmation; inspect before continuing cleanup")

        self.release_repair_holds(pr)
        if w != main and w.exists():
            removable(w)
            require(git(w, "symbolic-ref", "HEAD") == ref(branch)
                    and git(w, "rev-parse", "HEAD") == tip
                    and w in worktrees(main), "packet worktree moved; refusing to remove it")
            run("git", "worktree", "remove", w, cwd=main)
        branch_removed = branch == base or remove_packet_branch(main, branch, tip)
        for kind in ("gate", "watch"):
            if f"{kind}_dir" in state:
                checkout = self.unit_dir(kind) / "checkout"
                if checkout.exists():
                    shutil.rmtree(checkout)
        if not state.get("healthy"):
            if self.health:
                rc = run(*self.health, cwd=main, check=False).returncode
                print(f"After-merge command exited {rc}", flush=True)
                if rc:
                    return rc
            self.record(healthy=True)
        if not branch_removed:
            return 1
        print(f"Landed PR {pr}; gate evidence: {evidence}", flush=True)
        return 0

    def check_landing_checkouts(self, main, w, base, branch, tip):
        clean(main)
        clean(w)
        current = git(main, "symbolic-ref", "HEAD")
        resumed_at_base = main == w and self.state.get("accepted") and current == ref(base)
        expected = branch if main == w and not resumed_at_base else base
        require(current == ref(expected), f"main checkout must be on {expected}")
        require((resumed_at_base or git(w, "symbolic-ref", "HEAD") == ref(branch))
                and git(w, "rev-parse", "--verify", ref(branch)) == tip and w in worktrees(main),
                "packet checkout is not on its recorded branch and tip")
        if main != w:
            removable(w)
        require(all(name != base or path == main for path, name in worktrees(main).items()),
                f"{base} is checked out in another worktree")
        upstream = fetch_base(main, self.state["upstream"], base)
        if git(main, "branch", "--list", base):
            git(main, "merge-base", "--is-ancestor", ref(base), upstream)

    def gate_verdict(self, evidence, *, previously_merged=False):
        with suppress(OSError, ValueError):
            gate = json.loads(evidence.read_text())
            if (isinstance(gate, dict) and gate.get("repo") == self.state["repo"]
                    and gate.get("tip") == self.state["tip"]):
                if previously_merged and gate.get("verdict") == "NO_PENDING_EVIDENCE":
                    return "ADMITTED"
                if gate.get("pr") == self.state["pr"] and gate.get("base") == self.state["base"]:
                    return gate.get("verdict")

    def request_merge(self, main, checkout, evidence, repairs=None):
        state = self.state
        attempted = state.get("merge_attempted")
        if attempted:
            # An earlier request may be queued even while the PR still appears open.
            self.check_recorded_repairs(repairs)
            repairs = state.get("repairs", [])
        pr = str(state["pr"])
        pull = gh_json(main, "pr", "view", pr, "-R", state["repo"], "--json", PR_FIELDS)
        check_pr(pull, state["base"], state["branch"], state["tip"])
        if pull["state"] == "MERGED" and attempted and evidence.is_file():
            require(self.gate_verdict(evidence, previously_merged=True) == "ADMITTED",
                    "previous merge attempt lacks matching gate admission")
            print(f"PR already merged after the previous request. Gate evidence: {evidence}", flush=True)
            self.record(accepted=True)
            return
        require(pull["state"] == "OPEN", f"PR is {pull['state']}; inspect the merge evidence")
        clean(checkout)
        require(git(checkout, "rev-parse", "HEAD") == state["tip"], "watch checkout moved")
        repairs = repairs or []
        repair_state = self.check_detached_holds(state["repo"], repairs)
        if attempted and repairs:
            require(repair_state == state["repair_state"], "detached_state changed since the merge request")
        # Run from an ordinary clone so gh can delete its local branch without touching
        # the linked packet worktree or switching the main checkout.
        self.record(merge_attempted=True, repairs=repairs, repair_state=repair_state)
        attempt_evidence = evidence
        if attempted and self.gate_verdict(evidence, previously_merged=True) == "ADMITTED":
            attempt_evidence = evidence.with_suffix(".retry.json")
        with attempt_evidence.open("w") as out:
            result = subprocess.run([PR / "gate-and-merge", state["repo"], pr, state["tip"]],
                                    cwd=checkout, stdout=out, stdin=subprocess.DEVNULL,
                                    env=dict(os.environ, GH_REPO=self.watch_repo()))
        verdict = self.gate_verdict(attempt_evidence)
        if attempt_evidence != evidence and verdict == "ADMITTED":
            attempt_evidence.replace(evidence)
            attempt_evidence = evidence
        print(f"gate-and-merge exited {result.returncode}; gate evidence: {attempt_evidence}", flush=True)
        # These exits come from admission, before the merge request.
        refused = result.returncode in (3, 5, 8) or (result.returncode == 1 and verdict == "BLOCKED")
        if not attempted and refused:
            # The gate refused before contacting the forge to merge. A later refusal
            # cannot rule out a request from an earlier, unacknowledged attempt.
            self.record(merge_attempted=False, repairs=[], repair_state=None)
        result.check_returncode()
        self.record(accepted=True)

    def file_followups(self):
        followups = self.dir / "followups.md"
        filer = HERE / "file-followups.py"
        parse = runpy.run_path(str(filer))["entries_from"]
        if not followups.exists() or not parse(followups):
            print("No follow-ups to file")
            return
        state = self.state
        require(state.get("healthy"), "confirm landing and finish the after-merge command before filing")
        if state.get("filed"):
            print(f"Existing tracker PR {state['filed']}")
            return
        w = Path(state["main"])
        base, repo = state["base"], state["repo"]
        branch = f"chore/{self.config['name']}-followups"
        ref(branch)
        clean(w)
        require(git(w, "symbolic-ref", "HEAD") == ref(base)
                and git(w, "rev-parse", "HEAD") == state["confirmed"],
                "main checkout is not on the confirmed base")
        forge, origin = repo_info(w, repo), origin_info(w)
        check_push_branch(branch, base, forge, origin)
        require(fetch_base(w, forge["url"], base) == state["confirmed"],
                "base advanced; re-evaluate the follow-ups at the new base before filing")
        require(not existing_pr(w, repo, branch, origin["nameWithOwner"]),
                "a tracker PR already exists for this branch; inspect it before filing")
        title = f"chore(beads): file review follow-ups from #{state['pr']}"
        body = self.dir / "followups-pr-body.md"
        save(body, f"File the review follow-ups from {state['pr_url']}.\n")
        run("git", "switch", "-c", branch, state["confirmed"], cwd=w)
        location = read("br", "--no-auto-flush", "--no-auto-import", "where", "--json", cwd=w)
        export = Path(json.loads(location)["jsonl_path"])
        require(export.is_absolute() and w in export.resolve().parents,
                "Beads export must be inside the main checkout")
        relative = str(export.relative_to(w))
        git(w, "--literal-pathspecs", "ls-files", "--error-unmatch", "--", relative)
        run(sys.executable, "-I", filer, followups, cwd=w)
        changed = changed_paths(w)
        if not changed:
            run("git", "switch", base, cwd=w)
            run("git", "branch", "-d", branch, cwd=w)
            print("No tracker changes to publish")
            return
        require(changed == {relative}, "filing changed paths other than the tracker export; inspect the branch")
        require(git(w, "symbolic-ref", "HEAD") == ref(branch)
                and git(w, "rev-parse", "HEAD") == state["confirmed"],
                "tracker checkout moved while filing; inspect the branch")
        reviewed_export = export.read_bytes()
        run("git", "--literal-pathspecs", "add", "--", relative, cwd=w)
        run("git", "--no-pager", "diff", "--cached", "--", relative, cwd=w)
        run("git", "--literal-pathspecs", "commit", "--only", "-m", title, "--", relative, cwd=w)
        tip = git(w, "rev-parse", "HEAD")
        require(git(w, "rev-list", "--parents", "-n", "1", tip).split() == [tip, state["confirmed"]]
                and diff_paths(w, "HEAD^", "HEAD") == {relative},
                "tracker commit has unexpected parents or paths; inspect before pushing")
        committed = run("git", "cat-file", "blob", f"{tip}:{relative}", cwd=w,
                        capture=True, binary=True).stdout
        require(committed == reviewed_export, "committed tracker export differs from the filed export")
        clean(w)
        run("git", "--no-pager", "show", "--stat", tip, cwd=w)
        pull = existing_pr(w, repo, branch, origin["nameWithOwner"])
        tracker_pr = publish(w, repo=repo, origin=origin["nameWithOwner"], base=base,
                             branch=branch, tip=tip, title=title, body=body, pull=pull)
        self.record(filed=tracker_pr["url"])


def git_repo(w):
    return read("gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner", cwd=w)


def removable(w):
    clean(w)
    require(not Path(git(w, "rev-parse", "--path-format=absolute", "--git-path", "locked")).exists(),
            f"packet worktree is locked: {w}")
    modules = Path(git(w, "rev-parse", "--path-format=absolute", "--git-path", "modules"))
    gitlinks = [entry.partition("\t")[2] for entry in git(w, "ls-files", "--stage", "-z").split("\0")
                if entry.startswith("160000 ")]
    require(not modules.is_dir() and not any((w / path / ".git").exists() for path in gitlinks),
            f"packet worktree has initialized submodules: {w}")
    require(not git(w, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"),
            f"ignored files in {w}; move them out before removing the packet worktree")


def worktrees(w):
    result = {}
    for item in git(w, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        lines = item.split("\0")
        if lines[0].startswith("worktree "):
            path = Path(lines[0].removeprefix("worktree "))
            result[path] = next((line.removeprefix("branch refs/heads/") for line in lines
                                 if line.startswith("branch refs/heads/")), None)
    return result


def branch_worktree(w, branch, branch_ref):
    for path, checked_out in worktrees(w).items():
        if checked_out == branch:
            return path
        git_dir = Path(git(path, "rev-parse", "--absolute-git-dir"))
        # The worktree listing reports a detached HEAD during bisect and rebase.
        for filename, name, stride in (("BISECT_START", branch, 1),
                                       ("rebase-apply/head-name", branch_ref, 1),
                                       ("rebase-merge/head-name", branch_ref, 1),
                                       ("rebase-merge/update-refs", branch_ref, 3)):
            with suppress(FileNotFoundError):
                if name in (git_dir / filename).read_text().splitlines()[::stride]:
                    return path
    return None


def remove_packet_branch(w, branch, tip):
    branch_ref = ref(branch)
    local = run("git", "show-ref", "--verify", "--quiet", branch_ref, cwd=w, check=False)
    if local.returncode == 1:
        return True
    try:
        local.check_returncode()
        occupied = branch_worktree(w, branch, branch_ref)
    except (OSError, UnicodeError, subprocess.CalledProcessError) as error:
        print(f"Cannot check worktree occupancy for {branch}; leaving branch in place: {error}", file=sys.stderr)
        return False
    if occupied is not None:
        print(f"{branch} is in use by worktree {occupied}; leaving branch in place", file=sys.stderr)
        return False
    deleted = run("git", "update-ref", "--no-deref", "-d", branch_ref, tip, cwd=w, check=False)
    if deleted.returncode == 0:
        return True
    current = run("git", "rev-parse", "--verify", "--quiet", branch_ref,
                  cwd=w, capture=True, check=False).stdout.strip()
    if current and current != tip:
        print(f"{branch} moved to {current}; leaving branch in place", file=sys.stderr)
    else:
        print(f"Git refused to delete {branch}; inspect {branch_ref}", file=sys.stderr)
    return False


def clone_at(source, checkout, tip):
    git(source, "clone", "--no-local", "--no-checkout", "--", source, checkout)
    # Keep the source checkout's fetch remotes for commands run in the clone.
    git(checkout, "remote", "remove", "origin")
    for remote in git(source, "remote").splitlines():
        url = git(source, "remote", "get-url", remote)
        if "://" not in url and ":" not in url:
            url = str((source / url).resolve())
        git(checkout, "remote", "add", remote, url)
    git(checkout, "checkout", "--detach", tip)
    clean(checkout)


def diff_paths(w, *revision):
    output = git(w, "diff", "--name-only", "--no-renames", "--ignore-submodules=none", "-z", *revision)
    return set(output.split("\0")) - {""}


def changed_paths(w):
    untracked = git(w, "ls-files", "--others", "--exclude-standard", "-z")
    return diff_paths(w, "HEAD") | (set(untracked.split("\0")) - {""})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packet", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("open")
    land = commands.add_parser("land")
    land.add_argument("--wait", type=int, default=600, help="seconds to wait for the merge to land")
    land.add_argument("--repairs", action="append", metavar="ID[,ID...]",
                      help="open detached-run hold IDs the PR repairs")
    commands.add_parser("file")
    args = parser.parse_args()
    if args.command == "land" and args.wait <= 0:
        parser.error("--wait must be positive")
    directory = args.packet.resolve()
    try:
        with (directory / "closeout.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            packet = Packet(directory)
            if args.command == "open":
                return packet.open()
            if args.command == "land":
                repairs = None
                if args.repairs is not None:
                    ids = [hold.strip() for value in args.repairs for hold in value.split(",")]
                    repairs = list(dict.fromkeys(ids))
                return packet.land(args.wait, repairs)
            return packet.file_followups()
    except (OSError, ValueError, KeyError, TypeError, re.error, subprocess.SubprocessError) as error:
        print(f"closeout {args.command}: {error}", file=sys.stderr)
        return getattr(error, "returncode", 1)


if __name__ == "__main__":
    sys.exit(main())
