#!/usr/bin/env python3
"""Check the session's uncommitted work and commit it. The session never commits its own work.

  close.py PKT check    print the scans, commit nothing (exit 1 with the reasons when a scan blocks)
  close.py PKT commit   the same scans, then commit and write the commit id to PKT/candidate
                        both accept --allow-unreviewed REASON for a recorded review override
  close.py range CONFIG BASE
                        the commit check for a delegate that commits itself: scan every commit in
                        BASE..HEAD before it is pushed, commit nothing (exit 1 with the reasons)

Range mode reads CONFIG, a JSON file ("worktree"; optional "banned_text", matched without case
against each commit's added lines; optional "banned_message", matched without case against each
commit's full message, trailers included, and defaulting to "banned_text"; optional
"allowed_paths", path prefixes every changed file must fall under). It has no PKT/base or
candidate precondition. Each commit is scanned against its first parent (a root commit against
the empty tree), so a line added and removed again within the range is still caught.

Reads PKT/config.json ("worktree"; optional "banned_text", a regular expression matched without
case against added lines and the commit message; optional "allowed_paths", a list of path prefixes
every changed file must fall under; optional "identity": {"name", "email"}) and PKT/base (the commit
the session started from). The commit message comes from PKT/commit-subject.txt and
PKT/commit-body.txt, which the session writes. After a repair turn, run it again: it expects HEAD
at the commit it made last (PKT/candidate) and scans only the work added since.
The review comparison always starts at PKT/base. The latest panel for the recorded diff in
PKT/review-launches.jsonl must have finished answers from all its required readers in its output folder.
Every unit in any review launch for the packet must have ended and written its exit file.
Its launch record must identify the launchers and brief unless both the packet and launch record predate stamping.
Both recorded launchers must be outside the worktree and packet.
An explicit override is printed and recorded in PKT/review-overrides.jsonl.

Blocks on: HEAD moved off the expected commit, a submodule (nested ones too, whatever its ignore setting)
with uncommitted or untracked files, checked before anything is staged, banned text, a file outside the
allowed paths, a missing or mismatched review, or a missing message. Lines that add `sorry`, an axiom
or a kernel bypass are printed for the judge to inspect because their meaning depends on the project.
When there is an input stamp from session.sh, config.json and base must still match it.
"""
import fcntl
import hashlib
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path


EMPTY_TREE = '4b825dc642cb6eb9a060e54bf8d69288fbee4904'
DIFF_FLAGS = ('--no-color', '--no-ext-diff', '--no-textconv', '--no-renames',
              '--ignore-submodules=none')
REVIEW_ERROR = re.compile(
    r"(?:API[ \t]+)?Error(?:[ \t]*\([45][0-9]{2}\)|[ \t]+[45][0-9]{2}\b|"
    r"(?:[ \t]*\([^\n)]+\))?[ \t]*(?::|\n|$))|(?:Usage|Rate|Quota) limit\b|"
    r"(?:[\w.-]+ )*limit (?:reached|exceeded)\b|"
    r"You(?:['’]ve| have) (?:hit|reached|exceeded) (?:your |the )?(?:(?:usage|rate) )?limit\b|"
    r"HTTP(?:/[\d.]+)?\s+(?:Error\s+)?[45]\d{2}\b|Not logged in\b|PROBLEM:", re.I)
LAUNCHER_PATHS = ('cfastlane_launcher', 'fastlane_launcher')
REVIEW_HASHES = ('cfastlane_launcher_sha256', 'fastlane_launcher_sha256', 'brief_sha256')
MAKE_DIFF_FIELDS = {'make_diff', 'make_diff_sha256'}
REVIEW_IDENTITY_FIELDS = {*LAUNCHER_PATHS, *REVIEW_HASHES, 'verified_brief',
                          'cfastlane_launcher_entry', 'fastlane_launcher_entry', *MAKE_DIFF_FIELDS}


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


def stamp_reference(pkt):
    key = hashlib.sha256(os.fsencode(pkt)).hexdigest()
    return Path.home() / '.local/state/cfastlane' / f'{key}.location'


def stamp_location(reference, required=False):
    name = reference.with_suffix('.json').name
    try:
        path = reference.readlink()
    except FileNotFoundError:
        if required:
            sys.exit(f'blocked: missing packet input stamp location {reference}')
        state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
        return state / 'cfastlane' / name, False
    except OSError as error:
        sys.exit(f'blocked: cannot read packet input stamp location {reference}: {error}')
    if not path.is_absolute() or path.name != name:
        sys.exit(f'blocked: invalid packet input stamp location {reference}')
    return path, True


