#!/bin/sh
# session.sh PKT [--restamp REASON] [NOTE_FILE]
#
# Start the packet's one combined session (it plans, implements, builds, reviews and judges), or
# resume it. The prompt points to the skill's Session rules.
#
#   session.sh PKT             first turn: the session reads PKT/task.md
#   session.sh PKT NOTE_FILE   later turn: resume the same session; it reads NOTE_FILE
#   session.sh --wait DEADLINE TURN_DIR   wait.sh results, plus 4 for a codex content-filter stop
#
# PKT/config.json needs "name" and "worktree". Each turn gets PKT/turns/N/session (unit, engine, effort, err,
# exit, answer.md, and out for codex); the unit is named cfl-NAME-sN. The first turn stamps
# PKT/meter-start, which the
# meter counts from, records the worktree's HEAD in PKT/base, and stamps config.json and base
# outside the packet. --restamp replaces the input stamp and records why. Inherited uncommitted work is kept,
# as in fastlane; save its resume copy before launching. A later turn always resumes the same session: its
# history comes back from cache, so nothing is read in twice.
# Engine: CFASTLANE_ENGINE, codex (the default) or claude, for quota balancing; anything else is
# refused. The first turn fixes it for the packet: a resume uses the first turn's engine and refuses
# a different CFASTLANE_ENGINE. Both engines record "session id: ID" in the turn's err.
# Model: CFASTLANE_MODEL (default gpt-6.2-sol, or claude-opus-5-5 for claude).
# Effort: high by default; CFASTLANE_REPAIR_XHIGH=1 selects xhigh for one resume per packet.
# Seats: fastlane's default seats, or FASTLANE_SEATS when set, as fastlane's review.sh checks and
# prints them, are written into the turn's prompt, so the session launches and counts only
# those seats.
# Timeout: CFASTLANE_TIMEOUT seconds (default 21600).
# Caps, exit file and the disk floor come from fastlane's launch-unit.sh.
set -eu
usage() {
  printf 'usage: %s PKT [--restamp REASON] [NOTE_FILE]\n       %s --wait DEADLINE TURN_DIR\n' "$0" "$0" >&2
  exit 2
}
H=$(cd "$(dirname "$0")" && pwd)
F=${CFASTLANE_FASTLANE_SCRIPTS:-$H/../../fastlane/scripts}
if [ "${1:-}" = --wait ]; then
  [ $# -eq 3 ] || usage
  rc=0
  "$F/wait.sh" "$2" "$3" || rc=$?
  # The filter line is codex's; a claude turn's refusal or limit stays an ordinary wait result.
  engine=codex; [ ! -s "$3/engine" ] || engine=$(cat "$3/engine")
  if [ "$rc" -eq 1 ] && [ "$engine" = codex ] && [ "$(cat "$3/exit")" = "exit-code exited 1" ] && [ -r "$3/err" ]; then
    # This is the CLI's terminal diagnostic. Ignore an earlier error superseded by another.
    last_error=$(sed -n '/^ERROR: /h; ${x;p;}' "$3/err") || exit "$rc"
    if [ "$last_error" = "ERROR: stream disconnected before completion: Incomplete response returned, reason: content_filter" ]; then
      printf 'CONTENT_FILTER %s\n' "$3"
      exit 4
    fi
  fi
  exit "$rc"
fi
[ $# -ge 1 ] || usage
PACKET=$1; shift
RESTAMP=
if [ "${1:-}" = --restamp ]; then
  [ $# -ge 2 ] || usage
  case $2 in *[![:space:]]*) RESTAMP=$2 ;; *) usage ;; esac
  shift 2
fi
[ $# -le 1 ] || usage
EFFORT=high
case ${CFASTLANE_REPAIR_XHIGH:-} in
  '') ;;
  1)
    [ $# -eq 1 ] || { echo "CFASTLANE_REPAIR_XHIGH=1 is allowed only on a resume" >&2; exit 2; }
    EFFORT=xhigh ;;
  *) echo "CFASTLANE_REPAIR_XHIGH must be unset, empty or 1" >&2; exit 2 ;;
