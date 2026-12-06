#!/usr/bin/env bash
set -uo pipefail
if [[ $# -gt 1 || ( $# -eq 1 && $1 != --once ) ]]; then
  printf 'usage: standby.sh [--once]\n' >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
source "$here/watchdog-common.sh"

role=standby
load_settings || exit 2
: "${SUPERVISOR_STANDBY_INTERVAL_SEC=600}" "${SUPERVISOR_ALIVE_MIN=20}"
: "${SUPERVISOR_STANDBY_ROUND_MIN=120}" "${SUPERVISOR_STANDBY_ALERT_MIN=120}"
positive_integer SUPERVISOR_STANDBY_INTERVAL_SEC || exit 2
for setting in SUPERVISOR_ALIVE_MIN SUPERVISOR_STANDBY_ROUND_MIN SUPERVISOR_STANDBY_ALERT_MIN; do
  nonnegative_integer "$setting" || exit 2
done
alert_min=$SUPERVISOR_STANDBY_ALERT_MIN

pass_once() {
  local alive round
  now=$(date +%s) || return
  alive=$(read_stamp "$state/primary-alive") || return
  round=$(read_stamp "$state/primary-last-round") || return
  if old_enough "$alive" "$SUPERVISOR_ALIVE_MIN" || (( alive > now )); then
    alert primary-down || return
  fi
  if old_enough "$round" "$SUPERVISOR_STANDBY_ROUND_MIN" || (( round > now )); then
    alert rounds-stopped || return
  fi
}

open_state || exit 1
flock -n "$state_lock" || { log 'standby already running' >&2; exit 1; }
while true; do
  pass_once || exit 1
  [[ ${1:-} == --once ]] && exit 0
  sleep "$SUPERVISOR_STANDBY_INTERVAL_SEC"
done