def check_stamp_location(path, reference, pkt, worktree):
    for location in (path.parent, path, reference.parent):
        resolved = location.resolve()
        if resolved.is_relative_to(pkt) or resolved.is_relative_to(worktree):
            sys.exit('blocked: packet input stamp and location must be outside the packet and worktree')


def packet_input(pkt, name):
    try:
        return (pkt / name).read_bytes()
    except OSError as error:
        sys.exit(f'blocked: cannot read packet {name}: {error.strerror}')


def input_values(config, base):
    return dict(config_sha256=hashlib.sha256(config).hexdigest(), base=base.decode(errors='surrogateescape'))


def check_input_stamp(path, values, required=False):
    try:
        stamp = json.loads(path.read_bytes())
    except FileNotFoundError:
        if required:
            sys.exit(f'blocked: missing packet input stamp {path}')
        print('note: no packet input stamp for config.json and base')
        return False
    except (OSError, ValueError) as error:
        sys.exit(f'blocked: cannot read packet input stamp {path}: {error}')
    if not isinstance(stamp, dict):
        sys.exit(f'blocked: invalid packet input stamp {path}')
    changed = [name for name, key in [('config.json', 'config_sha256'), ('base', 'base')]
               if values[key] != stamp.get(key)]
    if changed:
        sys.exit(f'blocked: packet {" and ".join(changed)} differs from the input stamp {path}')
    return True


def record_stamp_marker(marker):
    try:
        with marker.open('x') as record:
            record.write('The first packet input stamp was recorded.\n')
    except FileExistsError:
        pass


def write_input_stamp(pkt, reason):
    config, base = packet_input(pkt, 'config.json'), packet_input(pkt, 'base')
    values = input_values(config, base)
    reference = stamp_reference(pkt)
    marker = pkt / 'input-stamped'
    path, recorded = stamp_location(reference, required=reason is None and os.path.lexists(marker))
    worktree = Path(json.loads(config)['worktree']).resolve()
    check_stamp_location(path, reference, pkt, worktree)
    if recorded and reason is None:
        check_input_stamp(path, values, required=True)
        record_stamp_marker(marker)
        return
    state = path.parent.resolve()
    path = state / path.name
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = tempfile.NamedTemporaryFile(mode='w', dir=state, delete=False)
    pending = Path(temp.name)
    try:
        with temp:
            json.dump(dict(values, utc=datetime.now(timezone.utc).isoformat(), reason=reason), temp)
        if reason is not None:
            pending.replace(path)
            print(f'packet input stamp replaced: {reason}')
        else:
            try:
                os.link(pending, path)  # publish only if the first attempt has not already stamped
            except FileExistsError:
                check_input_stamp(path, values)
    finally:
        pending.unlink(missing_ok=True)
    if not recorded:
        # Keep the location independent of both the packet and a later XDG_STATE_HOME.
        reference.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            reference.symlink_to(path)
        except FileExistsError:
            check_input_stamp(stamp_location(reference)[0], values, required=True)
    record_stamp_marker(marker)


def review_launches(pkt):
    try:
        with (pkt / 'review-launches.jsonl').open(encoding='utf-8') as log:
            fcntl.flock(log, fcntl.LOCK_SH)
            rows = log.read().splitlines()
    except FileNotFoundError:
        return []
    return [json.loads(row) for row in rows]


def require_review_units_ended(pkt):
    outputs = {launch['out'] for launch in review_launches(pkt)}
    try:
        outputs.update(json.loads(row) for row in (pkt / 'review-outputs.jsonl').read_text().splitlines())
    except FileNotFoundError:
        pass
    if outputs:
        script = Path(__file__).resolve().parents[2] / 'fastlane/scripts/review-snapshot.py'
        result = subprocess.run([sys.executable, '-I', script, 'check-units', *sorted(outputs)])
        if result.returncode:
            sys.exit(result.returncode)


