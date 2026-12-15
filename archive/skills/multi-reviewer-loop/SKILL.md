---
name: multi-reviewer-loop
description: >-
  Review, fix, validate and re-review a branch with a panel. Use for "review loop",
  "multi-reviewer loop", "codex review loop", "review and fix", "review until clean", "codex plus
  opus", "codex plus fable", "get a second reviewer", "get this PR clean" or "before shipping
  substantial work". Leave commits and PR creation to the caller.
argument-hint: "[max-passes] [--reviewers <comma-separated seats>] [focus instructions]"
allowed-tools:
  - Bash
  - Read
  - Write
  - Edit
  - Glob
  - Grep
  - Skill
  - AskUserQuestion
---

# multi-reviewer-loop

Treat seat findings as hypotheses to verify. Keep the full output in files and use
[the disposition rules](references/disposition-rules.md) to decide what needs repair,
filing, or a product or architecture decision.

## Seats

Launch each pass with the installed fastlane skill's `scripts/review.sh`. Set
`FASTLANE_SCRIPTS` to the absolute path of `../fastlane/scripts/` relative to this
installed skill. The required pair is opus (`claude-opus-5-5`) and sol (Codex
`gpt-6.2-sol`), both at high effort. Grok joins the default panel when its
one-word probe answers. Astra and fable run only when named.

Each seat is a capped `systemd-run --user` unit. `review.sh` owns its commands, models,
read-only flags, timeouts, external-mode isolation and no-read list.
See [fastlane's seat rules](../fastlane/SKILL.md#seats-and-commands) and read
[the panel reference](references/reviewer-panel.md) before the first pass.

Dependencies are the installed fastlane skill, a working `systemd-run --user`,
`flock`, GNU `timeout`, and `claude` and `codex` on `PATH`. The `grok` and `agy`
executables are optional. Report `BLOCKED` if the fastlane scripts or the user
launcher are unavailable. If grok or neon is missing, name it in the pass report.
A pass is `DEGRADED` when a required seat fails or answers ambiguously and its
one relaunch does too. Opus and sol are required by default. On a pinned panel
every named seat other than grok and neon is required, fable included. Grok and
neon stay extras. Name an extra that is missing, failed, ambiguous, or still running.

## Inputs

In Claude Code, read `$ARGUMENTS`. In Codex, read the text around the
`$multi-reviewer-loop` mention. Parse in this order:

1. Remove `--reviewers <list>` and its value from the arguments. The list is
   comma-separated, with seats from `opus`, `sol`, `grok`, `neon`, `astra`, and
   `fable`. Map the aliases `claude` to `opus` and `codex` to `sol`. Report any
   other token and stop. A list must name at least one seat other than grok and
   neon, which stay extras; report a list of extras only and stop. Pass the
   resulting seat names as trailing arguments to
   `review.sh`, once per seat. They override its defaults. Omit the list to
   use the default panel. Report an explicitly smaller panel as pinned.
2. Remove a leading positive integer from what remains and use it as `MAX_PASSES`.
3. Put the remaining focus text in the review brief so every seat reads it.

For example, `/multi-reviewer-loop 3 --reviewers opus,sol check the retry path`
runs up to three passes with opus and sol. The brief says `Focus: check the retry path`.

Clamp `MAX_PASSES` to `1..15`. Six is the default because most real review
loops converge within 1-3 passes; beyond six, repeated findings usually mean an
unresolved root cause, missing validation, a false positive, a larger design
issue, or a loop that is generating new findings as fast as it fixes them (each
fix adds review surface). The last case is a cue to run a skeptical audit
(§ 4a), not to keep spending passes.

**A change to the project's own test tooling** (harnesses, drivers, checkers,
smoke, cleanup and gate scripts) gets at most two review passes (owner,
2026-11-17), whatever `MAX_PASSES` says. After pass 2, FILE every finding still
open, a P0/P1 at its own priority labelled `review-followup`; if that filed a
P0/P1, finish `ISSUES_REMAIN` and name each one. The exception is a finding
that touches money, machine deletion or secrets, or a check that can pass when
it should fail: fix that one and review it in a further pass.

For a cheap check, pin a smaller panel with `--reviewers` and name it in the report.

## Workflow

When resuming an existing loop, reopen its recorded passes and collect the
available answers under § 2. Use preflight to start a new loop.

### 1. Preflight

1. Confirm this is a Git repository and start at its top level. Confirm
   `"$FASTLANE_SCRIPTS/review.sh"`, `"$FASTLANE_SCRIPTS/make-diff.sh"` and
   `"$FASTLANE_SCRIPTS/wait.sh"` exist and are executable and `review-snapshot.py`
   is available in the same directory. Check the dependencies above before
   launching. Use `systemctl --user show --property=Version` to check the user manager.

