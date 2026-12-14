#!/bin/sh
# review.sh WORKTREE BRIEF_FILE OUT_DIR TAG [SEAT...]
#
# Launch one read-only reader per seat, each as its own capped unit named fastlane-TAG-SEAT.
# Code review defaults to opus sol grok. Decision panels default to opus sol grok neon.
# Grok and neon each start only when seated and its one-word probe answers.
# astra and fable are seated only when named, e.g. opus astra sol grok neon fable (never wait on fable).
# Each OUT_DIR/SEAT gets unit, err, exit and answer.md.
# Models: FASTLANE_OPUS_MODEL (claude-opus-5-5), FASTLANE_FABLE_MODEL (claude-fable-5-2),
#         FASTLANE_ASTRA_MODEL (gpt-6.3-astra), FASTLANE_SOL_MODEL (gpt-6.2-sol). Effort high.
# Grok: grok-4.7, effort high, 8G; probe is bounded at 90 seconds. On probe failure,
# OUT_DIR/grok-missing records why; no grok reader starts and nothing waits on that seat.
# Neon (an extra seat like grok): agy with gemini-4-neon-high, 8G, JSON output read by
# neon.py, session settings that deny commands, file writes and MCP tools; probed and reported missing (OUT_DIR/neon-missing) like grok.
# Internal mode requires agy 1.5.27 before probing. Only the internal reader uses always-proceed,
# which allows web search and agy's generic tools to run unasked. It also denies URL fetch, download,
# execution and privilege escalation. The probe and external reader use Default permissions and
# cannot search. External mode runs without a version check.
# Code review units use OUT_DIR/snapshot. See review-snapshot.py for cleanup.
# Internal reviews also use the brief's lane folder (a fastlane work dir or a cfastlane
# packet, found by its `waits` file, else the brief's folder). External reviews start in an empty
# folder under /tmp and only add a lane folder that is separate from the worktree. neon.py removes
# the temporary workspace when its seat ends. Reads by path work outside the workspace too, except
# for the no-read locations in OUT_DIR/neon/neon-settings.json (written by neon.py in the unit): every
# hidden ~/.* entry but the installed skills (~/.claude/skills and where its entries link), and where
# links in those entries lead outside home. An empty response is a failed seat; OUT_DIR/neon/denied-actions
# records refusals.
# Codex readers can run read-only commands. Put the diff in a file (make-diff.sh) for every seat.
# FASTLANE_REVIEW_MODE=external forces external review. Otherwise detect it using
# FASTLANE_REVIEW_BASE or the merge base with origin/HEAD, and record the decision in OUT_DIR.
# FASTLANE_SEATS, for quota balancing, replaces either default (e.g. "opus sol grok", or
# "opus astra sol grok neon" to add astra); off when unset.
# It must name opus and astra or sol, each seat once, from opus, astra, sol, grok, neon and fable; an
# empty or other list is refused before anything starts. Seats named on the command line win.
# `review.sh --seats` and `review.sh --panel-seats` print the respective lists after those checks.
set -eu
default_seats() {
  if [ "${FASTLANE_SEATS+set}" != set ]; then
    case $1 in
      --seats) echo opus sol grok ;;
      --panel-seats) echo opus sol grok neon ;;
    esac
    return 0
  fi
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
case ${1:-} in
  --seats|--panel-seats)
    [ $# -eq 1 ] || { echo "usage: $0 $1" >&2; exit 2; }
    default_seats "$1"; exit ;;
esac
# The decision-panel entry point supplies its own brief and optional seat lenses.
DECISION=no
SEAT_QUERY=--seats
if [ "${1:-}" = --decision ]; then
  DECISION=yes; shift
  SEAT_QUERY=--panel-seats
  # The voting rule depends on the model behind each named seat.
  unset FASTLANE_OPUS_MODEL FASTLANE_FABLE_MODEL FASTLANE_ASTRA_MODEL FASTLANE_SOL_MODEL
fi
[ $# -ge 4 ] || { echo "usage: $0 WORKTREE BRIEF_FILE OUT_DIR TAG [SEAT...]" >&2; exit 2; }
WT=$1 BRIEF=$2 OUT=$3 TAG=$4; shift 4
case ${FASTLANE_REVIEW_MODE:-} in ''|auto|external) ;; *)
  echo "FASTLANE_REVIEW_MODE must be auto, external, or empty" >&2; exit 2 ;;