def review_seat_failure(directory):
    try:
        if (directory / 'exit').read_text(encoding='utf-8').strip() != 'success exited 0':
            return 'exit status is not success exited 0'
    except (OSError, UnicodeError):
        return 'missing or unreadable exit record'
    try:
        answer = (directory / 'answer.md').read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError):
        return 'missing or unreadable answer'
    if not answer:
        return 'empty answer'
    if REVIEW_ERROR.match(answer):
        return 'answer is a limit or error notice'


def check_review_launchers(launch, worktree, pkt):
    for field in REVIEW_HASHES:
        value = launch.get(field)
        if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
            sys.exit(f'blocked: review launch has missing or invalid {field}; launch a fresh full panel')
    for field in LAUNCHER_PATHS:
        value = launch.get(field)
        if not isinstance(value, str) or not Path(value).is_absolute() or '\0' in value:
            sys.exit(f'blocked: review launch has missing or invalid {field}; launch a fresh full panel')
        path = Path(value)
        try:
            resolved = path if path.is_relative_to(worktree) or path.is_relative_to(pkt) else path.resolve()
            if resolved.is_relative_to(worktree):
                sys.exit(f'blocked: review launch {field} is inside the packet worktree: {value}')
            if resolved.is_relative_to(pkt):
                sys.exit(f'blocked: review launch {field} is inside the packet folder: {value}')
            entry = Path(launch.get(field + '_entry', value))
            installed = entry.resolve()
            current = hashlib.sha256(installed.read_bytes()).hexdigest()
        except (OSError, RuntimeError) as error:
            print(f'note: cannot compare {field} {value} with the recorded launcher: {error}')
        else:
            recorded = launch[field + '_sha256']
            if installed != path or current != recorded:
                print(f'note: {field} changed since review: {value} -> {installed}; '
                      f'recorded sha256 {recorded}; current sha256 {current}')


def check_review_brief(launch, pkt):
    value = launch.get('verified_brief')
    if not isinstance(value, str) or not Path(value).is_absolute() or '\0' in value:
        sys.exit('blocked: review launch has missing or invalid verified_brief; launch a fresh full panel')
    try:
        path = Path(value).resolve(strict=True)
        if not path.is_file():
            sys.exit(f'blocked: review brief snapshot must be a file: {value}')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, RuntimeError) as error:
        sys.exit(f'blocked: cannot read review brief snapshot {value}: {error}; launch a fresh full panel')
    if digest != launch['brief_sha256']:
        sys.exit(f'blocked: review brief snapshot differs from the recorded SHA-256: {value}; launch a fresh full panel')


def check_review_receipt(launch, pkt, legacy):
    key = hashlib.sha256(os.fsencode(pkt)).hexdigest()
    # The launcher records an already resolved path. Keep its receipt key if the path is retargeted.
    out = Path(launch['out'])
    out_key = hashlib.sha256(os.fsencode(out)).hexdigest()
    record = Path.home() / '.local/state/cfastlane/review-briefs' / key / f'{out_key}.json'
    try:
        receipt = json.loads(record.read_bytes())
    except (OSError, ValueError) as error:
        if legacy and isinstance(error, FileNotFoundError):
            return
        sys.exit(f'blocked: cannot read review launch receipt for {out}: {error}; launch a fresh full panel')
    if legacy and isinstance(receipt, dict) and MAKE_DIFF_FIELDS.isdisjoint(receipt):
        return
    if receipt != launch:
        sys.exit(f'blocked: review launch row does not match the external receipt for {out}; launch a fresh full panel')


def matched_review(reviews, digest):
    for launch in reversed(reviews):
        if launch['sha256'] != digest:
            break
        seats = {'opus', 'sol', 'astra'}.intersection(launch.get('seats', ()))
        if 'opus' in seats and len(seats) >= 2:
            return launch, sorted(seats)  # a seat retry does not replace the panel's launch record
    return None, ()


def check_review_identity(launch, wt, pkt, stamped):
    legacy = not stamped and REVIEW_IDENTITY_FIELDS.isdisjoint(launch)
    if not legacy:
        check_review_launchers(launch, wt, pkt)
        check_review_brief(launch, pkt)
    # A legacy-looking row can still have a receipt that binds it to a recorded make-diff.
    check_review_receipt(launch, pkt, legacy)
    if legacy:
        print('note: legacy review launch has no launcher or brief metadata')


