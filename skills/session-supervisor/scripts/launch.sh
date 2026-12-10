#!/usr/bin/env bash
set -uo pipefail
dry_run=false
if [[ ${1:-} == --dry-run ]]; then
  dry_run=true
  shift
fi
case "${1:-}" in
  watchdog) memory=256M cpu=50% ;;
  standby) memory=128M cpu=20% ;;
  *) printf 'usage: launch.sh [--dry-run] watchdog|standby\n' >&2; exit 2 ;;
esac
[[ $# -eq 1 ]] || exit 2
role=$1
here=$(cd "$(dirname "$0")" && pwd)
source "$here/watchdog-common.sh"

if [[ ! -v XDG_RUNTIME_DIR ]]; then
  uid=$(id -u) || exit 1
  export XDG_RUNTIME_DIR="/run/user/$uid"
fi
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS-unix:path=$XDG_RUNTIME_DIR/bus}
cmd=(systemd-run --user "--unit=supervisor-$role" --collect
  -p Type=exec -p "MemoryMax=$memory" -p MemorySwapMax=0 -p OOMPolicy=continue -p "CPUQuota=$cpu"
  -p CPUWeight=20 -p IOWeight=20)
for setting in PATH HOME XDG_STATE_HOME XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS TMUX_TMPDIR \
               SUPERVISOR_CONFIG_DIR "${supervisor_settings[@]}"; do
  if [[ -v $setting ]]; then
    cmd+=(-E "$setting")
  fi
done
if [[ $role == watchdog ]]; then
  # Use the caller's server, even when the user manager has a different TMUX value.
  cmd+=(-E "TMUX=${TMUX-}")
fi
cmd+=("$here/$role.sh")
if $dry_run; then
  printf 'XDG_RUNTIME_DIR=%q DBUS_SESSION_BUS_ADDRESS=%q' "$XDG_RUNTIME_DIR" "$DBUS_SESSION_BUS_ADDRESS"
  printf ' %q' "${cmd[@]}"
  printf '\n'
else
  exec "${cmd[@]}"
fi
