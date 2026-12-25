#!/usr/bin/env bash
# Pass arguments through to the collector after checking for active runs.
set -eu
umask 077
ledger=$HOME/.local/state/run-ledger
mkdir -p "$ledger"
exec 9>>"$ledger/launch.lock"
flock -n 9 || { echo "Nix GC interlock: a launch or collection is in progress" >&2; exit 3; }
if ! units=$(systemctl --user list-units --type=service --state=active,activating,deactivating --no-legend \
  '*-build*' '*-maint*' '*-fix*' '*-reopen*' '*-review*'); then
  echo "Nix GC interlock: cannot list running services" >&2
  exit 3
fi
if [[ $units == *[![:space:]]* ]]; then
  echo "Nix GC interlock: build, maintenance, repair or review services are active" >&2
  exit 3
fi
nix-collect-garbage "$@" 9>&-
