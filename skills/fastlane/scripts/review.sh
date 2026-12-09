#!/bin/sh
# review.sh WORKTREE BRIEF_FILE OUT_DIR TAG [SEAT...]
#
# Launch one read-only reader per seat, each as its own capped unit named fastlane-TAG-SEAT.
# Seats default to: opus sol grok neon (grok and neon each only when its one-word probe answers).
# astra and fable are seated only when named, e.g. opus astra sol grok neon fable (never wait on fable).
# Each OUT_DIR/SEAT gets unit, err, exit and answer.md.
# Models: FASTLANE_OPUS_MODEL (claude-opus-5-5), FASTLANE_FABLE_MODEL (claude-fable-5-2),
#         FASTLANE_ASTRA_MODEL (gpt-6.2-astra), FASTLANE_SOL_MODEL (gpt-6.2-sol). Effort high.
# Grok: grok-4.7, effort high, 8G; probe is bounded at 90 seconds. On probe failure,
# OUT_DIR/grok-missing records why; no grok reader starts and nothing waits on that seat.
# Neon (a default seat, like grok an extra one): agy with gemini-4-neon-high, 8G, JSON output read by
# neon.py, session settings that deny commands, file writes and MCP tools; probed and reported missing (OUT_DIR/neon-missing) like grok. Its workspace is the
# worktree and the brief's lane folder (a fastlane work dir or a cfastlane packet, found by its
# `waits` file, else the brief's folder), and it reads files anywhere else too, except the no-read
# locations its settings deny (OUT_DIR/neon/neon-settings.json, written by neon.py in the unit): every
# hidden ~/.* entry but the installed skills (~/.claude/skills and where its entries link), and where
# links in those entries lead outside home. An empty response is a failed seat; OUT_DIR/neon/denied-actions
# records refusals.
# Codex readers can run read-only commands. Put the diff in a file (make-diff.sh) for every seat.
# FASTLANE_REVIEW_MODE=external forces external review. Otherwise detect it using
# FASTLANE_REVIEW_BASE or the merge base with origin/HEAD, and record the decision in OUT_DIR.
# FASTLANE_SEATS, for quota balancing, replaces that default (e.g. "opus sol grok", or
# "opus astra sol grok neon" to add astra); off when unset.
# It must name opus and astra or sol, each seat once, from opus, astra, sol, grok, neon and fable; an
# empty or other list is refused before anything starts. Seats named on the command line win.
# `review.sh --seats` prints the default seats after those checks.
set -eu
default_seats() {
  [ "${FASTLANE_SEATS+set}" = set ] || { echo opus sol grok neon; return 0; }
  list=
  set -f
  for s in $FASTLANE_SEATS; do
    case $s in opus|astra|sol|grok|neon|fable) ;; *) echo "FASTLANE_SEATS: unknown seat $s (opus, astra, sol, grok, neon, fable)" >&2; return 2 ;; esac
    case " $list " in *" $s "*) echo "FASTLANE_SEATS: $s is named twice" >&2; return 2 ;; esac
    list=$list${list:+ }$s
  done
  set +f
  case " $list " in *' opus '*) ;; *) echo "FASTLANE_SEATS must name opus (unset it for the default seats): '$FASTLANE_SEATS'" >&2; return 2 ;; esac
  case " $list " in *' astra '*|*' sol '*) ;; *) echo "FASTLANE_SEATS must name astra or sol besides opus: '$FASTLANE_SEATS'" >&2; return 2 ;; esac
  echo "$list"
}
if [ "${1:-}" = --seats ]; then
  [ $# -eq 1 ] || { echo "usage: $0 --seats" >&2; exit 2; }
  default_seats; exit
fi
# The decision-panel entry point supplies its own brief and optional seat lenses.
DECISION=no
if [ "${1:-}" = --decision ]; then
  DECISION=yes; shift
  # The voting rule depends on the model behind each named seat.
  unset FASTLANE_OPUS_MODEL FASTLANE_FABLE_MODEL FASTLANE_ASTRA_MODEL FASTLANE_SOL_MODEL
fi
[ $# -ge 4 ] || { echo "usage: $0 WORKTREE BRIEF_FILE OUT_DIR TAG [SEAT...]" >&2; exit 2; }
WT=$1 BRIEF=$2 OUT=$3 TAG=$4; shift 4
case ${FASTLANE_REVIEW_MODE:-} in ''|auto|external) ;; *)
  echo "FASTLANE_REVIEW_MODE must be auto, external, or empty" >&2; exit 2 ;;