esac
ENGINE=${CFASTLANE_ENGINE:-}
case "$ENGINE" in ''|codex|claude) ;; *) echo "CFASTLANE_ENGINE must be codex or claude: $ENGINE" >&2; exit 2 ;; esac
[ -x "$F/launch-unit.sh" ] || { echo "fastlane scripts not found at $F (install the fastlane skill beside this one)" >&2; exit 2; }
# The seats reach the session's review launches only through the prompt, checked here first.
SEATS=$("$F/review.sh" --seats) || exit 2
WAITS= EXTRAS=
for s in $SEATS; do
  case $s in
    opus|astra|sol) WAITS=$WAITS${WAITS:+ }$s ;;
    grok|neon) EXTRAS=$EXTRAS${EXTRAS:+ and }$s ;;
  esac
done
PROBES=
[ -z "$EXTRAS" ] || PROBES=" (it probes $EXTRAS)"
PKT=$(cd "$PACKET" && pwd)
[ -s "$PKT/config.json" ] || { echo "no $PKT/config.json" >&2; exit 2; }
PY=$(command -v python3)
NAME=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$PKT/config.json")
WT=$("$PY" -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["worktree"])' "$PKT/config.json")
case "$NAME" in ''|*[!A-Za-z0-9._-]*) echo "config name: letters, digits and . _ - only" >&2; exit 2 ;; esac
[ -d "$WT" ] || { echo "no worktree $WT" >&2; exit 2; }
mkdir -p "$PKT/turns"
N=1
while [ -e "$PKT/turns/$N" ]; do
  if [ "$EFFORT" = xhigh ] && [ -f "$PKT/turns/$N/session/effort" ]; then
    previous_effort=$(cat "$PKT/turns/$N/session/effort")
    if [ "$previous_effort" = xhigh ]; then
      echo "CFASTLANE_REPAIR_XHIGH=1 refused: xhigh was already used on turn $N" >&2
      exit 2
    fi
  fi
  N=$((N + 1))
done
if [ "$N" -gt 1 ]; then
  PREV=$PKT/turns/$((N - 1))/session
  [ -s "$PREV/exit" ] || { echo "turn $((N - 1)) has not ended ($PREV/exit missing)" >&2; exit 3; }
  # A session resumes only on the engine that started it; packets older than the switch ran codex.
  FIRST=codex; [ ! -s "$PKT/turns/1/session/engine" ] || FIRST=$(cat "$PKT/turns/1/session/engine")
  case "$FIRST" in codex|claude) ;; *) echo "unknown engine in $PKT/turns/1/session/engine: $FIRST" >&2; exit 2 ;; esac
  [ -z "$ENGINE" ] || [ "$ENGINE" = "$FIRST" ] \
    || { echo "the session started on $FIRST and resumes only there: unset CFASTLANE_ENGINE or set it to $FIRST" >&2; exit 2; }
  ENGINE=$FIRST
fi
ENGINE=${ENGINE:-codex}
# Find the CLI before anything is recorded, so a missing one leaves no unfinished turn behind.
if [ "$ENGINE" = claude ]; then
  CLAUDE=$HOME/.npm-global/bin/claude; [ -x "$CLAUDE" ] || CLAUDE=$(command -v claude)
else
  CODEX=$HOME/.npm-global/bin/codex; [ -x "$CODEX" ] || CODEX=$(command -v codex)
fi
TIMEOUT=$(command -v timeout)
if [ "${FASTLANE_TESTS:-off}" = on ]; then
  TESTS="Tests are back: run, fix, edit or add tests only as the task file says. If tests-back is complete, HEAD is the last accepted candidate in $PKT/candidate (or $PKT/base before the first commit), and git status --porcelain --untracked-files=all --ignore-submodules=none succeeds with empty output, record the suite result and finish the handoff without a new review."
else
  TESTS="Other tests are suspended: do not run, fix, edit or add them. For standalone builds, compile only what the task says gets deployed."
