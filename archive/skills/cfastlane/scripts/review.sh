#!/bin/sh
# review.sh PKT [--out OUT_DIR] [--tag TAG] [--diff DIFF_FILE] [--prepare-delta] [SEAT...]
#
# Launch the packet's independent reviewers on PKT/review-brief.md. Seats default to fastlane's:
# opus sol grok (grok when available), or its FASTLANE_SEATS list when that is set.
# astra and fable are seated only when named; fable is never waited on.
# Each PKT/review/SEAT gets unit, err, exit and answer.md; units are named fastlane-NAME-SEAT.
# Stamps PKT/review-start, which `meter.py PKT --phase review` counts from.
# Checks the brief's full diff against the worktree and records the launch in PKT/review-launches.jsonl.
# --prepare-delta prints the verified delta path for the brief without starting readers.
# Retries/re-reviews use fresh --out and --tag values; never move an active seat's directory.
set -eu
[ $# -ge 1 ] || { echo "usage: $0 PKT [--out OUT_DIR] [--tag TAG] [--diff DIFF_FILE] [--prepare-delta] [SEAT...]" >&2; exit 2; }
H=$(cd "$(dirname "$0")" && pwd)
F=${CFASTLANE_FASTLANE_SCRIPTS:-$H/../../fastlane/scripts}
[ -x "$F/review.sh" ] || { echo "fastlane scripts not found at $F (install the fastlane skill beside this one)" >&2; exit 2; }
PKT=$(cd "$1" && pwd); shift
OUT=$PKT/review TAG= DIFF=$PKT/diff.patch PREPARE=no
while [ $# -gt 0 ]; do
  case $1 in
    --prepare-delta) PREPARE=yes; shift ;;
    --out|--tag|--diff)
      [ $# -ge 2 ] || { echo "$1 needs a value" >&2; exit 2; }
      case $1 in --out) OUT=$2 ;; --tag) TAG=$2 ;; --diff) DIFF=$2 ;; esac
      shift 2 ;;
    *) break ;;
  esac
done
# Without named seats, take fastlane's default or FASTLANE_SEATS when set, checked before anything starts.
if [ $# -eq 0 ]; then SEATS=$("$F/review.sh" --seats) || exit 2; set -- $SEATS; fi
[ "$PREPARE" = yes ] || [ -s "$PKT/review-brief.md" ] || { echo "no $PKT/review-brief.md" >&2; exit 2; }
[ ! -e "$OUT" ] || { echo "$OUT exists: use a fresh --out and --tag for a retry or re-review" >&2; exit 3; }
PY=$(command -v python3)
NAME=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$PKT/config.json")
WT=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["worktree"])' "$PKT/config.json")
# Compare the fixed instruction and Report blocks with the shared template, not a second copy.
# Other fields hold the packet's goal, paths and re-review context; the session may fill those only.
"$PY" -I - "$0" "$F" "$PKT" "$WT" "$DIFF" "$OUT" "${TAG:-$NAME}" "$PREPARE" "$@" <<'PY'
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path

cfastlane_entry, fastlane, packet, worktree, diff, out = map(Path, sys.argv[1:7])
tag, prepare, *seats = sys.argv[7:]
diff = diff.resolve()
out = out.resolve()
brief_path = packet / 'review-brief.md'
cfastlane_entry = cfastlane_entry.absolute()
fastlane_entry = (fastlane / 'review.sh').absolute()


