#!/bin/sh
# review-context.sh WORKTREE BASE RULES_DIR (an empty BASE uses the default)
# Create the trusted rules folder and print the external-mode prompt sentence.
set -eu
exec python3 -I "$(dirname "$0")/review-mode.py" --context "$@"