def read_review_make_diff(launch, worktree, pkt, next_panel):
    value = launch.get('make_diff')
    if not isinstance(value, str) or not Path(value).is_absolute() or '\0' in value:
        sys.exit(f'blocked: review launch has missing or invalid make_diff\n{next_panel}')
    recorded = launch.get('make_diff_sha256')
    if not isinstance(recorded, str) or not re.fullmatch('[0-9a-f]{64}', recorded):
        sys.exit(f'blocked: review launch has missing or invalid make_diff_sha256\n{next_panel}')
    path = Path(value)
    try:
        resolved = path.resolve()
        for location in (path, resolved):
            if location.is_relative_to(worktree):
                sys.exit(f'blocked: review make-diff.sh is inside the packet worktree: {location}\n{next_panel}')
            if location.is_relative_to(pkt):
                sys.exit(f'blocked: review make-diff.sh is inside the packet folder: {location}\n{next_panel}')
        if stat.S_ISREG(resolved.stat().st_mode):
            data = resolved.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if digest == recorded:
                return data
            current = f'sha256 {digest}'
        else:
            current = 'not a regular file'
    except FileNotFoundError:
        current = 'missing'
    except (OSError, RuntimeError) as error:
        current = f'unreadable ({error})'
    sys.exit(f'blocked: make-diff.sh changed since review: recorded {path} sha256 {recorded}; '
             f'current {path}: {current}\n{next_panel}')


def changed_diff_files(before, after):
    """Return Git's quoted path headers for sections that differ, ignoring patch order."""
    def sections(patch):
        return {part.split(b'\n', 1)[0]: part for part in (b'\n' + patch).split(b'\ndiff --git ')[1:]}

    old, new = sections(before), sections(after)
    return [os.fsdecode(name) for name in sorted(old.keys() | new.keys()) if old.get(name) != new.get(name)]


def check_review(pkt, wt, base, patch, mode, reason, stamped):
    reviews = review_launches(pkt)
    review = reviews[-1] if reviews else None
    expected = review['sha256'] if review else None
    launch, seats = (None, ()) if reason else matched_review(reviews, expected)
    next_panel = 'launch a fresh full panel with a fresh --out and --tag'
    fastlane = Path(os.environ.get('CFASTLANE_FASTLANE_SCRIPTS',
                                  Path(__file__).resolve().parent / '../../fastlane/scripts'))
    command = [fastlane / 'make-diff.sh']
    pinned = launch is not None and not MAKE_DIFF_FIELDS.isdisjoint(launch)
    if launch is not None:
        worktree = Path(wt).resolve()
        check_review_identity(launch, worktree, pkt, stamped)
        if pinned:
            # Execute the verified bytes even if an install replaces the recorded path.
            make_diff = patch.with_name('make-diff.sh')
            data = read_review_make_diff(launch, worktree, pkt, next_panel)
            make_diff.write_bytes(data)
            make_diff.chmod(0o700)
            header = data.partition(b'\n')[0]
            interpreter = header[2:].strip().split(None, 1) if header.startswith(b'#!') else []
            command = [*interpreter, make_diff]
        else:
            print('note: legacy review launch has no make-diff metadata; using the installed make-diff.sh')

    result = subprocess.run([*command, wt, base, patch], stdout=subprocess.DEVNULL,
                            env=dict(os.environ, GIT_OPTIONAL_LOCKS='0'))
    if pinned:
        read_review_make_diff(launch, worktree, pkt, next_panel)
    if result.returncode:
        sys.exit(f'blocked: make-diff.sh failed (exit {result.returncode}); fix the error and re-run it')
    current = patch.read_bytes()
    actual = hashlib.sha256(current).hexdigest()
    hashes = f'reviewed sha256: {expected or "none (no review launch recorded)"}; candidate sha256: {actual}'
    next_step = 're-run make-diff.sh and re-review the delta with a fresh --out and --tag'
    if reason:
        row = dict(utc=datetime.now(timezone.utc).isoformat(), mode=mode, reason=reason,
                   reviewed_sha256=expected, candidate_sha256=actual)
        with (pkt / 'review-overrides.jsonl').open('a', encoding='utf-8') as log:
            log.write(json.dumps(row) + '\n')
        print(f'review override: {reason}\n{hashes}')
    elif expected != actual:
        files = []
        if review:
            try:
                previous = Path(review.get('verified_diff', review['diff'])).read_bytes()
            except OSError:
                pass  # the original patch is only needed for the optional diagnostic
            else:
                if hashlib.sha256(previous).hexdigest() == expected:
                    files = changed_diff_files(previous, current)
        names = '\nchanged diff files:\n  ' + '\n  '.join(files) if files else ''
        sys.exit(f'blocked: {hashes}{names}\n{next_step}')
    elif launch is None:
        sys.exit(f'blocked: review launch must seat opus and sol or astra together\n{next_panel}')
    else:
        for seat in seats:
            failure = review_seat_failure(Path(launch['out']) / seat)
            if failure:
                sys.exit(f'blocked: required review seat {seat}: {failure}\n{next_panel}')
    return f'{hashes}\n{next_step}'


