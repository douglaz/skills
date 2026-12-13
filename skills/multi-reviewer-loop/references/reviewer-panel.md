# Reviewer Panel

The loop launches every pass through fastlane's `review.sh`. Use this reference
for the commands, briefs, finding counts, merge and failure handling. The first
two sections serve the local pre-review in `pr-with-codex-bot-review`.

## Resolving the Claude reviewer's model

This section serves the PR skill's local pre-review. The loop leaves model
selection to `review.sh`.

The default ladder is `opus` alone. Fable runs only when a caller names it.
A pin replaces the ladder. If no rung answers, the reviewer is unavailable.
Remove `CLAUDE_CODE_AUTO_COMPACT_WINDOW` so each model uses its own window, and
set `CLAUDE_CODE_PROMPT_CACHE_TTL=5m` on probes and reviews. The PR pre-review
runs this probe standalone and lets it resolve `TO` itself.

```bash
# Pick a timeout that is actually GNU's. `command -v timeout || command -v gtimeout`
# takes `timeout` whenever it merely EXISTS, so on a host with busybox `timeout` ahead
# of GNU `gtimeout` every rung fails on `--kill-after` and the ladder reports "no model
# answered" — a dependency problem diagnosed as an exhausted account. Validate each
# candidate and keep the first that passes.
#
# Resolve it only if the caller has not already. This step is OPTIONAL (skipped on a
# codex-only panel) while § 2's launches are not, so `$TO` must not originate here —
# do it in preflight and let this block reuse it. Written to work either way so the
# block still runs standalone.
if [ -z "${TO:-}" ]; then
  TO=""
  for _c in timeout gtimeout; do
    if command -v "$_c" >/dev/null 2>&1 && "$_c" --kill-after=1s 1s true >/dev/null 2>&1; then
      TO=$(command -v "$_c"); break
    fi
  done
fi
[ -n "$TO" ] || { echo "no GNU timeout (nor gtimeout) — cannot bound the probe"; exit 1; }
# Unquoted on purpose: this is a space-separated ladder and the split IS the loop.
CLAUDE_MODEL_LADDER="${CLAUDE_REVIEWER_MODELS:-opus}"
CLAUDE_MODEL=""
PROBE_REVIEW_FLAGS=()
if [[ ${REVIEW_MODE:-} == external\ * ]]; then
  PROBE_REVIEW_FLAGS=(--safe-mode --strict-mcp-config --mcp-config '{"mcpServers":{}}')
fi
_pj=$(mktemp) || { echo "cannot create the probe scratch file"; exit 1; }
# Deleted inline at the end of this block, NOT via `trap ... EXIT`. Bash keeps one EXIT
# trap per shell, and § 1's preflight already installed one for its own scratch file —
# an unconditional trap here would silently replace it and leak that file instead.
for _m in $CLAUDE_MODEL_LADDER; do
  _rc=0
  "$TO" --kill-after=15 90 env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m claude -p 'Reply with exactly: PANEL_OK' \
    --model "$_m" --output-format json \
    --tools "Read" --allowedTools "Read" --disallowedTools "Edit,Write,NotebookEdit" \
    "${PROBE_REVIEW_FLAGS[@]+"${PROBE_REVIEW_FLAGS[@]}"}" \
    </dev/null >"$_pj" 2>/dev/null || _rc=$?
  # All three conjuncts, because each catches what the others miss: the exit code
  # catches the hang (124, or 137 via --kill-after), `.is_error` catches a fast
  # refusal that still exits 0, and a non-empty `.result` catches a "success" that
  # came back with nothing in it.
  if [ "$_rc" -eq 0 ] \
     && jq -e '(.is_error | not) and ((.result // "") != "")' <"$_pj" >/dev/null 2>&1; then
    CLAUDE_MODEL="$_m"; break
  fi
  echo "claude reviewer: '$_m' did not answer (exit $_rc)"
done
# The loop exits 0 whether or not anything answered, so CHECK: an empty $CLAUDE_MODEL
# would reach the CLI below as `--model ""`.
rm -f "$_pj"
if [ -n "$CLAUDE_MODEL" ]; then
  echo "claude reviewer: using $CLAUDE_MODEL"
else
  echo "no ladder candidate answered — the Claude reviewer is UNAVAILABLE for this run"
fi
```

