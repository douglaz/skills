#!/usr/bin/env bash
# Notify the owner about a decision in the text report without exposing the topic to the session.
set -uo pipefail
if [[ $# -ne 0 ]]; then
  printf 'usage: decision-alert.sh\n' >&2
  exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
source "$here/watchdog-common.sh"

role=supervisor
load_settings || exit 2
: "${SUPERVISOR_WATCHDOG_ALERT_MIN=60}"
nonnegative_integer SUPERVISOR_WATCHDOG_ALERT_MIN || exit 2
alert_min=$SUPERVISOR_WATCHDOG_ALERT_MIN
open_state || exit 1
flock -n "$state_lock" || exit 1
now=$(date +%s) || exit 1
alert owner-decision
