#!/bin/sh
# usage: relay.sh TARGET PANE "TEXT"
#   TARGET is "local" or an ssh target from the fleet file (user@host); PANE is a tmux pane id such as %4.
# Types TEXT into that Claude Code pane through relay-pane.sh (which refuses on an open dialog or a real draft).
# The text travels base64-encoded, so quotes, apostrophes, $ and backticks arrive unchanged.
here=$(cd "$(dirname "$0")" && pwd)
t="$1"; p="$2"
case "$p" in
  %*) case "${p#%}" in ''|*[!0123456789]*) echo "pane must look like %N"; exit 2 ;; esac ;;
  *) echo "pane must look like %N"; exit 2 ;;
esac
b=$(printf %s "$3" | base64 -w0) || exit 2
if [ "$t" = local ]; then
  sh "$here/relay-pane.sh" "$p" "$b"
else
  ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$t" "sh -s -- '$p' '$b'" < "$here/relay-pane.sh"
fi