def operation_in_progress(git):
    # Ask Git about refs so this works with loose refs and reftable.
    refs = ('MERGE_HEAD', 'MERGE_AUTOSTASH', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'REBASE_HEAD')
    if any(git('rev-parse', '--verify', '--quiet', ref, check=False).strip() for ref in refs):
        return True
    paths = ('rebase-merge', 'rebase-apply', 'sequencer', 'SQUASH_MSG')
    return any(Path(git('rev-parse', '--path-format=absolute', '--git-path', name).strip()).exists()
               for name in paths)


def commit_and_verify(git, wt, base, tree, who, message, review_diagnostic, reason):
    def tip(ref):
        return git('show-ref', '--verify', '--hash', '--', ref, check=False).strip()

    branch = git('symbolic-ref', '--quiet', 'HEAD', check=False).strip()
    ref = branch or 'HEAD'
    if tip(ref) != base:
        sys.exit(f'HEAD moved off the expected commit {base}: the session must not commit')
    operation = operation_in_progress(git)
    git('add', '-A')
    result = subprocess.run(['git', '-C', wt, *who, 'commit', '-q', '-m', message])
    if result.returncode:
        packet_tip = tip(ref) or 'unresolved'
        head_branch = git('symbolic-ref', '--quiet', 'HEAD', check=False).strip()
        head_tip = tip('HEAD') or 'unresolved'
        sys.exit(f'blocked: Git refused the commit (exit {result.returncode}). Close changed no ref.\n'
                 f'Packet ref {ref} now points to {packet_tip}.\n'
                 f'HEAD now points to {head_branch or "detached HEAD"} ({head_tip}).')

    sha = tip(ref)
    current_branch = git('symbolic-ref', '--quiet', 'HEAD', check=False).strip()
    if not sha or sha == base or (not branch and current_branch):
        now = tip('HEAD')
        sys.exit(f'blocked: no commit on the packet ref {ref}; '
                 f'HEAD now points to {current_branch or "detached HEAD"} ({now or "unresolved"})')

    # Read the stored tree and parents without Git's presentation or replacement objects.
    commit = git('--no-replace-objects', 'rev-parse', '--verify', '--quiet', f'{sha}^{{commit}}',
                 check=False).strip()
    actual, parents = '', []
    if commit == sha:
        content = git('--no-replace-objects', 'cat-file', 'commit', sha)
        tree_header, *headers = content.partition('\n\n')[0].split('\n')
        actual = tree_header.removeprefix('tree ')
        for header in headers:
            if not header.startswith('parent '):
                break
            parents.append(header[7:])
    if actual == tree and parents[:1] == [base]:
        if tip(ref) != sha:
            sys.exit(f'blocked: {ref} moved during commit verification; inspect the repository before retrying')
        return sha

    reset = ['git', '-C', wt, 'update-ref', '--no-deref', ref, base, sha]
    restored = False
    if parents == [base] and not operation:
        restored = subprocess.run(reset).returncode == 0

    try:
        names = (git('-c', 'core.quotePath=true', 'diff', '--name-only', '--no-renames',
                     '--ignore-submodules=none', tree, actual).rstrip()
                 if actual else '(tip does not identify a commit tree)')
    except (subprocess.CalledProcessError, UnicodeError):
        names = '(Git could not list changed files)'
    expected = 'scanned snapshot' if reason else 'reviewed diff'
    print(f'blocked: commit {sha} differs from the {expected}\n'
          f'expected tree: {tree}\ncommitted tree: {actual or "none"}\n'
          f'expected first parent: {base}\ncommitted parents: {" ".join(parents) or "none"}\n'
          f'changed files:\n{names or "(none)"}\n{review_diagnostic}', file=sys.stderr)
    if restored:
        sys.exit(f'Restored packet ref {ref} to {base}. The index and worktree retain the changes.')
    sys.exit(f'Close left the packet ref for inspection. After inspecting the repository, '
             f'undo the commit with: {shlex.join(reset)}')


