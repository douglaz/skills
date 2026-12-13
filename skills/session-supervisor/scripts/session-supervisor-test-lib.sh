#!/usr/bin/env bash
# Shared private home, tmux socket and transport fixtures for the supervisor tests.
HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
PASS=0 FAIL=0

pass() { PASS=$((PASS+1)); printf '  ok   %s\n' "$1"; }
fail() { FAIL=$((FAIL+1)); printf '  FAIL %s\n         %s\n' "$1" "$2"; }

WORK=$(mktemp -d)
WORK=$(cd "$WORK" && pwd -P)
trap 'cleanup' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cleanup() {
  if [[ -S "$WORK/tmux.sock" ]]; then
    "$SUPERVISOR_TMUX" -S "$WORK/tmux.sock" kill-server
  fi
  rm -rf -- "$WORK"
}

unset TMUX TMUX_PANE SUPERVISOR_TMUX_SOCKET
unset SUPERVISOR_RELAY_CHUNK_CHARS SUPERVISOR_RELAY_PAUSE_SEC SUPERVISOR_RELAY_MAX_CHARS
unset SUPERVISOR_RELAY_WRAP_RESERVE_COLS
export HOME="$WORK/home" LC_ALL=C.UTF-8 TMUX_TMPDIR="$WORK"
export XDG_STATE_HOME="$WORK/state"
export SUPERVISOR_SOCKET="$WORK/tmux.sock"
SUPERVISOR_TMUX=$(command -v tmux)
export SUPERVISOR_TMUX
export SUPERVISOR_BRIEF_FIXTURE_ROOT="$WORK/local-briefs"
SUPERVISOR_TEST_TIMEOUT=$(command -v timeout)
export SUPERVISOR_TEST_TIMEOUT
fleet="$HOME/.config/session-supervisor/fleet"
projects="$HOME/.claude/projects"
mkdir -p "$WORK/bin" "$(dirname "$fleet")" "$projects/fixture"
printf 'local\n' > "$fleet"
: > "$WORK/sends"
: > "$WORK/ssh.calls"

payload=$(cat <<'TEXT'
He said "it's $5", used `ticks` and C:\path\file.
Second line: café 雪.
TEXT
)
expected=${payload//$'\n'/ }
marker=$'❯\u00a0'
aligned_payload='1234567890123456789012345678901234 go ahead once all private fixture checks have passed and every result is recorded.'

# Force every call, including those inside the shipped scripts, onto one socket.
cat > "$WORK/bin/tmux" <<'SH'
#!/bin/sh
if [ "$1" = -S ]; then
  [ "$2" = "$SUPERVISOR_SOCKET" ] || exit 1
  shift 2
fi
if [ "$1" = send-keys ]; then printf 'send-keys\n' >> "$TMUX_TMPDIR/sends"; fi
# Release the delayed fixture only after the first post-send capture returns the old frame.
if [ "$1" = display-message ] && [ -f "$TMUX_TMPDIR/delayed-pane" ] &&
   read -r delayed_pane prior_sends < "$TMUX_TMPDIR/delayed-pane" && [ "$4" = "$delayed_pane" ] &&
   [ "$(wc -l < "$TMUX_TMPDIR/sends")" -gt "$prior_sends" ] &&
   [ ! -e "$TMUX_TMPDIR/delayed-redraw" ]; then
  "$SUPERVISOR_TMUX" -S "$SUPERVISOR_SOCKET" -f /dev/null "$@"
  status=$?
  : > "$TMUX_TMPDIR/delayed-redraw"
  exit "$status"
fi
exec "$SUPERVISOR_TMUX" -S "$SUPERVISOR_SOCKET" -f /dev/null "$@"
SH
cat > "$WORK/bin/ssh" <<'SH'
#!/bin/sh
printf 'called\n' >> "$TMUX_TMPDIR/ssh.calls"
if [ "$#" -lt 6 ] || [ "$1" != -o ] || [ "$2" != BatchMode=yes ] ||
   [ "$3" != -o ] || [ "$4" != ConnectTimeout=10 ]; then
  echo 'unexpected SSH arguments' >&2
  exit 1
fi
shift 4
if [ "$1" = -- ]; then shift; fi
export SUPERVISOR_BRIEF_FIXTURE_ROOT="$TMUX_TMPDIR/remote-briefs"
case "$1" in
  fixture@host.invalid)
    if [ -f "$TMUX_TMPDIR/next-utc-second" ]; then
      mv -- "$TMUX_TMPDIR/next-utc-second" "$TMUX_TMPDIR/utc-second" || exit 1
    fi
    cd "$HOME" && exec sh -c "$2"
    ;;
  stalled@host.invalid)
    cd "$TMUX_TMPDIR/remote-home" || exit 1
    printf 'fixture transport reader@example.invalid nsec1qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq\n' >&2
    exec sh -c "$2"
    ;;
  no-projects.invalid) cd "$TMUX_TMPDIR/empty-host" && exec sh -c "$2" ;;
  plan-failure.invalid)
    cd "$HOME" || exit 1
    case "$2" in *'supervisor program boundary'*) echo 'fixture plan check failed'; exit 1 ;; esac
    exec sh -c "$2"
    ;;
  plan-move.invalid)
    cd "$HOME" || exit 1
    case "$2" in
      *'supervisor program boundary'*)
        if [ -f "$TMUX_TMPDIR/next-registry" ]; then
          mv -- "$TMUX_TMPDIR/next-registry" "$HOME/.config/session-supervisor/plans.tsv" || exit 1
        fi
        ;;
    esac
    exec sh -c "$2"
    ;;
  unreachable.invalid) echo 'fixture host unavailable' >&2; exit 255 ;;
  *) echo 'unexpected fixture host' >&2; exit 1 ;;
