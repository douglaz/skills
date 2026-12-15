# Retired probe fixture

This excerpt from the installer tests exercised the reviewer probe in `reviewer-panel.md`.

```bash
awk '/^```bash$/ { code=1; next } code && /^```$/ { exit } code { print }' \
  "$panel" >"$b/probe.bash"
cat >"$b/bin/claude" <<'PROBE_STUB'
#!/bin/sh
printf '%s\n' "$PROBE_REPLY"
exit "$PROBE_RC"
PROBE_STUB
chmod +x "$b/bin/claude"
for probe_case in success failed error malformed; do
  reply='{"is_error":false,"result":"PANEL_OK"}'; probe_rc=0
  case $probe_case in
    failed) probe_rc=9 ;;
    error) reply='{"is_error":true,"result":"PANEL_OK"}' ;;
    malformed) reply='{' ;;
  esac
  (
    set -euo pipefail
    export PATH="$b/bin:$PATH" PROBE_REPLY="$reply" PROBE_RC="$probe_rc"
    TMPDIR=$b CLAUDE_REVIEWER_MODELS=fable
    source "$b/probe.bash"
    [[ $probe_case == success && $CLAUDE_MODEL == fable || $probe_case != success && -z $CLAUDE_MODEL ]]
  ) >"$b/out" 2>"$b/err"; rc=$?
  t="reviewer probe: $probe_case"
  if [[ $rc -eq 0 ]]; then pass "$t"; else fail "$t" "exit $rc: $(<"$b/err")"; fi
done

# With no pin, the default ladder is opus alone: fable is never probed, not even as a
# fallback when opus fails (owner, 2026-11-19: fable runs only when a caller names it).
cat >"$b/bin/claude" <<'PROBE_STUB'
#!/bin/sh
while [ $# -gt 0 ]; do
  if [ "$1" = --model ]; then printf '%s\n' "$2" >>"$PROBE_LOG"; fi
  shift
done
printf '%s\n' "$PROBE_REPLY"
exit "$PROBE_RC"
PROBE_STUB
for probe_case in success failed; do
  probe_rc=0; [[ $probe_case == failed ]] && probe_rc=9
  : >"$b/probe.log"
  (
    set -euo pipefail
    unset CLAUDE_REVIEWER_MODELS
    export PATH="$b/bin:$PATH" PROBE_REPLY='{"is_error":false,"result":"PANEL_OK"}' \
      PROBE_RC="$probe_rc" PROBE_LOG="$b/probe.log"
    TMPDIR=$b
    source "$b/probe.bash"
    [[ $probe_case == success && $CLAUDE_MODEL == opus || $probe_case == failed && -z $CLAUDE_MODEL ]]
    [[ $(<"$PROBE_LOG") == opus ]]
  ) >"$b/out" 2>"$b/err"; rc=$?
  t="reviewer probe default ladder is opus alone: $probe_case"
  if [[ $rc -eq 0 ]]; then pass "$t"; else fail "$t" "exit $rc, probed: $(<"$b/probe.log")"; fi
done
```