def scan_commit(pkt, cfg, status, diff, files, stat):
    if not status.strip():
        sys.exit('nothing to commit')
    added = list(added_lines(diff))
    print('== status\n' + status + '== stat\n' + stat)
    blocked = []
    banned = cfg.get('banned_text')
    if banned:
        hits = ['+' + l for l in added if re.search(banned, l, re.I)]
        print('== banned text in added lines (must be empty)\n' + '\n'.join(hits))
        if hits:
            blocked.append('banned text in added lines')
    allowed = cfg.get('allowed_paths')
    if allowed:
        outside = [f for f in files if not any(f.startswith(p) for p in allowed)]
        print('== files outside the allowed paths (must be empty)\n' + '\n'.join(repr(f)[1:-1] for f in outside))
        if outside:
            blocked.append('files outside the allowed paths')
    look = ['+' + l for l in added if re.search(r'\bsorry\b|^\s*axiom\s|implemented_by|native_decide|\bunsafe\b', l)]
    print('== proof gaps or bypasses in added lines (inspect)\n' + '\n'.join(look))
    subject, body = pkt / 'commit-subject.txt', pkt / 'commit-body.txt'
    if not (subject.exists() and subject.read_text().strip()):
        blocked.append('commit-subject.txt missing or empty')
    else:
        message = subject.read_text().strip() + '\n\n' + (body.read_text().strip() if body.exists() else '')
        if banned and re.search(banned, message, re.I):
            blocked.append('banned text in the commit message')
    if blocked:
        sys.exit('blocked: ' + '; '.join(blocked))  # exit status 1 with the reasons on stderr
    return message.strip()


