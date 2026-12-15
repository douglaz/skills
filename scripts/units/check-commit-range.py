#!/usr/bin/env python3
"""Scan every commit in BASE..HEAD for a configured set of restrictions."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path


EMPTY_TREE = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'
DIFF_FLAGS = ('--no-color', '--no-ext-diff', '--no-textconv', '--no-renames',
              '--ignore-submodules=none')


def added_lines(diff):
    """Yield added content from hunks, including lines beginning with ++ and embedded CRs."""
    in_hunk = False
    for line in diff.split('\n'):
        if line.startswith('diff --git '):
            in_hunk = False
        elif line.startswith('@@'):
            in_hunk = True
        elif in_hunk and line.startswith('+'):
            yield line[1:].removesuffix('\r')


def check_range(config, base):
    """Scan every commit in BASE..HEAD: messages, added lines and changed paths. Commits nothing."""
    cfg = json.loads(Path(config).read_text())
    wt = cfg['worktree']

    def git(*args):
        done = subprocess.run(['git', '-C', wt, *args], capture_output=True)
        if done.returncode:
            sys.exit(f'git {" ".join(args)} failed: ' + done.stderr.decode(errors='replace').strip())
        return done.stdout

    head = git('rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    base = git('rev-parse', '--verify', base + '^{commit}').decode().strip()
    commits = git('rev-list', '--reverse', f'{base}..{head}').decode().split()
    banned = cfg.get('banned_text')
    banned_message = cfg.get('banned_message', banned)
    allowed = cfg.get('allowed_paths')
    print(f'== {len(commits)} commits in {base[:12]}..{head[:12]}')
    blocked = []
    for sha in commits:
        parents = git('rev-list', '--parents', '-n', '1', sha).decode().split()[1:]
        parent = parents[0] if parents else EMPTY_TREE
        short = sha[:12]
        message = git('log', '-1', '--format=%B', sha).decode(errors='replace')
        subject = message.splitlines()[0] if message.strip() else ''
        print(f'-- {short} {subject}')
        if banned_message:
            hits = [l for l in message.splitlines() if re.search(banned_message, l, re.I)]
            if hits:
                print('   banned text in the message:\n' + '\n'.join('     ' + l for l in hits))
                blocked.append(f'{short}: banned text in the commit message')
        if banned:
            # --text: a file git would call binary (a NUL byte, a -diff attribute, a binary driver)
            # still shows its added lines.
            diff = git('diff', *DIFF_FLAGS, '--text', '-U0', parent, sha)
            hits = ['+' + line for line in added_lines(diff.decode(errors='replace')) if re.search(banned, line, re.I)]
            if hits:
                print('   banned text in added lines:\n' + '\n'.join('     ' + l for l in hits))
                blocked.append(f'{short}: banned text in added lines')
        if allowed:
            names = git('diff', *DIFF_FLAGS, '--name-only', '-z', parent, sha).split(b'\0')
            outside = [os.fsdecode(n) for n in names if n and not any(os.fsdecode(n).startswith(p) for p in allowed)]
            if outside:
                print('   files outside the allowed paths:\n' + '\n'.join('     ' + repr(f)[1:-1] for f in outside))
                blocked.append(f'{short}: files outside the allowed paths')
    if blocked:
        sys.exit('blocked: ' + '; '.join(blocked))  # exit status 1 with the reasons on stderr
    print('commit check passed')


if __name__ == "__main__":
    check_range(*sys.argv[1:])
