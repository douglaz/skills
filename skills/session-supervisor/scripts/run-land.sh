#!/usr/bin/env python3
"""Check a run against the destination branch and optionally fast-forward it."""

import argparse
from pathlib import Path
import re
import shutil
import subprocess


def require(ok, message):
    if not ok:
        raise SystemExit(message)


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("rundir", type=Path)
parser.add_argument("remote")
parser.add_argument("branch")
parser.add_argument("--push", action="store_true")
args = parser.parse_args()
root = args.rundir.resolve()
repo = root / "repo"
records = root / "runs"
target = root / "target"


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
require(not target.is_symlink(), "unexpected target link")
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
    r"\b(?:ai|assistant|claude|anthropic|openai|codex|chatgpt|gpt(?:[2-9][a-z0-9]*)?|llm|"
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

print(f"{ref} {base} -> {head}, {len(commits)} commits checked")
if args.push:
    git("push", "--no-follow-tags", "--", remote, f"{head}:{ref}")
    if target.exists():
        shutil.rmtree(target)
        print(f"Removed {target}")
    else:
        print("No target directory to remove")
else:
    print("Dry run. Use --push to land.")