2. Resolve `DIFF_BASE` in this order. Use the first candidate that resolves to a
   commit:
   - PR base branch from `gh pr view`. **On a fork clone this needs the upstream and the
     head-label selector**, or it silently finds nothing and falls through to the next
     candidate — which on a fork is `origin/<feature>`, i.e. HEAD itself, so the pass
     reviews an empty diff and reports "Nothing to review" on a branch full of changes:

     ```bash
     # Probe both, do not force the parent: a fork can host its own PR, and forcing
     # `.parent` makes it invisible. ENUMERATE both — the same branch can have an open PR
     # in the parent AND in the fork, two separately reviewed surfaces with two merge
     # targets, and taking the first found reviews one of them by iteration order. A HEAD
     # match is the tiebreak when it singles one out; otherwise refuse, the same
     # double-match rule bot-gate enforces. A failed parent lookup is UNKNOWN, not "not a
     # fork": guessing "self" there reviews against the fork's base on a real fork.
     SELF=$(gh repo view --json nameWithOwner -q .nameWithOwner 2>/dev/null || echo "")
     # SELF empty means gh cannot see this checkout at all (no gh, no auth, non-GitHub
     # remote): no PR is findable, so fall through to the ladder below. A failed PARENT
     # lookup on a repo gh CAN see is different — that is unknown, and refuses here.
     PARENT=""
     if [ -n "$SELF" ]; then
       PARENT=$(gh repo view --json parent -q 'if .parent then "\(.parent.owner.login)/\(.parent.name)" else "" end') \
         || { echo "cannot resolve the fork parent — do not guess the review base"; exit 1; }
     fi
     BR=$(git branch --show-current)
     HEAD_OID=$(git rev-parse HEAD)
     _GH_ERR=$(mktemp) || { echo "mktemp failed"; exit 1; }; trap 'rm -f "$_GH_ERR"' EXIT   # both scripts do this; the snippets leaked it
     UP="$SELF"; SEL="$BR"; PRNUM=""; _M=0; _HM=0
     for _c in ${PARENT:+"$PARENT"} "$SELF"; do
       # Skips a degenerate candidate: a PARENT that duplicates SELF, and — load-bearing —
       # the SELF="" case above, where PARENT is empty too, so the lone "" iteration is
       # skipped, no `gh pr view -R ""` ever runs, and the ladder below resolves the base.
       [ "$_c" = "$SELF" ] && [ "$PARENT" = "$SELF" ] && continue
       _s="$BR"; [ "$_c" != "$SELF" ] && _s="${SELF%%/*}:$BR"    # gh matches the head LABEL
       # "No such PR" and "the query failed" share an exit code, so absence is read out of
       # gh's own error text. A transient failure read as absence erases one candidate —
       # and with it the double-match refusal below — so the pass reviews against
       # whichever PR the outage left visible. PullRequest-level not-found only: both
       # candidates are repos the API just named, so a Repository-level "could not
       # resolve" or an HTTP 404 is lost access, not absence.
       if ! _j=$(gh pr view "$_s" -R "$_c" --json number,state,headRefOid \
              -q 'select(.state=="OPEN") | "\(.number) \(.headRefOid)"' 2>"$_GH_ERR"); then
         grep -qiE 'could not resolve to a pullrequest|no pull requests found' "$_GH_ERR" \
           || { echo "cannot query $_c for $BR's PR — absence not established; do not guess the review base"; exit 1; }
         _j=""
       fi
       [ -n "$_j" ] || continue
       _M=$((_M+1))
       if [ "${_j#* }" = "$HEAD_OID" ]; then
         _HM=$((_HM+1)); UP="$_c"; SEL="$_s"; PRNUM="${_j%% *}"
       elif [ -z "$PRNUM" ]; then
         UP="$_c"; SEL="$_s"; PRNUM="${_j%% *}"
       fi
     done
     if [ "$_M" -ge 2 ] && [ "$_HM" -ne 1 ]; then
       echo "branch $BR has an OPEN PR in BOTH $PARENT and $SELF and HEAD singles neither out"
       echo "  — two review surfaces, two merge targets. Close one, or pin the intended repo"
       echo "  in every -R before reviewing; do not let iteration order pick."
       exit 1
     fi
     # OPEN only, and an empty PRNUM means "no PR" — fall through to candidate 2, do not
     # abort. The first HARDEN panel runs BEFORE any PR exists (that is the prescribed
     # ordering), so aborting here stops the panel in its most common state. And an
     # abandoned CLOSED PR must not win: `gh pr view` falls back to the most recent closed
     # or merged PR on the branch, which may have targeted a different base entirely.
     # But once a PR IS found, a failed base read is FATAL, not a fall-through: the PR's
     # base is knowable, and the ladder below substitutes the repo default — so a release
     # or stacked PR would silently get reviewed against the wrong diff. Same rule as the
     # fetch below.
     BASE_NAME=""
     if [ -n "$PRNUM" ]; then
       BASE_NAME=$(gh pr view "$SEL" -R "$UP" --json baseRefName \
                     -q .baseRefName 2>/dev/null) && [ -n "$BASE_NAME" ] \
         || { echo "PR $PRNUM exists but its base cannot be read — do not review against a guess"; exit 1; }
     fi
     # FETCH IT. The name alone is not a reviewable ref: on a fork clone `origin` is your
     # fork, so `origin/$BASE_NAME` is stale or absent — and when it is absent the ladder
     # falls through to the branch's own upstream, which IS HEAD. The panel then reviews an
     # empty diff and reports clean on a branch full of changes. Fetch the PR's real base
     # repository into a ref of its own and review against that.
     if [ -n "$BASE_NAME" ]; then
       # A PR exists, so its base is knowable and a failure to fetch it is fatal — that is
       # different from having no PR at all, which is candidate 2's job.
       BASE_REMOTE=$(gh api "repos/$UP/pulls/$PRNUM" --jq .base.repo.clone_url)
       git fetch -q "$BASE_REMOTE" "+refs/heads/$BASE_NAME:refs/remotes/prbase/$BASE_NAME" \
         || { echo "PR $PRNUM exists but its base cannot be fetched — do not review against a guess"; exit 1; }
       DIFF_BASE="refs/remotes/prbase/$BASE_NAME"
     fi
     # else: no open PR — leave DIFF_BASE unset and try the next candidate.
     # ...EXCEPT on a fork. The prescribed ordering runs the first HARDEN panel BEFORE any
     # PR exists, and every candidate the ladder below can reach — @{upstream}, the fork's
     # origin/HEAD, a bare `gh repo view` default — lives in the FORK. When the parent's
     # default branch has a different name (or its tip has moved), those candidates review
     # the wrong diff, and a post-panel base check pinned to the PARENT's base then
     # rejects every rerun with "different base commit"
     # — a deadlock whose remedy re-reviews the same wrong base. Resolve and fetch the
     # parent's own default here, exactly as the PR path above fetches the PR's base.
     if [ -z "${DIFF_BASE:-}" ] && [ -n "$PARENT" ]; then
       P_DEFAULT=$(gh repo view "$PARENT" --json defaultBranchRef \
                     -q .defaultBranchRef.name 2>/dev/null) && [ -n "$P_DEFAULT" ] \
         || { echo "fork with no PR: cannot resolve $PARENT's default branch — do not review against the fork's"; exit 1; }
       PARENT_URL=$(gh repo view "$PARENT" --json url -q .url 2>/dev/null) \
         || { echo "cannot resolve the parent clone URL — base unknown"; exit 1; }
       git fetch -q "$PARENT_URL.git" \
           "+refs/heads/$P_DEFAULT:refs/remotes/prbase/$P_DEFAULT" \
         || { echo "cannot fetch $PARENT $P_DEFAULT — do not review against a guess"; exit 1; }
       DIFF_BASE="refs/remotes/prbase/$P_DEFAULT"
     fi
     ```

   **The feature branch's OWN tracking ref is INELIGIBLE, by NAME and regardless of what
   it points at — skip that ref and keep going down the ladder.** On a pushed feature
   branch `@{upstream}` is `origin/<feature>`: when it equals HEAD, `git diff` against it
   is empty and the seats read nothing; when HEAD is AHEAD of it,
   the diff covers only the unpushed commits while clearance still covers the whole tip,
   which is worse. Neither is a valid base. But OID equality alone cannot disqualify a
   candidate, and neither can being the upstream: a branch cut from and tracking its
   *target* (`git checkout -b feat origin/release`) has `@{upstream}` = `origin/release`,
   which equals HEAD exactly when the whole review surface is staged, unstaged, or
   untracked work — and that is the correct base, not a degenerate one. What identifies
   the degenerate ref is its *name*: it is this branch's own remote counterpart. Skip
   only that.

   Only when the ladder is EXHAUSTED with no eligible candidate is it a resolution
   failure. Say so and stop then; do not review air.

   ```bash
   UPSTREAM=$(git rev-parse --abbrev-ref --symbolic-full-name '@{upstream}' 2>/dev/null || echo "")
   ORIGIN_HEAD=$(git symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || echo "")
   FORGE_BRANCH=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name 2>/dev/null || echo "")
   FORGE_DEFAULT=""
   if [ -n "$FORGE_BRANCH" ]; then
     git rev-parse --verify --quiet "origin/$FORGE_BRANCH" >/dev/null 2>&1 \
       && FORGE_DEFAULT="origin/$FORGE_BRANCH" || FORGE_DEFAULT="$FORGE_BRANCH"
   fi
   for c in "${DIFF_BASE:-}" "$UPSTREAM" "$ORIGIN_HEAD" "$FORGE_DEFAULT" \
            origin/main main origin/master master; do
     [ -n "$c" ] || continue
     git rev-parse --verify --quiet "$c" >/dev/null 2>&1 || continue
     # Only the branch's OWN remote counterpart (`origin/<this-branch>`), by NAME — not by
     # OID. A HEAD-equal upstream under another name (origin/release, tracked as the target,
     # with the surface still uncommitted) is a legitimate base, and the name test already
     # tells the two apart; adding an OID test on top broke the case it was meant to cover.
     # When the branch is AHEAD of its own push ref, the OID differs, the guard stopped
     # firing, and `origin/<this-branch>` became the base — so the panel reviewed only the
     # unpushed commits while clearance still covered the whole tip. Every earlier commit on
     # the branch went unread, which is the partial-diff-full-clearance failure this file
     # exists to prevent.
     if [ -n "$UPSTREAM" ] && [ "$c" = "$UPSTREAM" ] \
        && [ "${UPSTREAM#*/}" = "$(git branch --show-current)" ]; then
       continue   # the branch's own push ref is never the base, however far HEAD has moved
     fi
     DIFF_BASE="$c"; break
   done
   [ -n "${DIFF_BASE:-}" ] || { echo "no eligible base candidate resolves"; exit 1; }
   ```
   - current branch upstream from `git rev-parse --abbrev-ref --symbolic-full-name @{upstream}`
   - remote default branch from `git symbolic-ref refs/remotes/origin/HEAD`
   - repo default branch from `gh repo view --json defaultBranchRef -q .defaultBranchRef.name`
   - `main`
   - `master`

   Prefer `origin/<branch>` when it exists locally, then the matching local branch.
   Pin the merge base and print both values. Use `REVIEW_BASE` for every diff and
   every launcher call so all seats review the same base.

   ```bash
   REVIEW_BASE=$(git merge-base "$DIFF_BASE" HEAD) \
     || { echo "cannot pin a merge base for $DIFF_BASE"; exit 1; }
   printf 'DIFF_BASE=%s\nREVIEW_BASE=%s\n' "$DIFF_BASE" "$REVIEW_BASE"
   ```

