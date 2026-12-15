#!/bin/sh
# review-mode.sh WORKTREE [BASE]
set -eu
exec python3 -I "$(dirname "$0")/review-mode.py" "$@"