esac
if [ $# -eq 0 ]; then SEATS=$(default_seats) || exit 2; set -- $SEATS; fi
H=$(cd "$(dirname "$0")" && pwd)
[ -d "$WT" ] || { echo "no worktree $WT" >&2; exit 2; }
[ -s "$BRIEF" ] || { echo "no review brief $BRIEF" >&2; exit 2; }
case "$BRIEF" in /*) ;; *) BRIEF=$(pwd)/$BRIEF ;; esac
mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
MODE=$("$H/review-mode.sh" "$WT" "${FASTLANE_REVIEW_BASE:-}") || MODE='external detector-error'
[ ! -L "$OUT/review-mode" ] || { echo "review-mode output must not be a symlink" >&2; exit 2; }
printf '%s\n' "$MODE" > "$OUT/review-mode"
printf 'review mode: %s\n' "$MODE"
RULES=
CODEX_CWD=$WT
case $MODE in
  internal\ *) ;;
  *)
    RULES=$("$H/review-context.sh" "$WT" "${FASTLANE_REVIEW_BASE:-}" "$OUT/trusted-rules")
    # The document byte limit does not disable a trusted checkout's Codex config layers.
    CODEX_CWD=/ ;;
esac
CODEX=$HOME/.npm-global/bin/codex; [ -x "$CODEX" ] || CODEX=$(command -v codex)
CLAUDE=$HOME/.npm-global/bin/claude; [ -x "$CLAUDE" ] || CLAUDE=$(command -v claude)
TIMEOUT=$(command -v timeout) ENV=$(command -v env)
# extra_seat LAUNCHER UNIT DIR SECONDS PROMPT: start seat $s (grok or neon, binary $X) in an 8G unit.
extra_seat() {
  if [ "$s" = grok ]; then
    FASTLANE_MEM=8G FASTLANE_CWD=$WT "$1" "$2" "$3" --stdout "$3/answer.md" -- \
      "$TIMEOUT" "$4" "$X" --no-auto-update -p "$5" \
      --model grok-4.7 --effort high --output-format plain --always-approve --sandbox off \
      --no-subagents --no-memory --disable-web-search \
      --disallowed-tools "search_replace,write,search_tool,use_tool" --tools "read_file,grep,list_dir"
  else
    # Headless agy starts in Auto mode, which edits files and runs commands unasked. These session-only
    # settings make it a reader: Default mode, reads open outside the workspace, and deny rules for
    # commands, file writes, MCP tools and the no-read locations, which neon.py writes inside the unit
    # from the home agy runs with. Never skip its permissions.
    FASTLANE_MEM=8G FASTLANE_CWD=$WT "$1" "$2" "$3" --stdout "$3/answer.md" -- \
      "$(command -v python3)" -I "$H/neon.py" "$3" "$(cd "$WT" && pwd -P)" "$ND" -- "$TIMEOUT" "$4" "$X" -p "$5" \
      --model gemini-4-neon-high --output-format json --print-timeout "$(($4 - 10))s" \
      --add-dir "$ND" --settings "$3/neon-settings.json"
  fi
}
# neon_dir: the folder agy may read besides the worktree: the lane folder (the nearest folder at or
# above the brief's that holds a `waits` file, as launch-unit.sh finds it), else the brief's folder.
# The brief's folder is resolved physically, as the file check above resolved it, so the walk starts
# from an absolute path and ends at /.
neon_dir() {
  d=$(cd -P "$(dirname "$BRIEF")" && pwd -P) || return 1
  b=$d
  while [ ! -f "$d/waits" ]; do
    if [ "$d" = / ]; then printf '%s\n' "$b"; return 0; fi
    d=$(dirname "$d")
  done
  printf '%s\n' "$d"
}
launch_reader() {
  "$H/launch-unit.sh" "$@" || {
    rc=$?
    [ "$DECISION" = yes ] || return "$rc"
    printf 'launch failed (exit %s)\n' "$rc" > "$OUT/$s-launch-failed"
  }
}
codex_reader() {
  FASTLANE_CWD=$CODEX_CWD launch_reader "$U" "$D" -- \
    "$TIMEOUT" 5400 "$CODEX" exec --skip-git-repo-check --sandbox read-only \
    -m "$M" -c model_reasoning_effort=high "$@" -o "$D/answer.md" "$P"
}
wait_probe() {
  if [ "$DECISION" = yes ]; then set -- --exit-file-only; fi
  "$H/wait.sh" "$@" 120 "$PROBE"
}
for s in "$@"; do
  D=$OUT/$s U=fastlane-$TAG-$s
  if [ "$DECISION" = yes ]; then
    P="Read the decision brief $BRIEF in full first and answer its question in the specified format. Read project files for context. Use commands only to read files. Do not edit files, change git state, or run builds or tests. Do not read credential files or the model config folders ~/.claude (except the installed skills in ~/.claude/skills), ~/.codex, ~/.grok, ~/.gemini."
    if [ -s "$OUT/$s.lens.md" ]; then
      P="$P Also read $OUT/$s.lens.md for your lens. Keep the brief's answer format."
    fi
  else
    P="You are a code reviewer in a fast lane. Read the review brief $BRIEF in full first and follow it. You are read-only: never edit files, commit, check out, stash, reset or clean, and never run builds or tests. Do not read credential files or the model config folders ~/.claude (except the installed skills in ~/.claude/skills), ~/.codex, ~/.grok, ~/.gemini."
  fi
  if [ -n "$RULES" ]; then P="$P $RULES"; fi
  case $s in
    opus|fable)
      if [ "$s" = opus ]; then M=${FASTLANE_OPUS_MODEL:-claude-opus-5-5}; else M=${FASTLANE_FABLE_MODEL:-claude-fable-5-2}; fi
      FASTLANE_CWD=$WT launch_reader "$U" "$D" --stdout "$D/answer.md" -- \
        "$ENV" -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m \
        "$TIMEOUT" 5400 "$CLAUDE" -p "$P" --model "$M" --effort high \
        --dangerously-skip-permissions --tools Read,Grep,Glob \
        --safe-mode --strict-mcp-config --mcp-config '{"mcpServers":{}}' ;;
    astra|sol)
      if [ "$s" = astra ]; then M=${FASTLANE_ASTRA_MODEL:-gpt-6.2-astra}; else M=${FASTLANE_SOL_MODEL:-gpt-6.2-sol}; fi
      if [ -n "$RULES" ]; then codex_reader -c project_doc_max_bytes=0; else codex_reader; fi ;;
    grok|neon)
      if [ "$s" = grok ]; then X=$(command -v grok) || X=; WORD=GROK_OK
      else X=$(command -v agy) || X=; WORD=NEON_OK; fi
      if [ -z "$X" ]; then
        echo "$s missing: executable unavailable" | tee "$OUT/$s-missing"
        continue
      fi
      if [ "$s" = neon ] && ! ND=$(neon_dir); then
        echo "neon missing: cannot resolve the brief's folder" | tee "$OUT/neon-missing"
        continue
      fi
      PROBE=$OUT/$s-probe
      probe_rc=0
      extra_seat "$H/launch-unit.sh" "$U-probe" "$PROBE" 90 "Reply with exactly one word: $WORD" || probe_rc=$?
      if [ "$probe_rc" -ne 0 ] && [ "$DECISION" = no ]; then exit "$probe_rc"; fi
      # In decision mode, a failed status query can leave a probe still running.
      if { [ "$probe_rc" -eq 0 ] || [ -s "$PROBE/unit" ]; } &&
        wait_probe && grep -qx "$WORD" "$PROBE/answer.md"; then
        extra_seat launch_reader "$U" "$D" 5400 "$P"
      else
        echo "$s missing: one-word probe did not answer; see $PROBE" | tee "$OUT/$s-missing"
      fi ;;
    *) echo "unknown seat $s (opus, astra, sol, grok, neon, fable)" >&2; exit 2 ;;
  esac
done