def sha(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def launch_marker():
    # Publish only after taking the lock. The lock dies with this process even if the
    # file survives, and each concurrent launch gets its own marker.
    fd = marker = None
    try:
        directory = os.environ.get('CFASTLANE_REVIEW_MARKER_DIR') or '/tmp'
        fd, name = tempfile.mkstemp(dir=directory, prefix=f'.cfastlane-review.{os.geteuid()}.')
        marker = Path(name)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        destination = marker.with_name(marker.name.removeprefix('.'))
        marker.rename(destination)
        marker = destination
    except (OSError, RuntimeError):
        pass  # The install warning is best effort.
    try:
        yield
    finally:
        if marker is not None:
            try:
                marker.unlink()
            except OSError:
                pass
        if fd is not None:
            os.close(fd)


def kept_bytes(path, digest, label):
    try:
        data = Path(path).read_bytes() if path else None
    except OSError:
        data = None
    if data is None or sha(data) != digest:
        sys.exit(f'previous review {label} is missing or has a different SHA-256: {path}; '
                 'restore the recorded file from the packet backup before re-reviewing')
    return data


def patch_delta(base, before, after, make_diff_command):
    with tempfile.TemporaryDirectory() as scratch:
        index = Path(scratch) / 'index'
        env = dict(os.environ, GIT_INDEX_FILE=str(index))

        def git(*args, data=None):
            cmd = ['git', '-C', str(worktree), *args]
            result = subprocess.run(cmd, input=data, stdout=subprocess.PIPE, env=env)
            if result.returncode:
                sys.exit(f'cannot prepare review delta: git {args[0]} failed (exit {result.returncode}); '
                         'check the verified patches against the packet base and re-run --prepare-delta')
            return result.stdout

        trees = []
        for patch in (before, after):
            git('read-tree', base)
            if patch:
                git('apply', '--cached', '--whitespace=nowarn', '-', data=patch)
            trees.append(git('write-tree').decode().strip())
    result = subprocess.run([*make_diff_command, '--trees', worktree, base, *trees], stdout=subprocess.PIPE,
                            env=dict(os.environ, GIT_OPTIONAL_LOCKS='0'))
    if result.returncode:
        sys.exit(f'cannot prepare review delta: make-diff.sh --trees failed (exit {result.returncode}); '
                 'no review launched')
    return result.stdout


def prepare_launch(base, full, digest, history, make_diff_command, renderer_sha):
    previous = json.loads(history[-1]) if history else None
    number = previous['number'] + 1 if previous else 1
    key = sha(json.dumps([str(out), tag, digest]).encode())
    inputs = packet / 'review-inputs' / f'{number}-{key}'
    inputs.mkdir(parents=True, exist_ok=True)
    kept = inputs / 'full.patch'
    delta, delta_sha = None, None
    if previous:
        last_full = kept_bytes(previous.get('verified_diff'), previous['sha256'], 'full patch')
        before = None
        if previous['sha256'] != digest:
            before = last_full
        elif previous['delta'] is not None:
            delta, delta_sha = previous['delta'], previous['delta_sha256']
            kept_bytes(delta, delta_sha, 'delta')
            if previous.get('delta_renderer_sha256') != renderer_sha:
                # Older launchers recorded a full-patch renderer hash even for a delta rendered in
                # the worktree. Skip same-candidate retries to find the original before tree.
                earlier = (json.loads(row) for row in reversed(history[:-1]))
                predecessor = next((row for row in earlier if row['sha256'] != digest), None)
                if predecessor is None:
                    sys.exit('cannot rebuild review delta: no earlier review has a different full patch SHA-256; '
                             'restore the earlier review launch record from the packet backup before re-reviewing')
                before = kept_bytes(predecessor.get('verified_diff'), predecessor['sha256'], 'full patch')
        if before is not None:
            delta = str(inputs / 'delta.patch')
            data = patch_delta(base, before, full, make_diff_command)
            Path(delta).write_bytes(data)
            delta_sha = sha(data)
    kept.write_bytes(full)
    launch = dict(number=number, out=str(out), tag=tag, seats=seats, diff=str(diff), sha256=digest,
                  verified_diff=str(kept), delta=delta, delta_sha256=delta_sha)
    if delta is not None:
        launch['delta_renderer_sha256'] = renderer_sha
    return launch

def verified_patch(base, scratch):
    try:
        full = diff.read_bytes()
    except OSError as error:
        sys.exit(f'cannot read review diff {diff}: {error.strerror}; re-run make-diff.sh')
    digest = sha(full)
    make_diff_entry = fastlane / 'make-diff.sh'
    try:
        make_diff = make_diff_entry.resolve(strict=True)
        if make_diff.is_relative_to(worktree.resolve()):
            sys.exit(f'review make-diff.sh is inside the packet worktree: {make_diff}; no review launched')
        if make_diff.is_relative_to(packet.resolve()):
            sys.exit(f'review make-diff.sh is inside the packet folder: {make_diff}; no review launched')
        if not make_diff.is_file() or not os.access(make_diff, os.X_OK):
            sys.exit(f'{make_diff} is not an executable file; no review launched')
        make_diff_bytes = make_diff.read_bytes()
        make_diff_sha = sha(make_diff_bytes)
        current = scratch / 'diff.patch'
        snapshot = scratch / 'make-diff.sh'
        snapshot.write_bytes(make_diff_bytes)
        snapshot.chmod(0o700)
        # The declared interpreter can read the snapshot from a noexec scratch directory.
        header = make_diff_bytes.partition(b'\n')[0]
        interpreter = header[2:].strip().split(None, 1) if header.startswith(b'#!') else []
        command = [*interpreter, snapshot]
        result = subprocess.run([*command, worktree, base, current], stdout=subprocess.DEVNULL,
                                env=dict(os.environ, GIT_OPTIONAL_LOCKS='0'))
        if result.returncode:
            sys.exit(f'make-diff.sh failed (exit {result.returncode}); no review launched')
        actual = sha(current.read_bytes())
        if sha(make_diff.read_bytes()) != make_diff_sha:
            sys.exit(f'{make_diff} changed while verifying the review diff; no review launched')
    except (OSError, RuntimeError) as error:
        sys.exit(f'cannot verify the review diff with {make_diff_entry}: {error}')
    if digest != actual:
        sys.exit(f'review diff {diff} sha256 {digest} differs from candidate sha256 {actual}; '
                 're-run make-diff.sh and update the review brief before launching')
    return full, digest, make_diff, make_diff_sha, command


def launch_readers(launch, log_path, requested_mode, base, kept_brief, launch_receipt):
    reader_dirs = {str(out / seat) for seat in seats}
    launched = False
    mode_prefix = 'review mode: '
    env = dict(os.environ, FASTLANE_REVIEW_MODE=requested_mode, FASTLANE_REVIEW_BASE=base,
               FASTLANE_VERIFIED_PATCH=launch['verified_diff'],
               FASTLANE_REVIEW_PACKET=str(packet))
    fastlane_path = fastlane_entry.resolve(strict=True)
    launch.update(cfastlane_launcher=str(cfastlane_path), cfastlane_launcher_sha256=cfastlane_sha,
                  cfastlane_launcher_entry=str(cfastlane_entry), fastlane_launcher=str(fastlane_path),
                  fastlane_launcher_sha256=sha(fastlane_path.read_bytes()), fastlane_launcher_entry=str(fastlane_entry))
    # Register the output before invoking fastlane. A reader or probe may start even if the launcher
    # dies before the first reader confirmation that admits this output as a review round.
    with (packet / 'review-outputs.jsonl').open('a', encoding='utf-8') as outputs:
        outputs.write(json.dumps(str(out)) + '\n')
    with subprocess.Popen([fastlane_entry, worktree, kept_brief, out, tag, *seats],
                          stdout=subprocess.PIPE, text=True, env=env) as process:
        for line in process.stdout:
            if not launched and line.startswith(mode_prefix):
                mode, _, reason = line[len(mode_prefix):].strip().partition(' ')
                if mode not in ('internal', 'external') or not reason:
                    sys.exit('fastlane launcher printed an invalid review mode')
                launch.update(mode=mode, mode_reason=reason)
            # Record the first confirmation before a later probe can fail or be interrupted.
            # launch-unit.sh confirms startup after systemd-run. Probes have different directories.
            if not launched and line.startswith('started ') and line.rstrip('\n').partition(' -> ')[2] in reader_dirs:
                if 'mode' not in launch:
                    sys.exit('fastlane launcher did not print the review mode')
                frozen = json.loads((out / 'snapshot.json').read_text())
                reader_brief = out / 'review-brief.md'
                launch.update(snapshot_commit=frozen['commit'], snapshot=frozen['snapshot'],
                              verified_brief=str(reader_brief), brief_sha256=sha(reader_brief.read_bytes()),
                              codex_quota=frozen.get('codex_quota', 'unknown'))
                with tempfile.NamedTemporaryFile(mode='w', dir=launch_receipt.parent, delete=False) as receipt:
                    json.dump(launch, receipt)
                Path(receipt.name).replace(launch_receipt)
                with log_path.open('a', encoding='utf-8') as log:
                    fcntl.flock(log, fcntl.LOCK_EX)
                    log.write(json.dumps(launch) + '\n')
                launched = True
            print(line, end='', flush=True)
    return process.returncode


# Serialize launch records so a second review cannot change the delta's predecessor mid-launch.
marker_context = launch_marker() if prepare == 'no' else nullcontext()
with marker_context, (packet / 'review-launches.lock').open('a') as lock:
    if prepare == 'no':
        cfastlane_path = cfastlane_entry.resolve(strict=True)
        cfastlane_sha = sha(cfastlane_path.read_bytes())
        source = (fastlane / '../references/prompts.md').read_text()
        brief_bytes = brief_path.read_bytes()
        brief = brief_bytes.decode().replace('\r\n', '\n').replace('\r', '\n')
        template = source.split('## Review brief (', 1)[1].split('```markdown\n', 1)[1].split('\n```', 1)[0]
        instructions = template.split('\n\n', 2)[1]
        report = '\n## Report\n' + template.split('\n## Report\n', 1)[1]
        if instructions not in brief or not brief.rstrip().endswith(report.rstrip()):
            sys.exit('review brief reworded: keep fixed reviewer instructions and Report section unchanged')
    fcntl.flock(lock, fcntl.LOCK_EX)
    if out.exists():
        sys.exit(f'{out} exists: use a fresh --out and --tag for a retry or re-review')
    log_path = packet / 'review-launches.jsonl'
    rows = log_path.read_text().splitlines() if log_path.exists() else []
    requested_mode = json.loads((packet / 'config.json').read_text()).get('review_mode', 'auto')
    if requested_mode not in ('auto', 'external'):
        sys.exit('config.json review_mode must be auto or external')
    caller_mode = os.environ.get('FASTLANE_REVIEW_MODE', '')
    if caller_mode not in ('', 'auto', 'external'):
        sys.exit('FASTLANE_REVIEW_MODE must be auto, external, or empty')
    if caller_mode == 'external':
        requested_mode = 'external'
    base = (packet / 'base').read_text().strip()
    # The delta and full patch use the same captured make-diff.sh bytes.
    with tempfile.TemporaryDirectory() as scratch:
        full, digest, make_diff, make_diff_sha, command = verified_patch(base, Path(scratch))
        launch = prepare_launch(base, full, digest, rows, command, make_diff_sha)
    if prepare == 'yes':
        if launch['delta']:
            print(launch['delta'])
        sys.exit(0)

    refs = re.findall(r'^- The diff: `([^`\n]+)` \(sha256 ([0-9a-f]{64})\)\.', brief, re.M)
    if len(refs) != 1 or Path(refs[0][0]).resolve() != diff or refs[0][1] != digest:
        sys.exit(f'review brief must name {diff} and its sha256 {digest} on the fixed diff line')
    deltas = re.findall(r'^  the new delta: ([^\n]+)$', brief, re.M)
    if launch['delta']:
        if deltas != [f'`{launch["delta"]}`.']:
            sys.exit(f'review brief must name the generated delta {launch["delta"]}; '
                     'run --prepare-delta with the same options and update the re-review line')
        print(f'prepared review delta {launch["delta"]} (sha256 {launch["delta_sha256"]})', flush=True)
    elif deltas:
        sys.exit('review brief must omit the delta for a first launch or its seat retry')

    packet_key = sha(os.fsencode(packet.resolve()))
    receipt_dir = (Path.home() / '.local/state/cfastlane/review-briefs' / packet_key).resolve()
    if receipt_dir.is_relative_to(packet.resolve()) or receipt_dir.is_relative_to(worktree.resolve()):
        sys.exit('review launch receipt must be outside the packet and worktree')
    out_key = sha(os.fsencode(out))
    launch_receipt = receipt_dir / f'{out_key}.json'
    receipt_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=packet, prefix=f"{launch['number']}-",
                                     suffix=f'-{brief_path.name}', delete=False) as snapshot:
        snapshot.write(brief_bytes)
        kept_brief = Path(snapshot.name)
    started = datetime.now(timezone.utc)
    stamp = packet / 'review-start'
    if not stamp.exists() or not stamp.stat().st_size:
        stamp.write_text(f'{int(started.timestamp())}\n')
    launch['utc'] = started.isoformat()
    launch.update(make_diff=str(make_diff), make_diff_sha256=make_diff_sha)
    rc = launch_readers(launch, log_path, requested_mode, base, kept_brief, launch_receipt)
    sys.exit(rc if rc >= 0 else 128 - rc)
PY