3. Create a private review directory with `mktemp -d`. It creates a new directory
   at mode 0700 for prompts, excerpts and raw output.

   ```bash
   REVIEW_DIR=$(mktemp -d /tmp/review.XXXXXX) \
     || { echo "cannot create a private review directory"; exit 1; }
   printf 'None.\n' >"$REVIEW_DIR/follow-ups.md"
   ```

   Each `pass-NN/` holds `diff.patch`, `review-brief.md`, `merged.md` and
   `notes.md`. Its `review/` has one directory per launched seat with `unit`,
   `err`, `exit` and `answer.md`. Keep `summary.md` and `follow-ups.md` at the top.

4. Check for a committed branch diff against `REVIEW_BASE`, staged or unstaged
   changes, or untracked files that Git does not ignore. If all are empty, stop
   with "No changes detected against `<DIFF_BASE>`. Nothing to review."

5. For someone else's PR or patch, set `FASTLANE_REVIEW_MODE=external` on every
   `review.sh` call. Otherwise the launcher detects the mode using
   `FASTLANE_REVIEW_BASE`. Report the mode recorded in each pass's
   `review/review-mode`.

6. Untracked files need no preparation. `make-diff.sh` includes tracked changes
   and untracked, non-ignored files in the diff every seat reads. Do not run
   `git add -N`. Leave any existing intent-to-add entries in the index in place.

