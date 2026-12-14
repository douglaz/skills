# Local pre-review

## Fork bases

Identify the fork and its parent. Look for an open PR in **both** using the head
owner and branch. If both match, use a unique match on the exact head commit.
Stop on ambiguous results or lookup failures. For an existing PR use its base
repository and branch. Before opening a PR use the intended upstream repository
and its default branch unless the project specifies another target. Never use
the feature branch's own tracking ref as the base.

Set `BASE_REMOTE` to the base repository's clone URL and `BASE_NAME` to its branch.

```bash
DIFF_BASE="refs/remotes/prbase/$BASE_NAME"
git fetch -q "$BASE_REMOTE" "+refs/heads/$BASE_NAME:$DIFF_BASE" || exit 1
git rev-parse --verify "$DIFF_BASE^{commit}" >/dev/null || exit 1
```

## Preparing review mode

Use Bash at the worktree root. Set `SKILL_DIR` to this skill's absolute path,
`REVIEW_DIR` to the private output folder and `DIFF_BASE` to the resolved base.
External mode reads trusted rules from that base. If preparation fails skip the
optional review and report it as unrun.

```bash
case ${FASTLANE_REVIEW_MODE:-} in
  ''|auto|external) ;;
  *) echo "FASTLANE_REVIEW_MODE must be auto, external, or empty" >&2; exit 2 ;;
esac
REVIEW_MODE='external detector-missing'
if [ -f "$SKILL_DIR/scripts/review-mode.py" ]; then
  REVIEW_MODE=$(env "FASTLANE_REVIEW_MODE=${FASTLANE_REVIEW_MODE:-}" python3 -I "$SKILL_DIR/scripts/review-mode.py" "$PWD" "$DIFF_BASE") \
    || REVIEW_MODE='external detector-error'
fi
printf 'review mode: %s\n' "$REVIEW_MODE"
REVIEW_CONTEXT=
CLAUDE_REVIEW_FLAGS=()
if [[ $REVIEW_MODE != internal\ * ]]; then
  REVIEW_CONTEXT=$(python3 -I "$SKILL_DIR/scripts/review-mode.py" --context "$PWD" "$DIFF_BASE" "$REVIEW_DIR/trusted-rules") \
    || exit 1
  CLAUDE_REVIEW_FLAGS=(--safe-mode --strict-mcp-config --mcp-config '{"mcpServers":{}}')
fi
```

## Resolving the Claude reviewer's model

Use this block in the probe child described in the main skill. The default is
opus alone. An explicit space-separated ladder replaces it. Keep the external
mode restrictions on both probe and review.

```bash
if [ -z "${TO:-}" ]; then
  TO=""
  for _c in timeout gtimeout; do
    if command -v "$_c" >/dev/null 2>&1 && "$_c" --kill-after=1s 1s true >/dev/null 2>&1; then
      TO=$(command -v "$_c"); break
    fi
  done
fi
[ -n "$TO" ] || { echo "no GNU timeout (nor gtimeout) — cannot bound the probe"; exit 1; }
CLAUDE_MODEL_LADDER="${CLAUDE_REVIEWER_MODELS:-opus}"
CLAUDE_MODEL=""
PROBE_REVIEW_FLAGS=()
if [[ ${REVIEW_MODE:-} == external\ * ]]; then
  PROBE_REVIEW_FLAGS=(--safe-mode --strict-mcp-config --mcp-config '{"mcpServers":{}}')
fi
_pj=$(mktemp) || { echo "cannot create the probe scratch file"; exit 1; }
for _m in $CLAUDE_MODEL_LADDER; do
  _rc=0
  "$TO" --kill-after=15 90 env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m claude -p 'Reply with exactly: PANEL_OK' \
    --model "$_m" --output-format json \
    --tools "Read" --allowedTools "Read" --disallowedTools "Edit,Write,NotebookEdit" \
    "${PROBE_REVIEW_FLAGS[@]+"${PROBE_REVIEW_FLAGS[@]}"}" \
    </dev/null >"$_pj" 2>/dev/null || _rc=$?
  if [ "$_rc" -eq 0 ] \
     && jq -e '(.is_error | not) and ((.result // "") != "")' <"$_pj" >/dev/null 2>&1; then
    CLAUDE_MODEL="$_m"; break
  fi
  echo "claude reviewer: '$_m' did not answer (exit $_rc)"
done
rm -f "$_pj"
if [ -n "$CLAUDE_MODEL" ]; then
  echo "claude reviewer: using $CLAUDE_MODEL"
else
  echo "no ladder candidate answered — the Claude reviewer is UNAVAILABLE for this run"
fi
```
