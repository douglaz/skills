#!/usr/bin/env python3
"""Freeze a code review's inputs and remove its checkout only after all units end.

  python3 -I review-snapshot.py cleanup OUT

The launcher holds an exclusive lock on OUT while creating the snapshot and starting units.
"""
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def git(worktree, *args, env=None, **options):
    return subprocess.run(['git', '--no-replace-objects', '-C', worktree, *args],
                          env=env, stdout=subprocess.PIPE, check=True, **options).stdout.strip()


def snapshot_tree(worktree, base, patch):
    gitdir = Path(os.fsdecode(git(worktree, 'rev-parse', '--absolute-git-dir')))
    real_index = Path(os.fsdecode(git(worktree, 'rev-parse', '--path-format=absolute',
                                      '--git-path', 'index')))
    # Scratch inside Git's admin directory cannot be added by Git even when TMPDIR is in the tree.
    with tempfile.TemporaryDirectory(prefix='review-index-', dir=gitdir) as scratch:
        index = Path(scratch) / 'index'
        if real_index.exists():
            shutil.copyfile(real_index, index)
        env = dict(os.environ, GIT_INDEX_FILE=str(index))
        git(worktree, '-c', 'core.splitIndex=false', 'add', '-A', env=env)
        tree = git(worktree, 'write-tree', env=env)
        if patch is not None:
            env['GIT_INDEX_FILE'] = str(Path(scratch) / 'patch-index')
            git(worktree, 'read-tree', base, env=env)
            if patch:
                git(worktree, 'apply', '--cached', '--whitespace=nowarn', '-', env=env, input=patch)
            if git(worktree, 'write-tree', env=env) != tree:
                sys.exit('review diff does not describe the frozen candidate; regenerate the diff and brief')
    return tree.decode()


def review_inputs(brief, worktree, out, snapshot):
    body = brief.read_text()
    files = {}
    full = re.search(r'^(?:- The diff: |Read (?:the diff at )?)`([^`\n]+)` \(sha256 ([0-9a-f]{64})\)',
                     body, re.M)
    pinned = os.environ.get('FASTLANE_VERIFIED_PATCH')
    if full:
        patch = Path(pinned or full[1]).read_bytes()
        if hashlib.sha256(patch).hexdigest() != full[2]:
            sys.exit('review diff changed after the brief was written; regenerate the diff and brief')
        files['diff.patch'] = patch
        body = body.replace(f'`{full[1]}`', f'`{out / "diff.patch"}`')
    elif pinned:
        sys.exit('review brief has no verified diff line')

    body = re.sub(r'(?m)^(- The repository at )`[^`\n]+`',
                  lambda match: f'{match[1]}`{snapshot}`', body)
    body = body.replace(f'`{worktree}`', f'`{snapshot}`')
    delta = re.search(r'^  the new delta: `([^`\n]+)`\.$', body, re.M)
    if delta:
        files['delta.patch'] = Path(delta[1]).read_bytes()
        body = body.replace(f'`{delta[1]}`', f'`{out / "delta.patch"}`')
    packet = Path(os.environ.get('FASTLANE_REVIEW_PACKET', brief.parent))
    for name in ('task.md', 'handoff.md'):
        source = packet / name
        if source.is_file():
            files[name] = source.read_bytes()
            body = body.replace(str(source), str(out / name))
    sources = (packet / 'followups.md', *packet.glob('judgement*.md'))
    sources_by_path = {str(source): source for source in sources if source.is_file()}
    if sources_by_path:
        # Match the whole delimited path, or prefer the longest path in plain text.
        paths = '|'.join(re.escape(path) for path in sorted(sources_by_path, key=len, reverse=True))
        reference = (rf'(?<=`)(?:{paths})(?=`)|'
                     rf'(?<=<)(?:{paths})(?=>)|'
                     rf'(?:^|(?<=[\s(]))(?:{paths})(?=$|[\s)>]|[.,;:!?](?=\s|$))')

        def freeze_reference(match):
            source = sources_by_path[match[0]]
            if source.name not in files:
                files[source.name] = source.read_bytes()
            return str(out / source.name)

        body = re.sub(reference, freeze_reference, body)
    files['review-brief.md'] = body.encode()
    return files