7. If the working tree is dirty, continue, but say so explicitly.
   Do not clean, reset, or overwrite unrelated user changes. Limit review
   repairs to files tied to real findings.

### 2. Run one review pass

For each pass `N` from `1` to `MAX_PASSES`:

1. Follow [Running a pass](references/reviewer-panel.md#running-a-pass). With
   `P="$REVIEW_DIR/pass-NN"`, run
   `"$FASTLANE_SCRIPTS/make-diff.sh" "$PWD" "$REVIEW_BASE" "$P/diff.patch"` and
   record the SHA-256 it prints. Write `$P/review-brief.md` from
   [the review brief](references/reviewer-panel.md#the-review-brief). Launch
   `env FASTLANE_REVIEW_BASE="$REVIEW_BASE" "$FASTLANE_SCRIPTS/review.sh" "$PWD" "$BRIEF" "$P/review" "$TAG" [seats]`
   with a fresh output folder and unique tag. The seats read the frozen
   checkout and inputs under `$P/review` while worktree edits can continue.
   Keep each seat's findings out of the other seats' active review.

   Continue authorized independent work. When it runs out, **return control**
   with the pass recorded as pending in `$P/notes.md` and in the reply to the
   caller. Include the pass folder, review output folder, launched units and
   their exit paths, and the snapshot commit from `snapshot.json`. Never poll
   or wait for readers in a development turn.

2. On the next invocation or resume, collect the recorded answers that are
   available. Follow [Collecting a pass](references/reviewer-panel.md#collecting-a-pass).
   Start judging when a pass's required seats have answered, using the failure
   rules below for seats that could not answer. Keep collecting superseded
   passes as their units end.

   Parse each completed `answer.md` with the tolerant pattern in
   [Parsing findings](references/reviewer-panel.md#parsing-findings). Count each
   priority per seat. Re-rate every finding using the
   [disposition rules](references/disposition-rules.md). Lowering P0/P1 needs a
   one-line reason with file:line evidence. Raising to P0/P1 names the clause.

   Collect extras as their answers arrive and include every available answer
   before the next pass or the final report. Process answers from earlier
   passes even if the current pass is pending. A late P0/P1 from an extra
   reopens its pass's judgement. Update its merged findings and dispositions,
   then apply the repair rules to findings that still hold in the current tree.
   Carry still-running extras in the pass notes and collect them on resume.
   They do not delay the next pass or the final report. If the current pass
   still needs a required answer, continue independent work or return with it
   pending again.

3. For each seat, record findings or a clean signal on a successful exit. Zero
   findings without the clean signal is ambiguous. A non-success exit file,
   empty `answer.md`, or `wait.sh` exit 2 for that seat is a failure. Use
   [the recovery rules](references/reviewer-panel.md#when-a-seat-fails): a
   required seat that failed or was ambiguous gets one relaunch, and the pass is
   `DEGRADED` if the relaunch fails or is ambiguous too. An extra seat's failure
   or ambiguous answer is only named.

4. Merge into `pass-NN/merged.md`. Dedupe on the claim: one defect on one code path
   gets one row. List the source seats (for example `opus+sol`) and keep differing
   remedies in the detail. Record explicit disagreements as `CONFLICT` rows
   (§ 3.4).

5. Append the pass number, review mode, launch command, tag and unit names, diff
   SHA-256, each seat's model and status, per-seat priority counts, merged and
   agreement counts, and log paths to `summary.md`. Record any tokens line in
   stderr. Put dispositions, evidence and environment reports in `pass-NN/notes.md`.

6. **Disposition every finding under § 3.** If introduced or brief-blocking
   P0/P1 remains open, repair it and launch the next pass before giving the action
   summary (§ 3.6–3.7), subject to § 4. With only filed or rejected findings, go
   to § 4b before finishing.

   Show the pass header only when there is no open introduced or brief-blocking
   P0/P1, or a § 4 stop condition fires. Give each relevant seat its own line.

   ```text
   PASS N/MAX [DEGRADED if a required seat failed or was ambiguous after relaunch]
   Base: <DIFF_BASE> (<REVIEW_BASE>)
   opus: P0=W P1=X P2=Y P3=Z (ok|failed|ambiguous)
   sol: P0=W P1=X P2=Y P3=Z (ok|failed|ambiguous)
   grok: <ok|failed|ambiguous|missing|still running>
   neon: <ok|failed|ambiguous|missing|still running>
   Merged: Total=T (two or more seats=A one seat=B)
   Filed: <n> (<ids or titles>; pending until finish)
   Logs: <REVIEW_DIR>/pass-NN/
   ```

   Quote only the findings you are acting on. Share full output only on request.

### 3. Fix and validate

**Entry condition: required answers are in or their failure rules have run.**
Rate and disposition every available merged finding, including on a pass with
only follow-ups. If no introduced or brief-blocking P0/P1 remains open, go to
§ 4b, then finish and file. Check seat health separately from dispositions.

For findings requiring repair:

0. **Consider delegating the edit to a fresh implementer (§ 3a).** Keep
   adjudication with the orchestrator.

1. Work from the merged list. FILE follow-ups before repairs. Group related
   introduced or brief-blocking P0/P1 findings and fix the shared cause once.
   Search for every instance of the defect class: other statements of the
   same rule, sibling snippets with the same mistake, and docs or examples
   that would contradict the fix. Fix them in the same edit.

   Key guards on the condition that matters so the rule covers every case.
   After editing, search the repo for the old pattern and quote that check in the
   pass summary.

2. Give P0/P1 repairs raised by two or more seats first attention, then order
   single-source findings by priority. Verify each finding and apply the
   over-specification test even when seats agree.

3. Classify each merged finding as `FIX`, `FILE`, `DEFER`, `REJECT`, or
   `CUT/SIMPLIFY` using the
   [disposition rules](references/disposition-rules.md).
   `FIX` is the default only for P0/P1 introduced by the whole change since
   `DIFF_BASE` or leaving the brief unmet. `FILE` every verified P2/P3 and older
   P0/P1 outside the brief. Never repair P2/P3 in this change, even on the same
   lines as a P0/P1 repair. `REJECT` needs concrete counter-evidence.
   `DEFER` stops for a P0/P1 whose safe fix needs a product or architecture call.
   Apply the over-specification test for `CUT/SIMPLIFY`. List accepted suggestions
   once and file them only if judged P0–P3 defects.

   Keep FILE findings in `$REVIEW_DIR/follow-ups.md` for every seat's later
   briefs. Report a listed follow-up as a finding again only if it meets a P0/P1
   clause. Recheck follow-ups after repairs, remove any the fix resolved, and
   record those as resolved. Another seat's silence is never counter-evidence.
   A single-source finding takes the same evidence to reject.

4. When seats explicitly contradict each other, read the code, decide with
   file:line evidence, and record which seat was right in `pass-NN/notes.md`.

5. After edits, run the narrowest useful verification from nearby tests, targeted
   lint or typechecks, or the repo's instructions or scripts. If no meaningful
   verifier exists, say so in the pass summary. Run a standard cheap gate before
   declaring a non-trivial change clean. Launch after failed validation only if
   the failure predates the change and is unrelated. A green check alone does
   not disprove a finding.

   **For a finding about untested behaviour, or a fix that adds or changes a
   test, verify the test by mutation.** Invert the code, never the test's expected
   value. Run one mutation per property and confirm failure at the intended
   assertion, then restore the fix and observe a green run.

   Use a scratch copy or save the uncommitted fix as a patch before mutation.
   Verify the restored tree against the saved fix. A green run may just mean
   the restoration removed the new test. Isolate anything that could touch
   money, data, or infrastructure in a disposable environment or use a
   non-destructive mutation. Say if a safe red run could not be done.

   A test that stays green against the defect is a finding. Repair it and
   observe both runs, or name the unpinned test and withhold `CLEAN`.

6. **When a pass repaired open P0/P1 findings, launch the next pass before
   writing the action summary.** If a late finding prompted a repair, mark
   any newer pending passes that read a different diff as superseded. Keep
   their unit records and judge their answers as they arrive. Launch
   the repaired candidate under the next unused pass number after the latest
   launch and name its running units in the summary. Respect the § 4 stop
   conditions and the § 4a or § 4b gates. With only filed or rejected findings,
   go to § 4b without launching a repair pass.

7. Print a brief disposition summary in chat:

   ```text
   PASS N ACTIONS
   Next pass: <launched, unit names> | <not launched — why>
   Fixed:
   - [P1][opus+sol] <what changed>
   Deferred:
   - [P1][opus] <decision needed; stops the loop>
   Filed: <n> (<ids or titles>; pending until finish)
   Rejected with evidence:
   - [P3][sol] <why it is disproven>
   Cut/simplified (over-specification):
   - <suggestion not built, or P0/P1 remedy simplified; what covers the case>
   Contradictions resolved:
   - <claim> — <seat> right, per <file:line>
   Validation: <command/result or "no targeted verifier found">
   ```

### 3a. Delegating the edit

When using a fresh implementer to apply already-adjudicated findings, load exact
companion skill
[`multi-reviewer-loop-delegating-edits`](../multi-reviewer-loop-delegating-edits/SKILL.md)
first. It owns the scope contract, non-destructive snapshot, refusal cases, and
exact rollback sequence. This is optional delegation; adjudication remains with
the orchestrator.
**Companion unavailable: do not delegate. Apply the adjudicated fixes in the
orchestrator and continue the loop; do not improvise this delegation procedure.**

### 4. Stop conditions

Stop early and surface the issue when:

- a materially identical finding survives two genuine repairs. Check the
  current tree before counting a repeat. If the fix holds, reject the repeat
  with the line that closes it.
- a required seat fails or answers ambiguously twice in a row, counting its
  relaunch. Surface its log; the pass is `DEGRADED`. An extra seat (grok or
  neon) never triggers this stop.
- every required seat fails or stays ambiguous after its relaunch in the same
  pass. Report `BLOCKED`. Nothing reviewed
  the code. A pinned panel with no usable answer is also `BLOCKED`.
- an introduced or brief-blocking P0/P1 remains plausible and needs a larger
  architectural rewrite or product decision.
- validation fails and the cause is unclear.
- the pass limit is reached.

Stop normal passes and run a [skeptical audit](#4a-skeptical-audit-the-inverted-pass)
when the loop stops converging:

- finding counts stay flat or rise and new findings concern mechanisms added
  by the previous fixes.
- you have made many fixes with zero `REJECT` and zero `CUT/SIMPLIFY`.
- findings move to more peripheral cases while the core has stayed clean.
- one seat has gone clean and stayed clean for two or more passes while another
  keeps producing findings.

Sample the latest findings before choosing the audit. New mechanisms with
their own edge cases call for the audit. Stale versions of a rule or snippet
elsewhere in the repo call for the class sweep in § 3.1. Falling severity can
reflect what the seats read, so apply the consistency gate in § 4b when it is
required. Fixes add review surface. Name any fixes made at the limit that have
yet to be reviewed.

### 4a. Skeptical audit (the inverted pass)

When § 4's convergence signals fire, run an audit in place of the next normal
pass. Use [the audit brief](references/reviewer-panel.md#the-inverted-skeptical-audit-brief)
with `review.sh`, the same seats, and a fresh folder and tag. Use § 2's pending
return and collection. Name what the change must do and ask where an existing
rule or mechanism already covers a case. Each suggestion needs a location, a
reason, and a CUT, SIMPLIFY or MARK-OPTIONAL recommendation.

Verify recommendations with the over-specification test. Apply cuts only for
introduced or brief-blocking P0/P1, FILE verified follow-ups, and list accepted
suggestions once. Ask when a product or architecture choice determines how far
to cut. After cuts, verify the core still works and removed mechanisms have
no dangling references.

### 4b. The consistency pass (the artifact-level pass)

**Entry:** a healthy normal panel pass has no open introduced or brief-blocking
P0/P1 after disposition, **the change documents behaviour**, and the current
diff matches that pass. Compare the SHA-256 from `make-diff.sh` against the same
pinned base before preparing a consistency brief. If the worktree has advanced,
launch a normal pass on the current diff using the next unused pass number, or
report the change as unreviewed if the pass cap is reached. If the diff documents
no behaviour, skip the consistency pass, report "not needed", and allow `CLEAN`
when the other checks pass.

Review the changed files plus any files that document them, including untouched
docs. Look for:

- a summary table, README, overview, or frontmatter that misstates the behaviour
- two statements of a rule or call sites of a helper that have drifted apart
- a constraint in one file that forbids what another requires
- an example, template, or schema that no longer matches the code
- a documented flag, path, command, section number, or field that does not exist

Use [the consistency brief](references/reviewer-panel.md#the-consistency-pass-brief)
with `review.sh`, the same seats, and a fresh folder and tag. Use § 2's pending
return and collection. Re-rate and disposition its findings. Verify which side
is wrong before editing. Fix only introduced or brief-blocking P0/P1 and keep
FILE items in the follow-ups list.

After a consistency fix, re-run both the panel and consistency pass on the
new diff. Both must be clear of open introduced or brief-blocking P0/P1 on the
same tree. Re-runs count against `MAX_PASSES`. If the limit is exhausted after
repairs, finish `ISSUES_FIXED_UNCONFIRMED` and offer more passes.

### 5. Finish

`CLEAN` requires healthy required seats, clean validation, and no open
introduced or brief-blocking P0/P1 in the panel or any required consistency
pass on the same tree. FILE verified P2/P3 and older P0/P1 outside the brief.
After a fix, re-run the panel and any required consistency pass.

At the finish, file each finding dispositioned FILE that still holds in the repository with the work you accept, committed or not; for this loop that is the working tree at the finish, since the loop never commits. List each one a later fix removed in the report as resolved, not filed. Leave the tracker write uncommitted, as the loop leaves everything.

Use [disposition-rules.md § Filing follow-ups](references/disposition-rules.md#filing-follow-ups):
search open issues, dedupe only the same defect at equal or higher priority,
and retain all required evidence, source, rating, smallest fix and verification.
This finish step also applies when blocked or stopped at the pass cap. Tracker
writes are finish metadata, not repairs requiring another panel.

If a required seat failed or was ambiguous after its relaunch and the findings otherwise allow
a clean verdict, report `CLEAN_DEGRADED` and name the seat that never weighed in.
Report missing grok or neon without degrading the panel.

Before reporting clearance, compare the current diff hash from `make-diff.sh`
against the same pinned base with the hashes recorded for the applicable
passes. If the worktree has advanced since the reviewed snapshot, report which
tree was reviewed and which changes still need review. Use
`ISSUES_FIXED_UNCONFIRMED` when fixes are unreviewed, and offer a confirmation pass.
If the change documents behaviour and the required consistency pass did not
run, report `CLEAN_DIFF_ONLY` and give the reason.

When more than one status fits, report the first that applies:
`BLOCKED` → `ISSUES_REMAIN` → `ISSUES_FIXED_UNCONFIRMED` → `CLEAN_DEGRADED` →
`CLEAN_DIFF_ONLY` → `CLEAN`. A degraded panel that did not run § 4b reports
`CLEAN_DEGRADED` and explains the consistency status separately.

Report the actual seats and mark a pinned panel. Give the final report with
the answers available. List any extra still running, including extras from
earlier passes, with the recorded details needed to collect it on resume.

```text
MULTI-REVIEWER LOOP COMPLETE
Status: CLEAN | CLEAN_DIFF_ONLY | CLEAN_DEGRADED | ISSUES_FIXED_UNCONFIRMED | ISSUES_REMAIN | BLOCKED
Panel: opus (<ok|failed>), sol (…), grok (<ok|failed|ambiguous|missing|still running>), neon (…)
Review mode: <internal|external …>
Passes run: N/MAX
Base: <DIFF_BASE> (<REVIEW_BASE>)
Review dir: <REVIEW_DIR>
Latest pass: <REVIEW_DIR>/pass-NN/
Fixed: P0=W P1=X
Filed: <n> (<ids or titles>)
Resolved follow-ups: <count or none>
Agreement: two or more seats=A one seat=B
Deferred: <count or none>
Rejected with evidence: <count or none>
Cut/simplified (over-specification): <count or none>
Contradictions resolved: <count or none>
Remaining: <count or none>
Validation run: <short summary>
Consistency pass (§ 4b): <ran, N findings | not run — why | not needed (the change documents no behaviour)>
Fixes since last review: <none | N, unreviewed>
```

Also give the latest pass's per-seat log paths and the `summary.md` path. List
remaining findings with their source seats, deferred P0/P1, filed follow-ups,
accepted suggestions, evidence for rejections, reasons for cuts, and how you
resolved any contradictions. Link directly to the latest pass folder.

## When to ask the user

Only ask the user at the end, or when you hit a genuine decision boundary.
(In Claude Code, use the `AskUserQuestion` tool; in Codex, simply present the
options as text.)

If clean:
- A) Ship / open a PR
- B) Run one more review pass
- C) Stop here

If issues remain or you are blocked:
- A) Continue with 3 more passes
- B) Stop and leave the remaining findings documented
- C) Stop here

If the status is `CLEAN_DIFF_ONLY` (diff clean, consistency never checked):
- A) Run the § 4b consistency pass now
- B) Accept diff-only and ship
- C) Stop here