## Preparing review mode

For the PR skill's local pre-review, run this from the worktree root after
resolving its base as `DIFF_BASE` and its output directory as `REVIEW_DIR`.
Set `FASTLANE_SCRIPTS` to the absolute path of `../fastlane/scripts` relative to
the installed multi-reviewer-loop skill.

```bash
case ${FASTLANE_REVIEW_MODE:-} in
  ''|auto|external) ;;
  *) echo "FASTLANE_REVIEW_MODE must be auto, external, or empty" >&2; exit 2 ;;
esac
REVIEW_MODE='external detector-missing'
if [ -x "$FASTLANE_SCRIPTS/review-mode.sh" ]; then
  REVIEW_MODE=$(env "FASTLANE_REVIEW_MODE=${FASTLANE_REVIEW_MODE:-}" "$FASTLANE_SCRIPTS/review-mode.sh" "$PWD" "$DIFF_BASE") \
    || REVIEW_MODE='external detector-error'
fi
printf 'review mode: %s\n' "$REVIEW_MODE"
REVIEW_CONTEXT=
CODEX_CONTEXT_FLAGS=()
CLAUDE_REVIEW_FLAGS=()
if [[ $REVIEW_MODE != internal\ * ]]; then
  REVIEW_CONTEXT=$("$FASTLANE_SCRIPTS/review-context.sh" "$PWD" "$DIFF_BASE" "$REVIEW_DIR/trusted-rules") \
    || exit 1
  CODEX_CONTEXT_FLAGS=(-C / --skip-git-repo-check -c project_doc_max_bytes=0)
  CLAUDE_REVIEW_FLAGS=(--safe-mode --strict-mcp-config --mcp-config '{"mcpServers":{}}')
fi
```

Use external mode and the base copies if the detector is missing. If trusted
rules preparation fails, report the pre-review unrun. The PR skill applies the
mode flags to every attempt. If a reviewer rejects one, it is unavailable.
The neutral Codex working directory keeps checkout configuration, hooks and MCP
out of startup. The prompt gives readers the worktree path.

## Running a pass

Use Bash from the repository's top level with `FASTLANE_SCRIPTS`, `REVIEW_DIR`,
`REVIEW_BASE` and the pass number `N` set. Set `SEATS` to the validated seat names
separated by spaces, or leave it empty for the default panel. Unquoted `$SEATS`
gives the launcher one argument per seat. The loop uses the launcher's built-in
defaults unless the user pins seats.