esac
SH
cat > "$WORK/bin/timeout" <<'SH'
#!/bin/sh
# The local and fake-SSH round both send the brief scanner over stdin.
if [ "$#" -eq 5 ] && [ "$2 $3 $4 $5" = 'python3 -I - /var/tmp' ]; then
  set -- "$1" "$2" "$3" "$4" "$SUPERVISOR_BRIEF_FIXTURE_ROOT"
fi
exec "$SUPERVISOR_TEST_TIMEOUT" "$@"
SH
chmod +x "$WORK/bin/tmux" "$WORK/bin/ssh" "$WORK/bin/timeout"

# Run the fake app under a name scan-round recognizes as a pane command.
ln -s "$(command -v python3)" "$WORK/bin/claude"
export PATH="$WORK/bin:$PATH"
cp -- "$HERE/session-supervisor-test-pane.py" "$WORK/pane.py"

if ! empty=$(tmux new-session -d -P -F '#{pane_id}' -s supervisor-test -x 180 -y 30 \
       claude -I "$WORK/pane.py" empty "$WORK/empty.input" "$expected") ||
   ! socket=$(tmux display-message -p '#{socket_path}') ||
   [[ "$socket" != "$SUPERVISOR_SOCKET" || ! -S "$socket" ]]; then
  fail 'isolated tmux server' 'could not prove the server is using the private socket'
  exit 1
fi

new_pane() {
  tmux new-window -d -P -F '#{pane_id}' -t supervisor-test: -n "$1" \
    claude -I "$WORK/pane.py" "$1" "$WORK/$2.input" "${3:-$expected}"
}

new_width_pane() {
  local width=$1 fixture=$2 kind=${3:-burst-wrap} height=${4:-50}
  tmux new-session -d -P -F '#{pane_id}' -s "$fixture" -x "$width" -y "$height" \
    claude -I "$WORK/pane.py" "$kind" "$WORK/$fixture.input" "$expected"
}

wait_for_prompt() {
  local pane=$1 expected=$2 capture attempt
  for ((attempt=0; attempt<50; attempt++)); do
    capture=$(tmux capture-pane -p -t "$pane") || return 1
    if grep -Fxq -- "$expected" <<< "$capture"; then return 0; fi
    sleep 0.1
  done
  fail 'fixture prompt' "pane $pane did not show $expected"
  return 1
}

expect_delivery() {
  local name=$1 target=$2 pane=$3 fixture=$4 text=${5:-$payload} out rc=0 capture
  local expected_sends=${6:-} sends
  local expected=${text//$'\n'/ }
  local -a relay_args=("$text")
  if (( $# > 6 )); then
    relay_args=("${@:7}")
  fi
  sends=$(wc -l < "$WORK/sends")
  out=$("$HERE/relay.sh" "$target" "$pane" "${relay_args[@]}") || rc=$?
  capture=$(tmux capture-pane -p -t "$pane")
  if [[ $rc -ne 0 ]]; then
    if [[ $fixture == burst-* && $capture == *'[Pasted text #1]'* ]]; then
      out+=" (fixture showed [Pasted text #1])"
    fi
    fail "$name" "exit $rc: $out"
  elif ! cmp -s "$WORK/$fixture.input" <(printf '%s\r' "$expected"); then
    fail "$name" 'the pane did not receive the exact text and one Enter'
  elif [[ -n $expected_sends && $(wc -l < "$WORK/sends") != "$((sends + expected_sends))" ]]; then
    fail "$name" 'the relay used an unexpected number of pieces or Enter keys'
  elif [[ $fixture != *-wrap ]] && ! grep -Fxq -- "$marker$expected" <<< "$capture"; then
    fail "$name" 'the fake program did not echo the full message'
  elif [[ $fixture == remote && ! -s "$WORK/ssh.calls" ]]; then
    fail "$name" 'the fake ssh was not called'
  elif [[ "$out" != "$pane: typed, seen in pane" ]]; then
    fail "$name" 'relay output included content beyond the delivery status'
  else
    pass "$name"
  fi
}

expect_refusal() {
  local name=$1 pane=$2 want=$3 fixture=$4 reason=${5:-} out sends rc=0
  local -a relay_args=("${6:-$payload}")
  if (( $# > 6 )); then
    relay_args=("${@:6}")
  fi
  sends=$(wc -l < "$WORK/sends")
  out=$("$HERE/relay.sh" local "$pane" "${relay_args[@]}") || rc=$?
  if [[ $rc -ne $want ]]; then
    fail "$name" "expected exit $want, got $rc: $out"
  elif [[ -s "$WORK/$fixture.input" || $(wc -l < "$WORK/sends") != "$sends" ]]; then
    fail "$name" 'the pane received input during a refusal'
  elif [[ -n $reason && $out != "$pane: $reason" ]]; then
    fail "$name" "unexpected refusal: $out"
  else
    pass "$name"
  fi
}

burst_text() {
  python3 -I -c 'import sys
size = int(sys.argv[1])
words = "Owner answer with café notes and a harmless confirmation for the fixture. "
print((words * size)[:size].rstrip().ljust(size, "x"))' "$1"
}

finish_supervisor_test() {
  printf '\n%s: %s passed, %s failed\n' "${0##*/}" "$PASS" "$FAIL"
  [[ $FAIL -eq 0 ]]
}