def checkout_submodules(worktree, snapshot, commit, index):
    """Materialize initialized submodules at their pinned gitlinks without registering more worktrees."""
    for entry in git(worktree, 'ls-tree', '-rz', commit).split(b'\0'):
        metadata, _, name = entry.partition(b'\t')
        if not metadata.startswith(b'160000 commit '):
            continue
        relative = Path(os.fsdecode(name))
        source, destination = worktree / relative, snapshot / relative
        if not (source / '.git').exists():
            continue
        if source.resolve() != source:
            sys.exit(f'review snapshot: submodule path traverses a symlink: {source}')
        revision = metadata.split()[2].decode()
        index.unlink(missing_ok=True)
        env = dict(os.environ, GIT_INDEX_FILE=str(index), GIT_NO_LAZY_FETCH='1')
        git(source, 'read-tree', revision, env=env)
        git(source, f'--attr-source={revision}', 'checkout-index', '--all',
            f'--prefix={destination}/', env=env)
        checkout_submodules(source, destination, revision, index)


def review_history(brief, out):
    packet = os.environ.get('FASTLANE_REVIEW_PACKET')
    if packet:
        lane = Path(packet)
    else:
        folder = brief.parent.resolve()
        lane = next((parent for parent in (folder, *folder.parents) if (parent / 'waits').is_file()),
                    folder)
    outputs = set()
    for name in ('review-launches.jsonl', 'review-outputs.jsonl'):
        try:
            with (lane / name).open(encoding='utf-8') as log:
                for line in log:
                    row = json.loads(line)
                    outputs.add(Path(row['out'] if name == 'review-launches.jsonl' else row))
        except FileNotFoundError:
            continue
    # Older launch records can already contain this output directory. Only check earlier outputs.
    return sorted(outputs - {out}), None if packet else lane / 'review-outputs.jsonl'


def pending_unit(unit_file):
    unit = unit_file.read_text().strip()
    exit_file = unit_file.with_name('exit')
    if not unit or not exit_file.is_file() or not exit_file.stat().st_size:
        return f'{unit or unit_file.parent} (no exit file: {exit_file})'
    try:
        result = subprocess.run(['systemctl', '--user', 'show', '--property=ActiveState',
                                 '--value', '--', unit], capture_output=True, timeout=5)
        if not result.returncode and result.stdout.strip() in (b'inactive', b'failed'):
            return None
    except (OSError, subprocess.TimeoutExpired):
        pass
    return f'{unit} (active or state unknown: {exit_file})'


def seat_skips(outputs, seats):
    busy = {}
    for seat in seats:
        for earlier in outputs:
            for directory in (seat, f'{seat}-probe'):
                unit = earlier / directory / 'unit'
                if unit.is_file() and (reason := pending_unit(unit)):
                    busy[seat] = reason
                    break
            if seat in busy:
                break
    blocked = [f'{seat}: {reason}' for seat, reason in busy.items()
               if seat not in ('grok', 'neon', 'fable')]
    if blocked:
        print('review seats are busy; collect or stop the units first:\n' + '\n'.join(blocked),
              file=sys.stderr)
        sys.exit(3)

    return busy


def warn_codex_quota(quota, reading, seats):
    codex_seats = [seat for seat in seats if seat in ('astra', 'sol')]
    if quota == 'unknown' or not codex_seats:
        return
    try:
        guard = float(os.environ.get('FASTLANE_CODEX_GUARD_PERCENT', '80'))
        if not 0 <= guard <= 100:
            raise ValueError
    except ValueError:
        print('warning: FASTLANE_CODEX_GUARD_PERCENT must be a number from 0 to 100; using 80',
              file=sys.stderr)
        guard = 80
    if quota['used_percent'] >= guard:
        print(f'warning: Codex weekly quota at or above {guard:g}% for '
              f'{", ".join(codex_seats)}: {reading}', file=sys.stderr)


