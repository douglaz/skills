---
name: pr-with-codex-bot-review-merge
description: >-
  Internal companion procedure for the final squash-merge and safe cleanup phase
  of pr-with-codex-bot-review. Load this exact skill only when the owning skill
  directs you here; it is not a standalone PR workflow.
user-invocable: false
allowed-tools:
  - Bash
  - Read
  - Write
  - Edit
  - Glob
  - Grep
  - Skill
---

# Squash-merge and clean up

The required merge and local-reset sequence after § 7 has admitted a PR.
Run it as written; it deliberately re-checks mutable forge and worktree state.

## Normal merge

From the clean PR checkout, after § 7 and green CI, the merge lane runs the owning skill's
script with the canonical repository, PR number and full reviewed tip as literal arguments.
Save stdout outside the worktree and retain the command's exit status.

```bash
/path/to/pr-with-codex-bot-review/scripts/gate-and-merge owner/repo 42 0123456789abcdef0123456789abcdef01234567 > /path/outside/checkout/gate.json
```

The script checks the checkout, runs `bot-gate`, checks the admitted repository and tip,
then verifies base ancestry and checks for retargeting before requesting the pinned squash.
Exit 0 means GitHub accepted the request. Continue at [Confirm landing and reset](#confirm-landing-and-reset)
with `R` and `REVIEWED_TIP` from the literal arguments and `GATE_JSON` from the saved stdout.
Exit 4 with a saved `BLOCKED_UNATTRIBUTED` verdict leads to the degraded procedure below.
Carry the same repository, PR number and tip into that procedure.
Any other nonzero exit stops the merge.

## Degraded merge

Follow the owning skill's § 8b for a forge incident. Start here to resolve the repository and
preserve exit-4 evidence before requesting authorization. Use its re-entry markers as directed.
Substitute the intended repository, PR number and full reviewed tip from § 7 or the normal
merge command throughout. Hold those values fixed during re-entry.

```bash
# Two checks, because a FAILED `git status` also prints nothing: a corrupt index would
# read as a clean tree, in the merging direction.
_ST=$(git status --porcelain) || { echo "cannot read the worktree — do NOT merge"; exit 1; }
[ -z "$_ST" ] || { echo "tree dirty — do NOT merge"; exit 1; }
# Resolve by matching HEAD, not by preferring the parent. A fork can host its own PRs, and
# both repos can carry PR number N — so parent-first targets a missing or unrelated PR and
# the real one can never be landed. `bot-gate` resolves the same way for the same reason.
# BOTH matching is ambiguous, not a tiebreak: the same branch can be opened as a PR against
# the parent AND the fork, and the two PRs were gated separately — silently merging the
# parent's can land a PR whose reviews nobody checked. Refuse and make the caller say
# which repo.
# Guarded, because a failed lookup is not an answer: an unguarded SELF empties the loop's
# only sure candidate, and a failed parent lookup silently reads as "not a fork" — dropping
# the very candidate whose second PR the ambiguity refusal below exists to catch.
SELF=$(gh repo view --json nameWithOwner -q .nameWithOwner) \
  || { echo "cannot resolve this repository — do NOT merge"; exit 1; }
UP=$(gh repo view --json parent -q 'if .parent then "\(.parent.owner.login)/\(.parent.name)" else "" end') \
  || { echo "cannot resolve the fork parent — a PR there would be invisible; do NOT merge"; exit 1; }
# "No such PR" and "the query failed" share an exit code, so absence is read out of gh's
# own error text; any other failure may be hiding the second match. bot-gate makes the
# same split, but this loop picks the repo the MERGE targets, so it cannot lean on that.
# PullRequest-level not-found only: both candidates are repos the API just named, so a
# Repository-level "could not resolve" or an HTTP 404 is lost access, not absence.
_GH_ERR=$(mktemp) || { echo "mktemp failed"; exit 1; }; trap 'rm -f "$_GH_ERR"' EXIT   # both scripts do this; the snippets leaked it
R=""; _M=0
for _c in ${UP:+"$UP"} "$SELF"; do
  if ! _h=$(gh pr view <N> -R "$_c" --json headRefOid -q .headRefOid 2>"$_GH_ERR"); then
    grep -qiE 'could not resolve to a pullrequest|no pull requests found' "$_GH_ERR" \
      || { echo "cannot query PR <N> in $_c — absence not established; do NOT merge"; exit 1; }
    _h=""
  fi
  if [ "$_h" = "$(git rev-parse HEAD)" ]; then
    _M=$((_M+1)); [ -n "$R" ] || R="$_c"
  fi
done
[ "$_M" -le 1 ] || { echo "PR <N> matches this head in BOTH $UP and $SELF — ambiguous; re-run with the intended repo pinned in every -R"; exit 1; }
[ -n "$R" ] || { echo "no PR <N> whose head is this tree in ${UP:+$UP or }$SELF"; exit 1; }
EXPECTED_REPO=<OWNER/REPO>
EXPECTED_TIP=<FULL_REVIEWED_TIP>
[ "$R" = "$EXPECTED_REPO" ] && [ "$(git rev-parse HEAD)" = "$EXPECTED_TIP" ] \
  || { echo "repository or local tip differs from the intended merge"; exit 1; }
PR_REFS=$(gh pr view <N> -R "$R" --json baseRefName,headRefName) \
  || { echo "cannot resolve the PR branches"; exit 1; }
BASE=$(printf %s "$PR_REFS" | jq -r '.baseRefName // ""')
HEAD_BRANCH=$(printf %s "$PR_REFS" | jq -r '.headRefName // ""')
[ -n "$BASE" ] && [ -n "$HEAD_BRANCH" ] \
  || { echo "cannot resolve the PR branches"; exit 1; }

# Check the exit status. `--delete-branch` makes gh switch branches as a side effect, so a
# FAILED merge still leaves you somewhere plausible-looking; without this the steps below
# "confirm $BASE is healthy" on a tree where nothing landed, and any caller that closes a
# tracker item after this block closes it for a merge that never happened.
# $REVIEWED_TIP is the SHA bot-gate checked in § 7, not a fresh `git rev-parse HEAD`.
# Re-reading HEAD here re-adopts whatever is current — a late amend or concurrent
# automation that pushed after the gate returned — and pins the merge to that, so GitHub
# ACCEPTS the unreviewed head instead of refusing it. The pin is only a guard if it names
# the tree that was actually reviewed.
# Run the gate and REQUIRE its exit status. A command substitution swallows it: bot-gate
# prints its JSON — `tip` included — before exiting 1 on BLOCKED, so `$(... | jq -r .tip)`
# yields a perfectly good SHA from a run that said do not merge, and jq's own exit 0 hides
# it. An amend landing between § 7 and here then produces a BLOCKED gate whose tip is the
# new head, the equality check compares the new head to itself and passes, and the merge
# takes the unreviewed tree — the exact outcome this pin exists to refuse.
# Re-resolved here: this block re-derives $R and $BASE so it can run standalone, and an
# unset $BOT_GATE would execute an empty command and report "do NOT merge" for a gate that
# was merely not found.
for d in "$HOME/.claude/skills/pr-with-codex-bot-review" \
         "${CODEX_HOME:-$HOME/.codex}/skills/pr-with-codex-bot-review" \
         "$HOME/.agents/skills/pr-with-codex-bot-review"; do
  [ -x "$d/scripts/bot-gate" ] && { BOT_GATE="$d/scripts/bot-gate"; break; }
done
[ -n "${BOT_GATE:-}" ] || { echo "bot-gate not found — resolve it as in § 7"; exit 1; }
unset REVIEWED_TIP
# DEGRADED REENTRY A: stop here after repository and BOT_GATE resolution.
GATE_RC=0
GATE_JSON=$("$BOT_GATE" <N> --json) || GATE_RC=$?
if [ "$GATE_RC" -eq 0 ] || [ "$GATE_RC" -eq 4 ]; then
  printf '%s\n' "$GATE_JSON" | jq -se --arg repo "$EXPECTED_REPO" --arg tip "$EXPECTED_TIP" \
    'length == 1 and (.[0] | .repo == $repo and .tip == $tip)' >/dev/null \
    || { echo "gate evidence differs from the intended repository or tip"; exit 1; }
fi
if [ "$GATE_RC" -eq 0 ]; then
  [ "$(printf %s "$GATE_JSON" | jq -r .verdict)" = "NO_PENDING_EVIDENCE" ] \
    || { echo "gate verdict is not NO_PENDING_EVIDENCE"; exit 1; }
  REVIEWED_TIP=$(printf %s "$GATE_JSON" | jq -er .tip) \
    || { echo "gate JSON has no tip"; exit 1; }
elif [ "$GATE_RC" -eq 4 ]; then
  GATE_EVIDENCE=$(git rev-parse --git-path "merge-gate-<N>.json") \
    || { echo "cannot resolve the gate-evidence path"; exit 1; }
  (umask 077; printf '%s\n' "$GATE_JSON" > "$GATE_EVIDENCE") \
    || { echo "cannot preserve exit-4 gate JSON"; exit 1; }
  echo "bot-gate exit 4: preserved JSON at $GATE_EVIDENCE; STOP and load exact skill pr-with-codex-bot-review § 8b"
else
  echo "bot-gate says do NOT merge (exit $GATE_RC)"
  exit 1
fi
# The normal path sets REVIEWED_TIP above. Exit 4 deliberately leaves it unset: complete
# main-skill § 8b and run its fresh live-gate check, then set REVIEWED_TIP only from that
# new JSON before resuming at R_URL below. The saved file is incident evidence, never an
# admission token. A pasted-through sequence cannot drift into a merge because this guard
# refuses it, including in a reused shell that had REVIEWED_TIP set before this gate call.
[ -n "${REVIEWED_TIP:-}" ] \
  || { echo "REVIEWED_TIP unset — do NOT continue; complete § 8b first"; exit 1; }
# Repository, ancestry, retarget, queue, evidence, and reset checks remain mandatory.
# DEGRADED REENTRY B: resume here after completing main-skill § 8b.
# The forge's own clone URL, not a hardcoded github.com one. `$R` is only `owner/repo`,
# so on GitHub Enterprise the literal host either fails or — worse — resolves an unrelated
# PUBLIC repo of the same name and validates ancestry against a stranger's branch.
R_URL=$(gh repo view "$R" --json url -q .url 2>/dev/null) \
  || { echo "cannot resolve the clone URL for $R — do NOT merge"; exit 1; }
R_URL="$R_URL.git"
# Fetch the base AFTER the potentially slow bot gate. Fetching it before the API sweep lets
# the merge target advance during the gate, making the ancestry result stale at merge time.
git fetch "$R_URL" "+refs/heads/$BASE:refs/remotes/upstream/$BASE" \
  || { echo "cannot fetch the merge target — base unknown, do NOT merge"; echo "  (on a private repo cloned over SSH this is usually missing git credentials for https, not a missing base)"; exit 1; }
git merge-base --is-ancestor "refs/remotes/upstream/$BASE" HEAD \
  || { echo "REBASE FIRST — $BASE advanced since the review"; exit 1; }
[ "$REVIEWED_TIP" = "$(git rev-parse HEAD)" ] \
  || { echo "local HEAD moved since the gate ran — re-run § 7"; exit 1; }
# LAST, immediately before the merge. Ancestry answers "did $BASE advance"; it cannot
# answer "is $BASE still the target". A RETARGET points the PR at a different branch
# entirely: $BASE then names the old one, everything above validates that one, and
# `gh pr merge` squashes onto whatever the PR points at now — with the head unmoved, so
# --match-head-commit stays satisfied. Read it here rather than beside the gate because
# every check between the read and the merge widens the window. The window is not zero and
# cannot be: GitHub offers no base pin to match --match-head-commit. It is now one API call
# wide instead of a fetch plus two checks, and a retarget is one click.
BASE_NOW=$(gh pr view <N> -R "$R" --json baseRefName -q .baseRefName) \
  || { echo "cannot re-read the merge target — do NOT merge"; exit 1; }
[ -n "$BASE_NOW" ] && [ "$BASE_NOW" = "$BASE" ] \
  || { echo "the PR was retargeted ($BASE -> ${BASE_NOW:-unknown}) — the panel reviewed a diff against $BASE; re-run § 7"; exit 1; }
gh pr merge <N> -R "$R" --squash --delete-branch --match-head-commit "$REVIEWED_TIP" \
  || { echo "merge did not land — do NOT proceed"; exit 1; }
```

## Confirm landing and reset

From the clean checkout to reset, use the same repository, PR number and full reviewed tip
as the merge request. Keep the saved gate JSON for the [merge report](../pr-with-codex-bot-review/SKILL.md#8a-the-merge-report-must-quote-the-gate).
For the degraded procedure, keep its original exit-4 evidence and save the gate result held
in `GATE_JSON` before leaving that shell. Use the saved observation in the report, since a new
gate run would observe the PR after landing.

```bash
printf '%s\n' "$GATE_JSON" > "${TMPDIR:-/tmp}/merge-evidence-<N>.json"
```

```bash
/path/to/pr-with-codex-bot-review/scripts/confirm-landing OWNER/REPO PR FULL_TIP
/path/to/pr-with-codex-bot-review/scripts/confirm-landing OWNER/REPO PR FULL_TIP --health ./check.sh
```

Run one form. The script waits up to 600 seconds for the PR to reach `MERGED` because an accepted
merge request may only have entered the queue. `--wait SECONDS` and `--interval SECONDS` set the
deadline and poll interval. `--expected-base BRANCH` pins the target when the caller recorded it.
A closed or still-open PR stops the sequence before checkout.

The script fetches the base from the repository where the PR landed, which may differ from
`origin` in a fork. It verifies that the reported squash commit is on that base and that its
tree equals the reviewed tip. The fetched base can include later commits. The script checks the
worktree again after waiting, including untracked files and submodules. It creates a missing local
base at the fetched commit or checks out the existing base and fast-forwards it. Git refuses a
divergent fast-forward, an occupied branch on checkout or an overwrite of an ignored file.
The script refreshes initialized submodules individually with Git's ignored-file protection. If
Git refuses a submodule checkout, the base may already have advanced. Preserve the files Git names
and complete the guarded submodule refresh shown below before retrying. Only a clean checkout at
the fetched commit proceeds to the health command.

For a same-name fork PR, the local base may be the feature branch itself. The script lists the
local-only commits and prints a manual reset command if the local branch is still exactly the
reviewed tip. Use that command only after confirming all of the following in the checkout to reset.

- `$BASE` is the PR's target branch and `$TARGET` is the freshly fetched target from the receiving
  repository. The squash commit is on `$TARGET` and its tree matches `$TIP`, the full reviewed tip.
- `git rev-parse --verify "refs/heads/$BASE"` still returns `$TIP`. Inspect any local commits that
  appeared since the script ran and stop if the tip changed.
- `git status --porcelain --untracked-files=all --ignore-submodules=none` prints nothing.

```bash
git checkout --no-overwrite-ignore --no-recurse-submodules -B "$BASE" "$TARGET" &&
  git submodule foreach --recursive 'test "$(git rev-parse HEAD)" = "$sha1" ||
    git checkout --no-overwrite-ignore --no-recurse-submodules --detach "$sha1"'
```

Pass the repository's gate from its `AGENTS.md` as `--health COMMAND [ARGS...]`, or run it on
the refreshed base separately. Record the command and exit. Continue after exit 0. If the
health command fails, the checkout is already on the fetched base and the script returns the
command's exit status.

## File Follow-ups after the post-merge gate

File each item in the PR body's Follow-ups that still holds at the merged base, the commit the metadata PR's branch starts from; name each one that no longer holds there as resolved in the merge report, not filed.

1. Read the source PR's body and retain its URL. After the successful post-merge
   gate, record the freshly fetched base commit and create a fresh metadata
   branch from that commit **before any tracker writes or commits**. Never
   commit or push directly to the local base: a local-only base commit would
   make the next safe reset refuse.
2. Apply [the filing procedure](../multi-reviewer-loop/references/disposition-rules.md#filing-follow-ups).
   First search open issues; comment only for the same defect already covered at
   equal or higher priority. One issue per distinct defect, including each P3.
   Include evidence at the observed commit, Reviewers, severity and why not
   higher, smallest fix and verification, source task/bead if any, and the PR
   reference. P2: priority 2 `task`, `review-followup`; P3: priority 3 `task`,
   `review-nit`; older P0/P1 outside the brief: its own priority 0/1 `task`,
   `review-preexisting`. Link `related` to the source bead when there is one.
3. With beads, load [`beads-jsonl-path`](../beads-jsonl-path/SKILL.md) and follow
   its resolution, pre-write check, review-every-write and flush procedure.
   Commit **only the resolved tracker file** on the metadata branch; inspect
   the staged diff, require the commit's exit 0, and inspect committed content.
   Push that branch and open its metadata PR at once, referencing the source PR;
   carry it through the owning PR skill's review workflow. Do not leave a
   local-only tracker commit on the base. If nothing was written, no metadata
   PR is needed.
4. Without beads, use the repository's tracker and cite the PR; without any
   tracker, retain the list in the PR body and merge report. Create no tracker.
   Report filed IDs/titles and items resolved at the filing reference state.

For a PR closed without merging, enter only this filing section; do not run the
merge, reset or post-merge gate sequence above. Resolve the intended repository
and PR explicitly, confirm its state is CLOSED and unmerged, fetch its base
branch and branch from that base commit. File only older P0/P1 outside the
brief that still hold on that base, never its P2/P3 items. Use that base as the
filing reference state and otherwise follow the same search, evidence, tracker
and metadata-PR steps. Refuse unrelated worktree changes before branching or
writing, as in the normal path.

`--match-head-commit` takes the **full 40-char OID**, which is why the snippet pins
`$REVIEWED_TIP` from the gate's JSON: it is already the full SHA, and it is the tip the
gate actually checked. Do not substitute `git rev-parse HEAD` here — that re-reads the
current head, so an amend after the gate ran gets pinned to itself and merges unreviewed.
Nor the wrapper's body SHA, which may be abbreviated and would make every merge refuse
with no hint why.

Check before merging, and make it `exit 1` rather than print: a bare `git status
--porcelain` exits 0 either way, and `--delete-branch` makes `gh pr merge` switch branches
itself — so a dirty tree aborts *after* the squash has already landed. Stash if the change
matters; discard only after looking, because `git checkout -- .` is not recoverable.

`checkout -B` rather than `pull` because squash-merge rewrites history — the branch is
repointed at the merge target, not merged with it.
