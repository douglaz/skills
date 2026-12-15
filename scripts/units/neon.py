#!/usr/bin/env python3
"""neon.py SEAT_DIR [--web-search] [--workspace PATH] [OPEN_FOLDER...] -- CMD [ARGS...]

Run one headless `agy --output-format json` call for the neon seat and print its response.
SEAT_DIR gets agy.json (the CLI's raw stdout) and, when the CLI refused something, denied-actions.
agy exits 0 even when it denied an action, sometimes with an empty response, so an empty or
missing response is a failed seat (exit 1). A failed command keeps its exit status; signed out,
agy exits 1 after about 60 seconds with status ERROR and an error field, which stderr repeats.

Before CMD runs, SEAT_DIR gets neon-settings.json, which CMD passes to agy's --settings: Default
agent mode, reads open outside the workspace, and deny rules for commands, file writes, MCP tools
and reading the no-read locations of this process's home (the one agy runs with): every hidden
entry (~/.claude, ~/.codex, ~/.grok, ~/.gemini, ~/.ssh and every other ~/.*, where model configs
and credential files live) except the installed skills (~/.claude/skills and the folders its
entries link to) and the OPEN_FOLDERs (the worktree and the folder selected for the brief; one at
or above home opens nothing), plus where a link inside those entries leads outside home. agy 1.5.13 checks
a read_file rule against the file's resolved path, by whole path components, lets a deny beat any
allow and matches no wildcards, so each rule names one resolved path, and a hidden entry that
holds an open folder is denied entry by entry around it. When the rules cannot be built (a home
or installed skills folder that cannot be listed) CMD never runs and the exit is 1.
Reads by path outside the workspace with these settings were checked on agy 1.5.27.
review.sh checks for agy 1.5.27 before probing in internal mode and passes --web-search only to
the internal reader. The option sets toolPermission to always-proceed, so search and agy's generic
tools run unasked. URL fetch, download, execution and privilege escalation are also denied.
Probes and external readers use Default permissions, which leave web search subject to approval.
In external mode only CMD runs inside the workspace. The wrapper removes it when the seat ends,
leaving the unit's working directory available to record its exit. --remove-workspace SEAT_DIR PATH
does the same for a workspace refused before launch.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

DENY = ["command(*)", "write_file(*)", "mcp(*)"]
WEB_SEARCH_DENY = ["read_url(*)", "download_url(*)", "execute_url(*)", "escalate_admin(*)"]


def within(path, folder):
    """path is folder or under it."""
    return path == folder or folder in path.parents


def closed_paths(open_folders):
    """The resolved paths neon may not read: the home's hidden entries, around the open folders."""
    home = Path(os.path.expanduser("~"))
    homes = (home, home.resolve())
    skills = home / ".claude" / "skills"
    roots = {Path(folder).resolve() for folder in open_folders}
    if skills.is_dir():
        roots.add(skills.resolve())
        roots.update((skills / name).resolve() for name in os.listdir(skills))
    # Reads are open anyway; a folder at or above home (a brief kept in ~) must not open its hidden entries.
    roots = {root for root in roots if not any(within(folder, root) for folder in homes)}
    hidden = [home / name for name in sorted(os.listdir(home)) if name.startswith(".")]
    closed = []

    def walk(path):
        if any(within(path, root) for root in roots):
            return
        if not any(within(root, path) for root in roots):
            closed.append(path)
            return
        try:
            names = sorted(os.listdir(path))
        except OSError:
            closed.append(path)  # cannot go around what cannot be listed
            return
        for name in names:
            # A rule on a link's own path matches nothing; the scan below handles where it leads.
            if not (path / name).is_symlink():
                walk(path / name)

    open_paths = {str(root) for root in roots}

    def scan(path):
        """Deny where links inside a hidden entry lead outside home (a key kept in /run or /mnt).
        path is resolved and descends one folder at a time, so it meets an open folder itself first."""
        if path in open_paths:
            return
        try:
            with os.scandir(path) as listing:
                entries = sorted(listing, key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            if entry.is_symlink():
                # In home, a hidden target is denied above and a visible one is read by its own path, as
                # every seat may; a target holding home or an open folder would close what is open.
                target = Path(entry.path).resolve()
                if not any(within(target, folder) or within(folder, target) for folder in (*homes, *roots)) \
                        and target not in closed:
                    closed.append(target)
            elif entry.is_dir(follow_symlinks=False):
                scan(entry.path)

    for entry in hidden:
        target = entry.resolve()
        if not any(within(folder, target) for folder in homes):  # a link to / or above home holds no secret
            walk(target)
    for entry in hidden:
        target = entry.resolve()  # a linked entry (~/.ssh -> ~/dotfiles/ssh) is scanned where it leads
        if target.is_dir() and not any(within(folder, target) for folder in homes) \
                and not any(within(target, root) for root in roots):
            scan(str(target))
    return closed


def remove_workspace(seat, workspace):
    result = "removed"
    try:
        if not re.fullmatch(r"/tmp/fastlane-neon-ws\.[A-Za-z0-9]{6}", workspace):
            raise ValueError("workspace path does not match /tmp/fastlane-neon-ws.XXXXXX")
        receipt = seat / "workspace"
        if receipt.is_symlink() or not receipt.is_file() or receipt.read_text() != workspace + "\n":
            raise ValueError("workspace path does not match the recorded path")
        if not shutil.rmtree.avoids_symlink_attacks:
            raise OSError("symlink-safe directory removal is unavailable")
        shutil.rmtree(workspace)
    except (OSError, ValueError) as exc:
        result = f"failed: {exc}"
    try:
        with (seat / "workspace-removed").open("x") as log:
            log.write(f"{datetime.now(timezone.utc).isoformat()} {result}\n")
    except OSError as exc:
        print(f"neon: workspace removal ({result}); cannot write its record: {exc}", file=sys.stderr)


def main(argv):
    if len(argv) == 4 and argv[1] == "--remove-workspace":
        remove_workspace(Path(argv[2]), argv[3])
        return 0
    if "--" not in argv[2:] or argv[-1] == "--":
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        return 2
    end = argv.index("--", 2)
    seat, open_folders, cmd = Path(argv[1]), argv[2:end], argv[end + 1:]
    web_search = open_folders[:1] == ["--web-search"]
    if web_search:
        open_folders = open_folders[1:]
    if open_folders[:1] == ["--workspace"]:
        if len(open_folders) < 2:
            print("neon: --workspace requires a path", file=sys.stderr)
            return 2
        workspace, *open_folders = open_folders[1:]
        try:
            return review(seat, open_folders, cmd, cwd=workspace)
        finally:
            remove_workspace(seat, workspace)
    return review(seat, open_folders, cmd, web_search=web_search)


def review(seat, open_folders, cmd, cwd=None, *, web_search=False):
    try:
        rules = DENY + [f"read_file({path})" for path in closed_paths(open_folders)]
    except (OSError, RuntimeError) as exc:  # RuntimeError: a link loop on Python before 3.13
        print(f"neon: cannot list the no-read locations, so agy is not started: {exc}", file=sys.stderr)
        return 1
    settings = {"agentMode": "", "allowNonWorkspaceAccess": True, "permissions": {"deny": rules}}
    if web_search:
        settings["toolPermission"] = "always-proceed"
        rules.extend(WEB_SEARCH_DENY)
    (seat / "neon-settings.json").write_text(json.dumps(settings) + "\n")
    env = dict(os.environ, PWD=cwd) if cwd is not None else None
    run = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, cwd=cwd, env=env)
    (seat / "agy.json").write_bytes(run.stdout)
    try:
        data = json.loads(run.stdout)
    except (UnicodeDecodeError, ValueError):
        data = None
    denied_read = False
    if isinstance(data, dict):
        print(f"neon: status {data.get('status')}, {data.get('num_turns')} turns,"
              f" {data.get('duration_seconds')} s", file=sys.stderr)
        if data.get("error"):
            print(f"neon: agy error: {data['error']}", file=sys.stderr)
        denied = data.get("denied_actions")
        if denied:
            (seat / "denied-actions").write_text(json.dumps(denied, indent=2) + "\n")
            count = len(denied) if isinstance(denied, list) else 1
            print(f"neon: agy denied {count} action(s); see {seat / 'denied-actions'}", file=sys.stderr)
            denied_read = isinstance(denied, list) and any(
                isinstance(action, dict) and action.get("action") == "read_file" for action in denied)
    if run.returncode:
        print(f"neon: agy exited {run.returncode}", file=sys.stderr)
        return run.returncode if run.returncode > 0 else 128 - run.returncode
    if not isinstance(data, dict):
        print(f"neon: agy printed no JSON object; see {seat / 'agy.json'}", file=sys.stderr)
        return 1
    response = data.get("response")
    if not isinstance(response, str) or not response.strip():
        if denied_read:
            # A no-read location's deny rule fails only that read_file call; this is a read agy held for
            # approval, which its settings should have opened.
            print("neon: empty response, a failed seat: agy denied a read_file although its settings open"
                  " every read but the no-read locations (hidden ~/.* entries other than the installed skills);"
                  " an admin policy or an agy other than 1.5.13 may not honor allowNonWorkspaceAccess",
                  file=sys.stderr)
        else:
            print("neon: empty response, a failed seat", file=sys.stderr)
        return 1
    sys.stdout.write(response if response.endswith("\n") else response + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
