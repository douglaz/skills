#!/usr/bin/env bash
set -uo pipefail
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --once && $1 != --check ) ]]; then
  printf 'usage: watchdog.sh [--once|--check]\n' >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
source "$here/watchdog-common.sh"

role=watchdog
load_settings || exit 2
# TMUX prefixes the originating socket path to the server PID and session number.
origin=${TMUX-}
origin=${origin%,*}
: "${SUPERVISOR_TMUX_SOCKET:=${origin%,*}}"
if [[ -n $SUPERVISOR_TMUX_SOCKET && $SUPERVISOR_TMUX_SOCKET != /* ]]; then
  log 'SUPERVISOR_TMUX_SOCKET must be an absolute path' >&2
  exit 2
fi
: "${SUPERVISOR_WATCHDOG_INTERVAL_SEC=300}" "${SUPERVISOR_STALE_MIN=75}"
: "${SUPERVISOR_NUDGE_REPEAT_MIN=30}" "${SUPERVISOR_BUSY_MIN=180}"
: "${SUPERVISOR_QUESTION_MIN=30}" "${SUPERVISOR_WATCHDOG_ALERT_MIN=60}"
if [[ ! ${SUPERVISOR_PANE:-} =~ ^%[0-9]+$ ]]; then
  log 'watchdog requires SUPERVISOR_PANE to be a tmux pane ID (%N)' >&2
  exit 2
fi
positive_integer SUPERVISOR_WATCHDOG_INTERVAL_SEC || exit 2
for setting in SUPERVISOR_STALE_MIN SUPERVISOR_NUDGE_REPEAT_MIN SUPERVISOR_BUSY_MIN \
               SUPERVISOR_QUESTION_MIN SUPERVISOR_WATCHDOG_ALERT_MIN; do
  nonnegative_integer "$setting" || exit 2
done
alert_min=$SUPERVISOR_WATCHDOG_ALERT_MIN

pane_action() (
  unset TMUX TMUX_PANE
  SUPERVISOR_TMUX_SOCKET=$SUPERVISOR_TMUX_SOCKET \
    sh "$here/relay-pane.sh" "$1" "$SUPERVISOR_PANE" "${@:2}"
)

observe() {
  now=$(date +%s) || return
  last_round=$(read_stamp "$state/last-round") || return
  round_age=$((now - last_round))
  local observation
  observation=$(pane_action --watchdog-state) || return
  IFS=' ' read -r pane_state question_id <<< "$observation"
}

same_question_reflow() {
  local old_id old_size old_scope old_clipped old_menu old_full new_id new_size new_scope new_clipped new_menu
  IFS=. read -r old_id old_size old_scope old_clipped old_menu old_full <<< "$1"
  IFS=. read -r new_id new_size new_scope new_clipped new_menu <<< "$2"
  if [[ $old_id == "$new_id" ]]; then
    return 0
  fi
  # A cropped capture cannot repeat the full digest. Across a resize, keep the
  # timer only if the visible choices share an unchanged suffix in the same pane.
  # When the full question returns, also verify it against the last full capture.
  [[ -n $old_size && $old_size != "$new_size" && $old_scope == "$new_scope" &&
     ( $old_clipped == 1 || $new_clipped == 1 ) && -n $old_menu && -n $new_menu &&
     ( $new_clipped == 1 || -z $old_full || $old_full == "$new_id" ) &&
     ( $old_menu == *"$new_menu" || $new_menu == *"$old_menu" ) ]]
}

question_timer() {
  local file="$state/question" previous= since= status=
  if [[ -f $file ]]; then
    read -r previous since status < "$file" || true
  fi
  if [[ $pane_state != question ]]; then
    # An unrecognized or obscured dialog can still be the same question.
    if [[ $status != attempted || $pane_state == idle-empty || $pane_state == idle-draft ]]; then
      rm -f -- "$file" || return
    fi
    return 0
  fi
  # A redraw can change the fingerprint while the same question is visible.
  # An active composer establishes that a previous question is gone.
  if [[ $status == attempted ]]; then
    return 0
  fi
  local previous_record="$previous $since $status" full_digest=
  if [[ $status != waiting || ! $since =~ ^[1-9][0-9]{0,11}$ ]] ||
     ! same_question_reflow "$previous" "$question_id"; then
    since=$now
  elif [[ $previous =~ \.([0-9a-f]{64})$ ]]; then
    full_digest=${BASH_REMATCH[1]}
  fi
  if [[ $question_id == *.0.* ]]; then
    full_digest=${question_id%%.*}
  fi
  local waiting_record="$question_id.$full_digest $since waiting"
  if [[ $previous_record != "$waiting_record" ]]; then
    save_state "$file" "$waiting_record" || return
  fi
  if old_enough "$since" "$SUPERVISOR_QUESTION_MIN"; then
    save_state "$file" "$question_id $since attempted" || return
    if pane_action --escape-question "$question_id" >/dev/null; then
      log 'sent Escape to the unanswered question dialog'
    else
      log 'question changed or Escape could not be sent'
    fi
  fi
}

nudge() {
  local mark="$state/nudged" text='Check the other sessions for anything that needs the owner.'
  old_enough "$(read_stamp "$mark")" "$SUPERVISOR_NUDGE_REPEAT_MIN" || return 0
  # A failed delivery confirmation can still mean text was typed. Rate-limit attempts.
  save_state "$mark" "$now" || return
  if pane_action --nudge "$(printf '%s' "$text" | base64 -w0)" >/dev/null; then
    log 'nudged supervisor'
  else
    log 'round request refused or delivery unconfirmed'
  fi
}

push_heartbeat() {
  [[ -n ${SUPERVISOR_STANDBY_TARGET:-} ]] || return 0
  local remote
  # Write each stamp atomically, with alive last. Use the receiving clock for its alive stamp.
  remote='set -eu
umask 077
dir=${XDG_STATE_HOME:-$HOME/.local/state}/session-supervisor
mkdir -p "$dir"
round=$(mktemp "$dir/primary-last-round.XXXXXX")
alive=
trap '\''rm -f -- "$round" "${alive:-}"'\'' EXIT
alive=$(mktemp "$dir/primary-alive.XXXXXX")
cat > "$round"
date +%s > "$alive"
mv -fT -- "$round" "$dir/primary-last-round"
mv -fT -- "$alive" "$dir/primary-alive"'
  if ! printf '%s\n' "$last_round" |
       timeout "$SUPERVISOR_IO_TIMEOUT_SEC" ssh -o BatchMode=yes \
         -o "ConnectTimeout=$SUPERVISOR_IO_TIMEOUT_SEC" -- "$SUPERVISOR_STANDBY_TARGET" \
         "$remote" >/dev/null 2>&1; then
    log 'heartbeat to standby failed'
  fi
}

pass_once() {
  observe || return
  question_timer || return
  if [[ $pane_state == gone ]]; then
    alert gone || return
  elif (( last_round == 0 || round_age < 0 || round_age > SUPERVISOR_STALE_MIN * 60 )); then
    case $pane_state in
      idle-empty) nudge || return ;;
      question|permission|dialog) alert blocked || return ;;
      idle-draft|unknown) alert draft || return ;;
      busy)
        if (( last_round == 0 || round_age < 0 || round_age > SUPERVISOR_BUSY_MIN * 60 )); then
          alert stuck || return
        fi
        ;;
    esac
  fi
  push_heartbeat
}

if [[ ${1:-} == --check ]]; then
  observe || exit 1
  age=unknown
  if (( last_round != 0 && round_age >= 0 )); then
    age=$((round_age / 60))
  fi
  printf 'pane=%s round_age_min=%s\n' "$pane_state" "$age"
  exit
fi
open_state || exit 1
flock -n "$state_lock" || { log 'watchdog already running' >&2; exit 1; }
while true; do
  pass_once || exit 1
  [[ ${1:-} == --once ]] && exit 0
  sleep "$SUPERVISOR_WATCHDOG_INTERVAL_SEC"
done
