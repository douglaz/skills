#!/bin/sh
# usage: relay.sh TARGET PANE "TEXT"
#        relay.sh TARGET PANE --owner-answer "QUESTION" "ANSWER" "SHOWN" "COMMENTARY"
#   TARGET is "local" or an ssh target from the fleet file (user@host). PANE has the form %N.
#   Pass "" for SHOWN or COMMENTARY to omit that field.
# Types the message into that Claude Code pane through relay-pane.sh (which refuses on an open dialog or a real draft).
# The text travels base64-encoded, so quotes, apostrophes, $ and backticks arrive unchanged.
here=$(cd "$(dirname "$0")" && pwd)
t="$1"; p="$2"
case "$p" in
  %*) case "${p#%}" in ''|*[!0123456789]*) echo "pane must look like %N"; exit 2 ;; esac ;;
  *) echo "pane must look like %N"; exit 2 ;;
esac
text=$3
if [ "$#" -gt 3 ] && [ "$3" = --owner-answer ]; then
  if [ "$#" -ne 7 ]; then
    echo 'usage: relay.sh TARGET PANE --owner-answer "QUESTION" "ANSWER" "SHOWN" "COMMENTARY"' >&2
    exit 2
  fi
  text="Question: $4 Owner: \"$5\""
  if [ -n "$6" ]; then
    text="$text Shown: $6"
  fi
  if [ -n "$7" ]; then
    text="$text Relayer adds: $7"
  fi
fi
b=$(printf %s "$text" | base64 -w0) || exit 2
if [ "$t" = local ]; then
  sh "$here/relay-pane.sh" "$p" "$b"
else
  ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$t" "sh -s -- '$p' '$b'" < "$here/relay-pane.sh"
fi