If the status is `ISSUES_FIXED_UNCONFIRMED` (fixes applied after the last review):
- A) Run one confirmation pass over the fixes (recommended — this is where
     fix-induced regressions show up)
- B) Ship the unreviewed fixes
- C) Stop here

If the final pass was degraded:
- A) Retry the failed seat (fix auth / rerun) before deciding
- B) Accept the result without the failed seat and ship
- C) Stop here

## Guardrails

- Every finding ends as fixed (introduced or brief-blocking P0/P1 only), FILE,
  deferred for a P0/P1 decision, or disproven. Report accepted suggestions once.
  You may delegate the edit (§ 3a) and keep adjudication yourself.
- Run seats independently and in parallel. Keep findings and raw output from
  one seat out of another seat's active review. Later briefs include the
  orchestrator's adjudicated follow-up list and, on re-review, the previous
  pass's merged findings and dispositions available at launch.
- Keep chat concise and keep full reviewer output in the logs.
- Never commit, ship, stash, or reset automatically.
- Never edit unrelated files just because they are in the working tree.
- FILE verified P2/P3 and older P0/P1 outside the brief. Defer an introduced or
  brief-blocking P0/P1 explicitly or cite counter-evidence if you decline the
  fix. Another seat's silence is never evidence for rejecting it.
- Name failed seats and why they failed. Apply the degraded status when a
  required seat fails or is ambiguous after relaunch.
- Surface the exact auth or CLI error. Disposition findings from healthy seats
  under § 3 and stop under § 4 when a required seat has failed or been
  ambiguous twice.