esac
if [ $# -eq 0 ]; then SEATS=$(default_seats "$SEAT_QUERY") || exit 2; set -- $SEATS; fi
H=$(CDPATH= cd "$(dirname "$0")" && pwd)
[ -d "$WT" ] || { echo "no worktree $WT" >&2; exit 2; }
[ -s "$BRIEF" ] || { echo "no review brief $BRIEF" >&2; exit 2; }
case "$BRIEF" in /*) ;; *) BRIEF=$(pwd)/$BRIEF ;; esac
BRIEF_DIR=$(CDPATH= cd -P "$(dirname "$BRIEF")" && pwd -P)
LIVE_WT=$(CDPATH= cd -P "$WT" && pwd -P)
mkdir -p "$OUT"; OUT=$(CDPATH= cd -P "$OUT" && pwd -P)
MODE=$("$H/review-mode.sh" "$WT" "${FASTLANE_REVIEW_BASE:-}") || MODE='external detector-error'
BASE=${FASTLANE_REVIEW_BASE:-}
if [ "$DECISION" = no ]; then
  # Lock the directory itself so a review output below the worktree adds no lock file to the tree.
  exec 8<"$OUT"
  flock -n 8 || { echo "review launch already in progress: $OUT" >&2; exit 3; }
  if [ -n "$BASE" ]; then
    BASE=$(git -C "$LIVE_WT" rev-parse --verify --end-of-options "$BASE^{commit}")
  fi
  QUOTA=$(python3 -I "$H/codex-quota.py")
  printf 'Codex weekly quota: %s\n' "$QUOTA"
  LAUNCH=$(python3 -I "$H/review-snapshot.py" create "$LIVE_WT" "$BASE" "$BRIEF" "$OUT" "$QUOTA" "$@")
  # The snapshot helper prints the commit followed by validated seat names.
  set -- $LAUNCH
  COMMIT=$1; shift
  WT=$OUT/snapshot BRIEF=$OUT/review-brief.md
  export FASTLANE_REVIEW_SUBMISSION=1
  printf 'review snapshot: %s -> %s\n' "$COMMIT" "$WT"
fi
[ ! -L "$OUT/review-mode" ] || { echo "review-mode output must not be a symlink" >&2; exit 2; }
printf '%s\n' "$MODE" > "$OUT/review-mode"
printf 'review mode: %s\n' "$MODE"
RULES=
CODEX_CWD=$WT
case $MODE in
  internal\ *) ;;
  *)
    RULES=$("$H/review-context.sh" "$WT" "$BASE" "$OUT/trusted-rules")
    # The document byte limit does not disable a trusted checkout's Codex config layers.
    if [ "$DECISION" = yes ]; then CODEX_CWD=/; fi ;;
esac
CODEX=$HOME/.npm-global/bin/codex; [ -x "$CODEX" ] || CODEX=$(command -v codex)
CLAUDE=$HOME/.npm-global/bin/claude; [ -x "$CLAUDE" ] || CLAUDE=$(command -v claude)
TIMEOUT=$(command -v timeout) ENV=$(command -v env)
READER_SECONDS=5400
# extra_seat LAUNCHER UNIT DIR SECONDS PROMPT [OPTION]: start seat $s (binary $X) in an 8G unit.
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
    neon_unit_cwd=$WT neon_add_dir=$ND
    neon_python=$(command -v python3) || return
    if [ -n "$RULES" ]; then
      neon_worktree=$(CDPATH= cd -P "$WT" && pwd -P) || return
      mkdir -p "$3" || return
      neon_workspace=$(mktemp -d /tmp/fastlane-neon-ws.XXXXXX) || return
      (set -C; printf '%s\n' "$neon_workspace" > "$3/workspace") || return
      if git -C "$neon_workspace" rev-parse --show-toplevel >/dev/null 2>&1; then
        "$neon_python" -I "$H/neon.py" --remove-workspace "$3" "$neon_workspace" ||
          echo "neon: could not run workspace removal" >&2
        echo "neon missing: workspace is inside a Git repository: $neon_workspace" | tee "$OUT/neon-missing" || return
        neon_workspace_refused=yes
        return 0
      fi
      # agy also loads project rules from added folders. Compare physical paths by component.
      case "$neon_worktree/" in "${ND%/}/"*) neon_add_dir= ;; esac
      case "$ND/" in "${neon_worktree%/}/"*) neon_add_dir= ;; esac
      case "$LIVE_WT/" in "${ND%/}/"*) neon_add_dir= ;; esac
      case "$ND/" in "${LIVE_WT%/}/"*) neon_add_dir= ;; esac
      # Keep the worktree disk floor and leave the unit directory in place for ExecStopPost.
      neon_unit_cwd=$neon_worktree
    else
      neon_worktree=$(cd "$WT" && pwd -P) || return
    fi
    neon_seconds=$4 neon_prompt=$5 neon_option=${6:-}
    set -- "$1" "$2" "$3" --stdout "$3/answer.md" -- "$neon_python" -I "$H/neon.py" "$3"
    if [ -n "$RULES" ]; then set -- "$@" --workspace "$neon_workspace"
    elif [ "$neon_option" = --web-search ]; then set -- "$@" "$neon_option"; fi
    set -- "$@" "$neon_worktree" "$ND" -- "$TIMEOUT" "$neon_seconds" "$X" -p "$neon_prompt" \
      --model gemini-4-neon-high --output-format json --print-timeout "$((neon_seconds - 10))s"
    if [ -n "$neon_add_dir" ]; then set -- "$@" --add-dir "$neon_add_dir"; fi
    FASTLANE_MEM=8G FASTLANE_CWD=$neon_unit_cwd "$@" --settings "$3/neon-settings.json"
  fi
}
# neon_dir: the folder agy may read besides the worktree: the lane folder (the nearest folder at or
# above the brief's that holds a `waits` file, as launch-unit.sh finds it), else the brief's folder.
# The brief's folder is resolved physically, as the file check above resolved it, so the walk starts
# from an absolute path and ends at /.
neon_dir() {
  d=$BRIEF_DIR
  b=$d
  while [ ! -f "$d/waits" ]; do
    if [ "$d" = / ]; then d=$b; break; fi
    d=$(dirname "$d")
  done
  if [ "$DECISION" = no ]; then
    # Keep the frozen brief available without opening any folder that exposes the live checkout.
    case "$LIVE_WT/" in "${d%/}/"*) d=$OUT ;; esac
    case "$d/" in "${LIVE_WT%/}/"*) d=$OUT ;; esac
  fi
  printf '%s\n' "$d"
}
reader_launch_failed() {
  [ "$DECISION" = yes ] || return "$1"
  printf 'launch failed (exit %s)\n' "$1" > "$OUT/$s-launch-failed"
}
launch_reader() {
  FASTLANE_PROMPT_DEADLINE=reader:$READER_SECONDS FASTLANE_TIMED_PROMPT=$P \
    "$H/launch-unit.sh" "$@" || reader_launch_failed "$?"
}
codex_reader() {
  set -- "$CODEX" exec --skip-git-repo-check --sandbox read-only \
    -m "$M" -c model_reasoning_effort=high "$@" -o "$D/answer.md" "$P"
  if [ "$DECISION" = no ] && [ -n "$RULES" ]; then
    set -- "$ENV" --chdir=/ "$@"
  fi
  FASTLANE_CWD=$CODEX_CWD launch_reader "$U" "$D" -- "$TIMEOUT" "$READER_SECONDS" "$@"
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
    P="$P Read project files only in the frozen checkout at $WT. Do not follow references or symlinks back to the live checkout."
  fi
  if [ -n "$RULES" ]; then P="$P $RULES"; fi
  P="$P As the only exception to the answer format, append one PROBLEM: line per problem at the end of your answer if the environment breaks (a missing file or tool, a command failure outside the task, or a rule you cannot follow), naming only the failure and omitting raw commands, output, credential contents, tokens, and other secrets."
  case $s in
    opus|fable)
      if [ "$s" = opus ]; then M=${FASTLANE_OPUS_MODEL:-claude-opus-5-5}; else M=${FASTLANE_FABLE_MODEL:-claude-fable-5-2}; fi
      FASTLANE_CWD=$WT launch_reader "$U" "$D" --stdout "$D/answer.md" -- \
        "$ENV" -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m \
        "$TIMEOUT" "$READER_SECONDS" "$CLAUDE" -p "$P" --model "$M" --effort high \
        --dangerously-skip-permissions --tools Read,Grep,Glob \
        --safe-mode --strict-mcp-config --mcp-config '{"mcpServers":{}}' ;;
    astra|sol)
      if [ "$s" = astra ]; then M=${FASTLANE_ASTRA_MODEL:-gpt-6.3-astra}; else M=${FASTLANE_SOL_MODEL:-gpt-6.2-sol}; fi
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
      neon_reader_option=
      case "$s:$MODE" in
        neon:internal\ *[![:space:]]*)
          neon_web_search_version=1.5.27
          # Keep the checked executable if a profile symlink changes while the probe runs.
          neon_version=
          if ! X=$(readlink -f -- "$X") ||
             ! neon_version=$("$TIMEOUT" 10 "$X" --version 2>/dev/null) ||
             [ "$neon_version" != "$neon_web_search_version" ]; then
            printf 'neon missing: internal mode found agy %s, requires agy %s\n' \
              "${neon_version:-version unavailable}" "$neon_web_search_version" | tee "$OUT/neon-missing"
            continue
          fi
          neon_reader_option=--web-search ;;
      esac
      PROBE=$OUT/$s-probe
      probe_rc=0
      neon_workspace_refused=no
      extra_seat "$H/launch-unit.sh" "$U-probe" "$PROBE" 90 "Reply with exactly one word: $WORD" || probe_rc=$?
      if [ "$neon_workspace_refused" = yes ]; then continue; fi
      if [ "$probe_rc" -ne 0 ] && [ "$DECISION" = no ]; then exit "$probe_rc"; fi
      # In decision mode, a failed status query can leave a probe still running.
      if { [ "$probe_rc" -eq 0 ] || [ -s "$PROBE/unit" ]; } &&
        wait_probe && grep -qx "$WORD" "$PROBE/answer.md"; then
        FASTLANE_PROMPT_DEADLINE=reader:$READER_SECONDS FASTLANE_TIMED_PROMPT=$P \
          extra_seat "$H/launch-unit.sh" "$U" "$D" "$READER_SECONDS" "$P" "$neon_reader_option" || reader_launch_failed "$?"
      else
        echo "$s missing: one-word probe did not answer; see $PROBE" | tee "$OUT/$s-missing"
      fi ;;
    *) echo "unknown seat $s (opus, astra, sol, grok, neon, fable)" >&2; exit 2 ;;
  esac
done