Keep `REVIEW_DIR` under `/tmp` (§ 1.3 of [the skill](../SKILL.md#1-preflight)).
The launcher refuses output paths with spaces. It also refuses to start if the
worktree's filesystem or `/nix/store` has less than 45 GiB free.
`FASTLANE_MIN_FREE_GB` overrides the floor.

To start a pass, make the diff, write the brief, and launch the panel. First set
the pass folder and make the diff:

```bash
PASS_ID=$(printf '%02d' "$N")
P="$REVIEW_DIR/pass-$PASS_ID"
mkdir -p "$P" || exit 1
"$FASTLANE_SCRIPTS/make-diff.sh" "$PWD" "$REVIEW_BASE" "$P/diff.patch" || exit 1
```

Then write `$P/review-brief.md` from [the review brief](#the-review-brief), using the
SHA-256 that `make-diff.sh` printed. Set `BRIEF` to that file and `TAG` to a tag no
earlier launch used, then launch:

```bash
BRIEF="$P/review-brief.md"
TAG="mrl-${REVIEW_DIR##*.}-p$PASS_ID"
```

The launch block reads only `P`, `BRIEF` and `TAG` (plus the variables
set above), so the audit, the consistency pass and a relaunch reuse it by setting
those three first:

```bash
LAUNCH_RC=0
(
  unset FASTLANE_SEATS
  # For someone else's change, add FASTLANE_REVIEW_MODE=external after env.
  env FASTLANE_REVIEW_BASE="$REVIEW_BASE" "$FASTLANE_SCRIPTS/review.sh" \
    "$PWD" "$BRIEF" "$P/review" "$TAG" ${SEATS:-}
) || LAUNCH_RC=$?
```

Units are named `fastlane-<tag>-<seat>`. Use a fresh output folder and tag on
every launch. The launcher refuses active names and completed seat directories.
The launcher saves the snapshot commit in `review/snapshot.json`. The seats
read `review/snapshot` and the frozen inputs, so worktree edits can continue.
A nonzero launch exit can leave earlier seats running. Record the error and all
units that did start. Apply [the failure rules](#when-a-seat-fails) to required
seats that failed to start. If no seat launched, report `BLOCKED`.

Continue authorized independent work. When it runs out, return control with
the pass pending. Record the pass folder and kind, pinned base and review mode,
review output folder, required seats, launched units with their exit paths,
and snapshot commit in the pass notes. Give the caller the pending paths, units,
and snapshot commit in the reply. Use this procedure for normal passes, audits,
consistency passes and retries.

## Collecting a pass

On the next invocation or resume, use the saved pass notes and output folders
to collect the existing units. Use `"$FASTLANE_SCRIPTS/wait.sh" 0 <seat-dir>`
only on a seat already finished or reported to be ending. Exit 0 means success,
1 means a failed exit, and 2 means the unit is gone without an exit file. Exit
124 leaves the seat pending. Return with the pending record if a required seat
is still running and independent work is exhausted. Never re-arm a wait in the
development turn.

Read `review/review-mode` and the seat's `unit`, `answer.md`, `exit` and `err`.
A healthy exit file reads `success exited 0`. A missing extra is recorded in
`review/grok-missing` or `review/neon-missing`. For the pass summary, record the
models selected by the launch settings. See [fastlane's seat table](../../fastlane/SKILL.md#seats-and-commands)
for defaults and overrides.

Judge when the required answers are in or the failure rules below have run. If
no required seat gave a usable answer after a relaunch, report `BLOCKED`.
Read extras as they arrive and collect any available answers before launching
the next pass or reporting the final result. Record still-running extras with
their pass details and continue. If a late extra reports a P0/P1, reopen its
pass judgement and check the finding against the current worktree.

After every unit in a review output folder has ended, run
`python3 -I "$FASTLANE_SCRIPTS/review-snapshot.py" cleanup <review-output>`.
Do this for the original output and for each retry output. If extras are still
running, keep that snapshot and do its cleanup when collecting the remaining
units on resume. Record any cleanup error in the pass notes.

## The review brief

Adapt [fastlane's fixed review brief](../../fastlane/references/prompts.md#review-brief-inreview-briefmd)
as shown. Fill in the goal from the branch, PR, or user in one or two sentences.
Include the focus line only when given and the prior pass files only on a
re-review.

```markdown
# Review pass NN: <branch> against <REVIEW_BASE>

Read-only review. Don't edit files, commit, or run builds or tests.
Do not read credential files or model config folders
`~/.claude` (except the installed skills in `~/.claude/skills`), `~/.codex`, `~/.grok`, `~/.gemini`.

## What the change is for
<One or two sentences describing the goal.>
Focus: <focus text>

## Read
- The diff: `<absolute pass-NN path>/diff.patch` (sha256 <sha>). It holds tracked changes plus new files.
- The repository at `<worktree>` for context. Read the callers and siblings of changed code.
- Follow-ups already listed: `<REVIEW_DIR>/follow-ups.md`. Don't report one again unless
  you rate it P0 or P1 and name the clause it meets.
- (Re-review) The previous pass's `merged.md` and `notes.md`: `<absolute paths>`.
  Check the dispositioned findings against the changes since that pass.

## Report
One finding per line, most severe first:
`[P0|P1|P2|P3] [PRODUCT|TEST] file:line: claim`, then indented detail and evidence.
- P0: money or data loss, a secret, security, core function broken, or the brief fundamentally failed.
- P1: blocks acceptance: wrong behaviour in a supported case, a brief requirement unmet, a check that cannot
  fail, or a requirement made false. Any money, secret or data-loss defect on a reachable path is at least P1.
- P2: a real defect that does not block.
- P3: changes no behaviour, requirement or check.
- TEST marks a finding only about suspended tests (unrun, broken fixture, missing coverage).
  Defer those findings. Use PRODUCT for anything a real user could hit, live-test driver
  findings and acceptance findings about checks the task requires.
- Before claiming behaviour in code the diff doesn't show, read that code and cite it. If you
  can't verify a claim, write it as a QUESTION.
- Write exactly "No findings." if there are none.
```

The loop suspends no tests, so the judge rates a `TEST`-tagged finding like any other.

## Parsing findings

Parse each successful seat's `answer.md` with this pattern. Set `ANSWER` to its
path. A count of zero makes `grep -c` exit 1.

```bash
FINDING_RE='^[[:space:]]*([-*+][[:space:]]+|[0-9]+[.)][[:space:]]+|#{1,6}[[:space:]]+)?([`*_]{0,2})(\[P[0-3]\]|P[0-3]:)'
grep -cE "$FINDING_RE" "$ANSWER"
# per-severity: swap [0-3] for the digit you want
```

The pattern accepts bullets, numbered items, headings and bold or backtick
wrappers. It requires an unambiguous tag such as `[P1]` or `P1:` and skips prose
such as `P10 items remain` or `P1 findings are listed below`. Do not narrow it.

A seat is clean if it exits successfully and answers exactly `No findings.`
with optional surrounding whitespace. Zero findings without that signal is
ambiguous. Record `PROBLEM:` lines in the pass notes as environment reports.
Check the clean signal on the answer body after removing those reports.

## Merging into merged.md

Dedupe on the claim. Two findings about the same defect on the same code path
get one row even if they use different line numbers or name different remedies.

```markdown
| # | Sev | Source | File:line | Claim | Disposition |
|---|-----|--------|-----------|-------|-------------|
| 1 | P1 | opus+sol | src/pay.rs:88 | Retry path double-charges on 409 | FIX |
| 2 | P2 | neon | src/db.rs:12 | Migration lacks rollback | FILE |
```

Keep differing remedies below the table. When seats explicitly contradict each
other about the same code, add a `CONFLICT` row and resolve it with file:line
evidence.

## When a seat fails

A required seat is opus or sol on the default panel, or any seat the user pinned
other than grok or neon. Grok and neon are always extras, pinned or not.

| Symptom | Action |
|---|---|
| `grok-missing` or `neon-missing` | Name the missing extra. The pass keeps its health status. |
| A required seat has a non-success exit, an empty answer, an ambiguous answer, or `wait.sh` exit 2 for its directory | Read its `err` and `answer.md`. Relaunch the seat once. If the relaunch also fails or is ambiguous, drop the seat from the pass, mark the pass `DEGRADED`, disposition the healthy seats' findings, and stop under § 4 of the skill. |
| Every required seat fails or is ambiguous after its relaunch | Stop and report `BLOCKED` with each reason. |
| An extra (grok or neon) launched and then failed or answered ambiguously | Name it and what happened. Do not relaunch it. The pass keeps its health status and the loop goes on. |
| `wait.sh` exits 124 | Keep the seat pending and collect it on resume. |
| Neon writes `denied-actions` | Read the refusals as context. A refusal alone is no failure. |

Use the same brief, pinned base and mode for a relaunch. The launcher checks
the original diff against the candidate it freezes. If independent edits have
changed the candidate, record the old pass as superseded and start a fresh
pass on the current diff. Keep collecting the superseded pass's launched
units. Each seat gets at most one relaunch per pass. Set `BRIEF` to the original
brief, `seat` to the failed seat, `P` to a fresh folder and `TAG` to a fresh tag.
Pin the launch to that seat and run the launch block from
[Running a pass](#running-a-pass):

```bash
seat=opus   # replace with the seat that failed or answered ambiguously
SAVED_P=$P SAVED_TAG=$TAG SAVED_SEATS=${SEATS:-}
P="$SAVED_P/retry-$seat" TAG="$SAVED_TAG-$seat-retry" SEATS=$seat
# ...run the launch block here and record this retry under the original pass...
P=$SAVED_P TAG=$SAVED_TAG SEATS=$SAVED_SEATS
```

Add `FASTLANE_REVIEW_MODE=external` after `env` when required. If the launcher
did not start the seat, record that failure. If a previously launched required
seat returns a missing marker on relaunch, record the original failure and the
retry outcome. Keep both attempts' logs and use only a completed, successful
answer in the merge.

## The inverted (skeptical) audit brief

For § 4a of [the skill](../SKILL.md#4a-skeptical-audit-the-inverted-pass), set the
audit's folder and make its diff of the current tree:

```bash
PASS_ID=$(printf '%02d' "$N")
P="$REVIEW_DIR/pass-$PASS_ID-audit"
mkdir -p "$P" || exit 1
"$FASTLANE_SCRIPTS/make-diff.sh" "$PWD" "$REVIEW_BASE" "$P/diff.patch" || exit 1
BRIEF="$P/audit-brief.md"
TAG="mrl-${REVIEW_DIR##*.}-p$PASS_ID-audit"
```

Write this brief to `$BRIEF` with the printed SHA-256, then run the launch block
from [Running a pass](#running-a-pass) with the same seats, base and mode.
Record pending units and collect their answers as for a normal pass.

```markdown
# Skeptical audit

Read the diff at `<absolute path>/diff.patch` (sha256 <sha>) and the repository at
`<worktree>` for context. Audit the change for over-specification.

The load-bearing core of this change is <name it in one or two sentences>.
Leave that alone.

Flag mechanisms, error paths, configuration, abstractions or hardening that
could be cut, simplified or deferred without weakening correctness, security
or data safety. For each item give:
1. Its file:line.
2. What already covers the case (an existing path, a simpler choice or the
   threat model), or why the case falls outside the change's needs.
3. A recommendation tagged [SUGGESTION] CUT / SIMPLIFY / MARK-OPTIONAL.

Keep the review read-only. Leave bug and missing-test reports to the normal
pass. If the change is already minimal for its goal, write exactly "No findings."
```

In a successful audit answer, read `[SUGGESTION]` items before deciding whether
the output is ambiguous. List accepted suggestions once. Rate and disposition
any actual defects under [the disposition rules](disposition-rules.md).

## The consistency pass brief

For § 4b of [the skill](../SKILL.md#4b-the-consistency-pass-the-artifact-level-pass),
first verify the current diff matches the healthy normal pass. Point the brief
at that pass's diff and SHA-256, and set the consistency folder, brief and tag:

```bash
PASS_DIFF="$REVIEW_DIR/pass-$PASS_ID/diff.patch"
P="$REVIEW_DIR/consistency-$PASS_ID"
mkdir -p "$P" || exit 1
BRIEF="$P/consistency-brief.md"
TAG="mrl-${REVIEW_DIR##*.}-c$PASS_ID"
```

Build the file lists from the repository's top level:

```bash
# -z everywhere: NUL-delimited output is the only form that survives a path
# containing a newline or tab, which core.quotePath=false alone does not fix.
# cd to the repo root first: git prints root-relative paths, so `[ -e "$f" ]` run
# from a subdirectory would call every changed file "deleted" and tell the reviewer
# not to open it — a clean verdict over an artifact nobody read.
cd "$(git rev-parse --show-toplevel)" || exit 1
# --no-renames so a rename appears as delete+add: the OLD path then reaches DELETED,
# which is what lets the reviewer hunt untouched docs for stale references to it.
changed_z() {
  { git diff -z --no-renames --name-only "$REVIEW_BASE...HEAD"
    git diff -z --no-renames --name-only                     # unstaged
    git diff -z --no-renames --name-only --cached            # staged
    git ls-files -z --others --exclude-standard              # untracked
  }
}
# No `sort -zu` here: -z is a GNU extension and BSD/macOS sort rejects it, which
# would empty EXISTING and DELETED and let the reviewer return clean having been
# handed no files at all. Read NUL-delimited (the part that must be exact), then
# ESCAPE each path onto one line with `printf '%q'` before the newline-delimited
# tools touch it. A bare `printf '%s\n'` here re-splits a path containing a newline
# into fragments — `sort -u`, the DELETED filter, and the prompt then all carry
# nonexistent names, and the reviewer skips the real file and reports it clean.
# `%q` leaves an ordinary path byte-identical and renders the pathological ones as
# shell quoting ($'a\nb'), which stays one line per path end to end.
_q() { while IFS= read -r -d "" f; do printf '%q\n' "$f"; done; true; }

# Split into files that still exist and files this change deleted.
# Ask GIT which paths were deleted, not the filesystem. `[ -e "$f" ]` is false for a path
# missing from a sparse checkout and for a present-but-dangling symlink — neither of which
# was deleted — and the prompt below tells the reviewer not to open anything in DELETED.
# That is a clean verdict over part of the artifact nobody read.
# Deletion is a property of the FINAL state, not of any one view. A path deleted in a
# committed commit and RECREATED in the index or worktree appears in the committed diff's
# D-list while its replacement is live — and since EXISTING subtracts DELETED, the live
# file was dropped from the review list and the prompt below told the reviewer not to open
# it. That is the same clean-verdict-over-unread-content this block exists to prevent, one
# level in. So subtract what git says is live NOW: index entries plus untracked files,
# minus any whose worktree copy is gone (an unstaged `rm` leaves the entry in the index).
_LIVE=$( { git ls-files -z --cached
           git ls-files -z --others --exclude-standard
         } | _q | sort -u)
_GONE=$(git ls-files -z --deleted | _q | sort -u)
[ -n "$_GONE" ] && _LIVE=$(printf '%s\n' "$_LIVE" \
                           | { grep -vxF -f <(printf '%s\n' "$_GONE") || true; })
DELETED=$( { git diff -z --no-renames --diff-filter=D --name-only "$REVIEW_BASE...HEAD"
             git diff -z --no-renames --diff-filter=D --name-only
             git diff -z --no-renames --diff-filter=D --name-only --cached
           } | _q | sort -u \
           | { [ -n "$_LIVE" ] && { grep -vxF -f <(printf '%s\n' "$_LIVE") || true; } || cat; })
EXISTING=$(changed_z | _q | sort -u \
           | { [ -n "$DELETED" ] && grep -vxF -f <(printf '%s\n' "$DELETED") || cat; })
printf 'EXISTING:\n%s\nDELETED:\n%s\n' "${EXISTING:-(none)}" "${DELETED:-(none)}"
```

The committed range uses three dots, `$REVIEW_BASE...HEAD`, so it lists changes
since the merge base. The other lists account for current worktree and index
changes. Use the Git path lists to preserve names with unusual characters.

Write the following to `$BRIEF`. Fill in `EXISTING` and `DELETED` from the
printed lists, the diff path from `$PASS_DIFF` with that pass's SHA-256, and
the current follow-ups.

```markdown
# Consistency pass

Read `<absolute path>/diff.patch` (sha256 <sha>) and check agreement in the
repository at `<worktree>`. Keep the review read-only.

Read these changed files as one artifact. The list has one path per line,
shell-quoted where a name contains unusual characters:
<EXISTING>

These paths were deleted. Check for references to them:
<DELETED>

Find the files that document the ones above, including unchanged READMEs,
overviews, and summary tables. Search the repository for the paths and names.
Check documents that describe the changed files or their behaviour.

Report only contradictions:

1. A summary, table, README, or frontmatter misstates the behaviour it describes.
2. Two places state different versions of the same rule.
3. One file forbids what another requires.
4. An example, template, or schema disagrees with what it documents.
5. A documented flag, path, command, section number, or field does not exist.

Give one finding per line. Start with [P0], [P1], [P2] or [P3], then cite both
locations, give the exact contradiction and what you verified, and say which
side is correct and why.

- P0: money or data loss, a secret, security, core function broken, or the brief fundamentally failed.
- P1: blocks acceptance: wrong behaviour in a supported case, a brief requirement unmet, a check that cannot
  fail, or a requirement made false. Any money, secret or data-loss defect on a reachable path is at least P1.
- P2: a real defect that does not block.
- P3: changes no behaviour, requirement or check.

Verify claims before reporting them. Write unverified claims as questions.
Already filed follow-ups from `<REVIEW_DIR>/follow-ups.md`:
<follow-ups list>
Don't report one again unless you rate it P0 or P1 and name the clause it meets.

If the files agree, write exactly "No findings."
```

Then run the launch block from [Running a pass](#running-a-pass) with the same
seats, base and mode. Record pending units, collect their answers, and parse,
merge and judge the results as for a normal pass.
If the launcher detects that the candidate changed after the hash comparison,
return to § 4b's normal-pass step for the current diff.