def main():
    if len(sys.argv) == 4 and sys.argv[1] == 'range':
        return check_range(sys.argv[2], sys.argv[3])
    if len(sys.argv) in (3, 4) and sys.argv[1] == '--stamp-inputs':
        reason = sys.argv[3].strip() if len(sys.argv) == 4 else None
        if reason == '':
            sys.exit('use --restamp with a nonempty reason')
        return write_input_stamp(Path(sys.argv[2]).resolve(), reason)
    if len(sys.argv) not in (3, 5) or sys.argv[2] not in ('check', 'commit'):
        sys.exit(__doc__)
    reason = None
    if len(sys.argv) == 5:
        if sys.argv[3] != '--allow-unreviewed' or not sys.argv[4].strip():
            sys.exit('use --allow-unreviewed with a nonempty reason')
        reason = sys.argv[4]
    pkt, mode = Path(sys.argv[1]).resolve(), sys.argv[2]
    with (pkt / 'review-launches.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit('blocked: review launch is still starting units')
        require_review_units_ended(pkt)
        return close_packet(pkt, mode, reason)


def close_packet(pkt, mode, reason):
    config, base_contents = packet_input(pkt, 'config.json'), packet_input(pkt, 'base')
    values = input_values(config, base_contents)
    reference = stamp_reference(pkt)
    stamp, recorded = stamp_location(reference, required=os.path.lexists(pkt / 'input-stamped'))
    stamped = check_input_stamp(stamp, values, required=recorded)
    cfg = json.loads(config)
    wt, packet_base = cfg['worktree'], values['base'].strip()
    if stamped:
        check_stamp_location(stamp, reference, pkt, Path(wt).resolve())

    def git(*args, index=None, check=True, encoding_errors='surrogateescape'):
        env = dict(os.environ, GIT_INDEX_FILE=str(index)) if index is not None else None
        return subprocess.run(['git', '-C', wt, *args], capture_output=True,
                              check=check, env=env).stdout.decode(errors=encoding_errors)

    # A repair turn builds on the last commit this script made, so that commit is the expected HEAD
    # and the scans cover only the new work. The review diff still runs from PKT/base.
    candidate = pkt / 'candidate'
    base = candidate.read_text().strip() if candidate.exists() else packet_base
    if git('rev-parse', 'HEAD').strip() != base:
        sys.exit(f'HEAD moved off the expected commit {base}: the session must not commit')

    # A submodule's uncommitted or untracked files reach no parent commit, so refuse them before
    # anything is staged. Each checked-out submodule, nested ones too, reports only its own files
    # and moved gitlinks; the explicit options override any ignore setting in .gitmodules or config.
    # Paths stay bytes until os.fsdecode, so any valid file name survives.
    def dirty_submodules(repo, prefix):
        found = []
        listed = subprocess.run(['git', '-C', repo, 'ls-files', '-s', '-z'], capture_output=True, check=True).stdout
        # `git add -A` re-adds a gitlink dropped from the index but kept in HEAD, so scan HEAD's too.
        listed += subprocess.run(['git', '-C', repo, 'ls-tree', '-r', '-z', 'HEAD'], capture_output=True).stdout
        paths = dict.fromkeys(os.fsdecode(e.split(b'\t', 1)[1]) for e in listed.split(b'\0')
                              if e.startswith(b'160000 '))
        for path in paths:
            sub = Path(repo) / path
            if not (sub / '.git').exists():
                continue  # uninitialized: no files
            if os.path.realpath(sub) != os.path.join(os.path.realpath(repo), path):
                continue  # the path now runs through a symlink, so the checkout is not this submodule
            status = subprocess.run(['git', '-C', str(sub), 'status', '--porcelain', '--untracked-files=all',
                                     '--ignore-submodules=dirty'], capture_output=True, check=True).stdout
            if status.strip():
                found.append(prefix + path)
            found += dirty_submodules(str(sub), prefix + path + '/')
        return found

    dirty = dirty_submodules(wt, '')
    if dirty:
        shown = (''.join(c if c.isprintable() else repr(c)[1:-1] for c in p) for p in dirty)  # escape \r and such
        sys.exit('blocked: submodules with uncommitted or untracked files: ' + ', '.join(shown))
    with tempfile.TemporaryDirectory() as scratch:
        scratch = Path(scratch)
        patch = scratch / 'diff.patch'
        review_diagnostic = check_review(pkt, wt, packet_base, patch, mode, reason, stamped)

        # Scan a staged snapshot without changing the real index. Git stages and commits
        # normally only after the checks, then close verifies the actual commit.
        index = scratch / 'index'
        real_index = Path(git('rev-parse', '--path-format=absolute', '--git-path', 'index').strip())
        if real_index.exists():
            index.write_bytes(real_index.read_bytes())
        git('add', '-A', index=index)
        tree = git('write-tree', index=index).strip()
        reviewed_tree = tree  # The override still requires the commit to match the scanned snapshot.
        if not reason:
            # A worktree patch may omit changes (e.g. the gitlink for an untracked embedded repo).
            # Check that the reviewed patch yields the tree Git stages.
            reviewed_index = scratch / 'reviewed-index'
            git('read-tree', packet_base, index=reviewed_index)
            if patch.stat().st_size:
                try:
                    git('apply', '--cached', '--whitespace=nowarn', patch, index=reviewed_index)
                except subprocess.CalledProcessError as error:
                    sys.exit(f'blocked: reviewed diff cannot be applied to the packet base: '
                             f'{error.stderr.decode(errors="replace").strip()}\n{review_diagnostic}')
            reviewed_tree = git('write-tree', index=reviewed_index).strip()
            if reviewed_tree != tree:
                names = git('diff', '--name-only', '--no-renames', '--ignore-submodules=none', reviewed_tree, tree)
                sys.exit(f'blocked: reviewed diff does not produce the tree Git would commit\n'
                         f'changed files:\n{names}{review_diagnostic}')
        status = git('status', '--porcelain', '--ignore-submodules=none', index=index)
        diff = git('diff', '--cached', *DIFF_FLAGS, '--text', '-U0', base, index=index, encoding_errors='replace')
        files = git('diff', '--cached', *DIFF_FLAGS, '--name-only', '-z', base, index=index).split('\0')[:-1]
        stat = git('diff', '--cached', *DIFF_FLAGS, '--stat', base, index=index)
        message = scan_commit(pkt, cfg, status, diff, files, stat)
        if mode == 'check':
            return
        ident = cfg.get('identity')
        who = ['-c', f"user.name={ident['name']}", '-c', f"user.email={ident['email']}"] if ident else []
        sha = commit_and_verify(git, wt, base, reviewed_tree, who, message, review_diagnostic, reason)
    (pkt / 'candidate').write_text(sha + '\n')
    print('committed ' + sha)


if __name__ == '__main__':
    main()