fi
TESTS="Run every check the task names as required, in full, including its tests. That is never a reason to stop. $TESTS"
if [ $# -eq 0 ]; then
  [ "$N" -eq 1 ] || { echo "turn $N needs a NOTE_FILE: the session is resumed, never restarted" >&2; exit 2; }
  [ -s "$PKT/task.md" ] || { echo "no $PKT/task.md" >&2; exit 2; }
  git -C "$WT" rev-parse HEAD > "$PKT/base"
  if [ -n "$RESTAMP" ]; then
    "$PY" -I "$H/close.py" --stamp-inputs "$PKT" "$RESTAMP"
  else
    "$PY" -I "$H/close.py" --stamp-inputs "$PKT"
  fi
  date +%s > "$PKT/meter-start"
  P="Read the task file $PKT/task.md in full before doing anything, then do exactly what it says."
  set --
  if [ "$ENGINE" = claude ]; then
    ID=$("$PY" -I -c 'import uuid; print(uuid.uuid4())')
    set -- --session-id "$ID"
  fi
else
  [ "$N" -gt 1 ] || { echo "no earlier turn to resume: run $0 PKT first" >&2; exit 2; }
  NOTE=$1; case "$NOTE" in /*) ;; *) NOTE=$(pwd)/$NOTE ;; esac
  [ -s "$NOTE" ] || { echo "no note file $NOTE" >&2; exit 2; }
  ID=$(sed -n 's/^session id: *\([A-Za-z0-9-][A-Za-z0-9-]*\).*/\1/p' "$PKT"/turns/*/session/err | head -n 1)
  [ -n "$ID" ] || { echo "no session id in $PKT/turns/*/session/err" >&2; exit 3; }
  if [ -n "$RESTAMP" ]; then "$PY" -I "$H/close.py" --stamp-inputs "$PKT" "$RESTAMP"; fi
  P="Read the note $NOTE and the current $PKT/task.md in full. Re-read any corrected packet files the note names, then continue under the same rules."
  if [ "$ENGINE" = claude ]; then set -- --resume "$ID"; else set -- resume "$ID"; fi
fi
P="$P Work only in $WT and under $PKT. Do not commit, push, deploy, change branches, stash, reset or write any issue tracker. Never lower a reviewer's P0/P1 yourself. $TESTS"
P="$P Read $H/../SKILL.md in full before working and follow its Session rules section, using $F/../references/prompts.md as the fixed review template."
P="$P On the packet's first review launch run $H/review.sh $PKT $SEATS$PROBES. This packet's review seats are $SEATS. Name them on every review.sh launch, after --out and --tag, except a failed seat's one retry, which names only that seat. Start judging when the required seats answer ($WAITS)."
T=$PKT/turns/$N
mkdir -p "$T/session"  # the turn exists from here on, whatever the launch does
printf '%s\n' "$ENGINE" > "$T/session/engine"
printf '%s\n' "$EFFORT" > "$T/session/effort"
TO=${CFASTLANE_TIMEOUT:-21600}
if [ "$ENGINE" = claude ]; then
  # A long working session: it keeps its transcript and the default prompt cache, and its shell calls
  # may run up to an hour, so a 55-minute wait.sh fits in one call. The wrapper writes the session id
  # to err, where codex prints its own, so the resume above and the meter read either engine.
  FASTLANE_CWD=$WT FASTLANE_PROMPT_DEADLINE=turn:$TO FASTLANE_TIMED_PROMPT=$P \
    "$F/launch-unit.sh" "cfl-$NAME-s$N" "$T/session" --stdout "$T/session/answer.md" -- \
    /bin/sh -c 'printf "session id: %s\n" "$0" >&2; exec "$@"' "$ID" \
    "$(command -v env)" -u CLAUDE_CODE_AUTO_COMPACT_WINDOW BASH_MAX_TIMEOUT_MS=3600000 \
    "$TIMEOUT" "$TO" "$CLAUDE" -p "$P" "$@" --model "${CFASTLANE_MODEL:-claude-opus-5-5}" --effort "$EFFORT" \
    --dangerously-skip-permissions --strict-mcp-config --mcp-config '{"mcpServers":{}}'
else
  FASTLANE_CWD=$WT FASTLANE_PROMPT_DEADLINE=turn:$TO FASTLANE_TIMED_PROMPT=$P \
    "$F/launch-unit.sh" "cfl-$NAME-s$N" "$T/session" -- \
    "$TIMEOUT" "$TO" "$CODEX" exec --color never "$@" --dangerously-bypass-approvals-and-sandbox \
    -m "${CFASTLANE_MODEL:-gpt-6.2-sol}" -c "model_reasoning_effort=$EFFORT" \
    -c model_auto_compact_token_limit=250000 -o "$T/session/answer.md" "$P"
fi
echo "turn $N: wait with $H/session.sh --wait DEADLINE $T/session"