def create(worktree, base, brief, out, reading, seats):
    snapshot = out / 'snapshot'
    record = out / 'snapshot.json'
    if os.path.lexists(record) or os.path.lexists(snapshot):
        sys.exit(f'{out} already has a review snapshot; use a fresh output directory')
    for seat in seats:
        if seat not in ('opus', 'sol', 'astra', 'fable', 'grok', 'neon'):
            sys.exit(f'unknown seat {seat} (opus, astra, sol, grok, neon, fable)')
    if len(set(seats)) != len(seats):
        sys.exit('a review seat was named more than once')
    quota = 'unknown' if reading == 'unknown' else json.loads(reading)
    earlier, output_log = review_history(brief, out)
    busy = seat_skips(earlier, seats)
    if not base:
        try:
            base = git(worktree, 'merge-base', 'HEAD', 'refs/remotes/origin/HEAD',
                       stderr=subprocess.DEVNULL).decode()
        except subprocess.CalledProcessError:
            base = 'HEAD'
    base = git(worktree, 'rev-parse', '--verify', '--end-of-options', f'{base}^{{commit}}').decode()
    inputs = review_inputs(brief, worktree, out, snapshot)
    tree = snapshot_tree(worktree, base, inputs.get('diff.patch'))
    commit = git(worktree, '-c', 'user.name=Fastlane', '-c', 'user.email=fastlane',
                 '-c', 'commit.gpgsign=false', 'commit-tree', tree, '-p', base,
                 '-m', 'Frozen review candidate').decode()
    with record.open('x') as output:
        json.dump(dict(worktree=str(worktree), snapshot=str(snapshot), commit=commit, base=base,
                       codex_quota=quota), output)
        print(file=output)
    git(worktree, '-c', 'core.hooksPath=/dev/null', '-c', 'core.sparseCheckout=false',
        '-c', 'submodule.recurse=false', 'worktree', 'add', '--quiet', '--detach', snapshot, commit)
    with tempfile.TemporaryDirectory(dir=out, prefix='submodule-index-') as scratch:
        checkout_submodules(worktree, snapshot, commit, Path(scratch) / 'index')
    for name, data in inputs.items():
        with (out / name).open('xb') as output:
            output.write(data)
    # OUT can be inside the worktree. Write markers after freezing the candidate tree.
    for seat, reason in busy.items():
        with (out / f'{seat}-busy').open('x', encoding='utf-8') as marker:
            print(reason, file=marker)
    if output_log:
        with output_log.open('a', encoding='utf-8') as log:
            print(json.dumps(str(out)), file=log)
    admitted = [seat for seat in seats if seat not in busy]
    warn_codex_quota(quota, reading, admitted)
    print(commit, *admitted)


def require_ended(outputs):
    pending = []
    for out in outputs:
        for unit_file in sorted(out.glob('*/unit')):
            if unit_file.parent.name == 'snapshot':
                continue
            if reason := pending_unit(unit_file):
                pending.append(reason)
    if pending:
        sys.exit('blocked: review units have not ended:\n' + '\n'.join(pending))


def cleanup(out):
    fd = os.open(out, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        record = json.loads((out / 'snapshot.json').read_text())
        snapshot = out / 'snapshot'
        if not os.path.lexists(snapshot):
            require_ended([out])
            return
        if snapshot.is_symlink() or str(snapshot) != record['snapshot']:
            sys.exit(f'invalid review snapshot path in {out}')
        require_ended([out])
        git(Path(record['worktree']), 'worktree', 'remove', '--', snapshot)
    finally:
        os.close(fd)


def main():
    match sys.argv[1:]:
        case ['create', worktree, base, brief, out, reading, *seats]:
            create(Path(worktree).resolve(strict=True), base, Path(brief), Path(out), reading, seats)
        case ['cleanup', out]:
            cleanup(Path(out).resolve(strict=True))
        case ['check-units', *outputs]:
            require_ended(map(Path, outputs))
        case _:
            sys.exit(__doc__)


if __name__ == '__main__':
    try:
        main()
    except BlockingIOError:
        sys.exit('blocked: review launch is still starting units')
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f'review snapshot: {error}')
