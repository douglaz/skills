#!/usr/bin/env python3
"""Check a run against the destination branch and optionally fast-forward it."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile


def require(ok, message):
    if not ok:
        raise SystemExit(message)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("rundir", type=Path)
parser.add_argument("remote")
parser.add_argument("branch")
parser.add_argument("--push", action="store_true")
parser.add_argument("--prune-repo", action="store_true", help="remove the checkout after a push")
parser.add_argument("--update-plan", type=Path, metavar="PLAN.md",
                    help="update Git and Tests in the plan's Snapshot after a push")
args = parser.parse_args()
if (args.prune_repo or args.update_plan) and not args.push:
    parser.error("--prune-repo and --update-plan require --push")
root = args.rundir.resolve()
repo = root / "repo"
records = root / "runs"
artifacts = (root / "target", repo / ".lake/build", repo / "node_modules/.cache")


def git(*command):
    result = subprocess.run(["git", "--no-replace-objects", *command], cwd=repo,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    require(result.returncode == 0, f"git {command[0]} failed")
    return result.stdout.decode().rstrip("\n")


def check_marker(name, expected):
    path = records / name
    require(path.is_file() and not path.is_symlink() and path.read_bytes() in
            (expected.encode(), (expected + "\n").encode()), f"missing or incorrect {name}")


require(repo.is_dir() and not repo.is_symlink() and not records.is_symlink(), "invalid run folder")
require(Path(git("rev-parse", "--show-toplevel")) == repo, "expected a checkout in repo/")
for path in artifacts:
    require(not path.is_symlink() and not path.parent.is_symlink(), f"unexpected build output link: {path}")
    require(not path.exists() or path.is_dir(), f"expected a build output directory: {path}")
require(not git("ls-files", "--", ".lake/build", "node_modules/.cache"),
        "tracked build output in a cleanup path")
require(not git("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"),
        "dirty checkout")
head = git("rev-parse", "--verify", "HEAD")
check_marker("DONE", head)
check_marker("GATE", f"{head} 0")

ref = "refs/heads/" + args.branch
git("check-ref-format", ref)
require(not args.remote.startswith("-"), "invalid remote")
remote = args.remote
if remote in git("remote").splitlines():
    urls = git("remote", "get-url", "--push", "--all", remote).splitlines()
    require(len(urls) == 1 and urls[0] == git("remote", "get-url", remote),
            "expected one matching fetch and push destination")
base, advertised = git("ls-remote", "--exit-code", "--refs", "--", remote, ref).split("\t")
require(advertised == ref, "unexpected remote branch")
git("merge-base", "--is-ancestor", base, head)

author = git("var", "GIT_AUTHOR_IDENT").rsplit(" ", 2)[0]
forbidden_name = re.compile(
    r"\b(?:ai|assistant|claude|anthropic|openai|codex|chatgpt|gpt-?[0-9][a-z0-9.-]*|llm|"
    r"grok|gemini|copilot|deepseek|cursor[ -](?:agent|composer|ide))\b", re.I)
forbidden_trailer = re.compile(
    r"^[ \t]*(?:co-authored-by|generated[ -]+with(?:[ \t]+|[ \t]*:)|"
    r"(?:[\w-]+-)?session(?:[-_][\w-]+|[ \t]+(?:id|url|uuid|link|ref))?[ \t]*:)",
    re.I | re.M)
commits = git("rev-list", f"{base}..{head}").splitlines()
for commit in commits:
    actual, message = git("show", "-s", "--format=%an <%ae>%n%B", commit).split("\n", 1)
    require(actual == author, f"unexpected author on {commit}")
    require(not (forbidden_name.search(message) or forbidden_trailer.search(message)),
            f"forbidden message on {commit}")

def plan_snapshot(path, git_line, tests_line):
    require(path.is_file() and not path.is_symlink(), "expected a regular plan file")
    require(not path.resolve().is_relative_to(root), "keep the plan outside the run folder")
    body = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in body else "\n"
    lines = body.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if line.rstrip() == "## Snapshot"]
    require(len(starts) == 1, "expected one ## Snapshot in the plan")
    start = starts[0] + 1
    end = next((index for index in range(start, len(lines))
                if re.match(r"^#{1,2} ", lines[index])), len(lines))
    for label, value in (("Git:", git_line), ("Tests:", tests_line)):
        value += newline
        matches = [index for index in range(start, end) if lines[index].startswith(label)]
        require(len(matches) <= 1, f"duplicate {label} line in Snapshot")
        if matches:
            lines[matches[0]] = value
        else:
            index = end
            while index > start and not lines[index - 1].strip():
                index -= 1
            if not lines[index - 1].endswith("\n"):
                lines[index - 1] += newline
            lines.insert(index, value)
            end += 1
    return "".join(lines).encode("utf-8")


def save_plan(path, content):
    with NamedTemporaryFile(dir=path.parent, prefix=".plan-", delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(content)
            output.close()
            temporary.chmod(path.stat().st_mode & 0o777)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


plan = None
if args.update_plan:
    count = f"{len(commits)} commit{'s' if len(commits) != 1 else ''}"
    branch_label = re.sub(r"[a-f0-9]{40,64}|(?<![a-z0-9])[a-f0-9]{7,39}(?![a-z0-9])",
                          "[commit]", args.branch, flags=re.I)
    plan = (f"Git: {branch_label} ({count} landed)", "Tests: Full gate passed (exit 0)")
    plan_snapshot(args.update_plan, *plan)

print(f"{ref} {base} -> {head}, {len(commits)} commits checked")
if args.push:
    git("push", "--no-follow-tags", "--", remote, f"{head}:{ref}")
    if plan is not None:
        save_plan(args.update_plan, plan_snapshot(args.update_plan, *plan))
    cleanup = (*artifacts, repo) if args.prune_repo else artifacts
    for path in cleanup:
        if path.exists():
            shutil.rmtree(path)
            print(f"Removed {path}")
else:
    print("Dry run. Use --push to land.")
