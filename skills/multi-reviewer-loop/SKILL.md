---
name: multi-reviewer-loop
description: >-
  Iteratively review, fix, validate, and re-review the current branch with
  `codex review` and a high-effort Claude reviewer in parallel. Reconcile their
  findings as hypotheses, fix introduced or brief-blocking P0/P1 and file other
  defects as follow-ups, then run a cross-file and
  documentation consistency pass; diff-clean alone is not complete. Use for
  "review loop", "multi-reviewer loop", "codex review loop", "review and fix",
  "review until clean", "codex plus opus", "codex plus fable", "get a second
  reviewer", "get this PR clean", or before shipping substantial work. Stops at
  the pass limit, never commits or opens a PR, and requires evidence to reject
  findings. Suggest it proactively after substantial implementation or when a
  first review finds issues.
argument-hint: "[max-passes] [--reviewers codex|claude|codex,claude] [focus instructions]"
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

Drive a tight two-reviewer review loop without bloating the agent's own context.

Two reviewers with different failure modes catch more than either alone, and
their *disagreements* carry information a single reviewer can't give you: a
P0/P1 repair both raise is worth fixing first; a finding only one raises still needs
your own judgment; a reviewer that keeps going quiet while the other ratchets is
telling you the change is done.

## Tool dependencies

The default panel is two reviewers, run in parallel every pass:

| Reviewer | Command | Notes |
|---|---|---|
| `codex` | `codex review --base "$DIFF_BASE" -c 'model="gpt-6.2-sol"' -c 'model_reasoning_effort="high"'` | Diff-scoped, structured `[P*]` output |
| `claude` | `env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m claude -p "<review prompt>" --model "$CLAUDE_MODEL" --effort high --output-format json` | Repo-aware, reads beyond the diff |

**The Claude slot is a role, not a model.** `$CLAUDE_MODEL` is resolved once per run
by a bounded probe down a ladder — `opus` alone by default, or a user pin that *replaces*
the ladder instead of heading it (fable runs only when a caller names it) — because a
model you cannot reach *hangs* rather than erroring, and finding that out inside a real
pass costs the full 25-minute timeout. When no candidate answers, the Claude reviewer is
simply unavailable — the same case as a missing CLI, handled by the same rule below. The probe, the measured evidence for it,
and the mid-run re-resolution rule are in
[references/reviewer-panel.md](references/reviewer-panel.md) § Resolving the Claude
reviewer's model. Read it before the first pass.

Both CLIs must be on `PATH` and authenticated. `jq` is needed to unwrap the
Claude reviewer's JSON, and GNU `timeout` — named `timeout`, or `gtimeout` from
Homebrew coreutils; resolve it once by **validating** each candidate with
`--kill-after=1s 1s true`, not by `command -v` alone, which cannot tell GNU's from
busybox's — to bound each reviewer, since both CLIs can hang indefinitely, writing
nothing and never exiting.

- If **both** are missing, stop and tell the user to install them.
- If **one** is missing or unauthenticated, run the loop with the survivor and
  label every pass `DEGRADED` — a degraded loop can reach `CLEAN_DEGRADED`, never
  plain `CLEAN`.
- **A model falling back is not a reviewer failing.** When the Claude slot resolves
  to a later ladder entry, the panel is still two independent reviewers and can
  reach plain `CLEAN`; report which model filled the slot. `DEGRADED` is for a slot
  left **empty** — every ladder candidate failed, or codex did.
- Default to `gpt-6.2-sol` at `high` for codex and the first reachable ladder entry
  at `--effort high` for Claude. If the user or repo pins different models, honor
  that — a pin replaces the ladder rather than prefixing it, so a pinned model that
  cannot be reached is a failure to report, not a licence to substitute. If
  `gpt-6.2-sol` is unavailable, retry once with the environment default model and
  note the fallback. Every codex call, including model overrides and fallbacks,
  must explicitly set `model_reasoning_effort=high`; if unsupported, report the
  reviewer unavailable. In external mode, keep `--safe-mode`, `--strict-mcp-config`
  and `--mcp-config` with the empty configuration for Claude. For Codex, keep
  `-C /`, `-c project_doc_max_bytes=0` and `--sandbox read-only`. If a reviewer rejects
  any of these options, report it unavailable for the pass. For any other unrecognized
  flag, retry without that flag and note the incompatibility.
- Web search is enabled by default in current Codex CLI releases, so do not pass
  `--enable web_search_cached`.

Exact invocations, the Claude reviewer prompt, and per-reviewer failure handling
live in [references/reviewer-panel.md](references/reviewer-panel.md). Read that
file before the first pass.

Persist full reviewer output to files, keep chat summaries short, and only ask
the user when a finding needs a real product or architecture decision.

This skill may be suggested proactively, but do not start running it unless the
user explicitly asked for it or clearly agreed.

Default stance: treat findings from either reviewer as review hypotheses that
deserve verification, not mandates. The goal is to resolve or properly escalate
findings, not to win an argument with a reviewer — and not to credulously
implement every one. A finding can be valid *as stated* yet not worth building
(over-specification): the loop only ever pushes toward *adding*, so you supply
the counter-pressure toward simplicity. Two reviewers push twice as hard in that
direction, so this matters more here than with one. Accepting every finding for
several passes, or a loop that keeps spawning new findings as fast as it fixes
them, is a signal to step back, not to keep going.

## Inputs

Parse the user's request for arguments. In Claude Code, these arrive via
`$ARGUMENTS`; in Codex, extract them from the text surrounding the
`$multi-reviewer-loop` mention.

Parse in this order, so a flag never leaks into the focus text:

1. **`--reviewers <list>`** anywhere in the arguments: pin the panel to
   `codex`, `claude`, or `codex,claude`, and remove both tokens from what remains.
   Default is `codex,claude`. A single-reviewer run by explicit user request is
   not "degraded" — report it as a pinned panel.

   Accept a **model name** where the slot name goes — `--reviewers codex,opus` — and
   treat it as pinning both the slot and its model. `fable` keeps working for the same
   reason: it is a pin only, never the default or a fallback (owner, 2026-11-19).

   **Known names only: `fable`, `opus`.** A token that is neither a slot nor one of
   those is an error — say so and stop, exactly as an unknown `--reviewers` value did
   before this change. Treating anything unrecognised as a model pin turns a typo into
   a silent one-reviewer run: `--reviewers codex,opsu` would pin a nonexistent model,
   fail its only rung, drop the Claude reviewer, and hand back a `DEGRADED` codex-only
   loop without ever mentioning the typo.

   A pin must actually reach the probe, which reads exactly one variable. Parsing it
   into a local and never exporting it is not a pin — the run then silently uses the
   default ladder and every report names the model the *ladder* picked:

   ```bash
   # BEFORE the parse loop — initialising it here is what keeps `set -u` happy on the
   # no-pin path (every ordinary run) WITHOUT clearing a pin the parse just recorded.
   CLAUDE_MODEL_PIN=""
   # ... parse `--reviewers`, setting CLAUDE_MODEL_PIN when a token is a model name ...
   # `--reviewers codex,opus` -> panel `codex,claude`, ladder pinned to `opus`.
   # A pin REPLACES the ladder, so an unreachable pinned model fails the slot instead
   # of substituting: the user asked for that model by name.
   if [ -n "$CLAUDE_MODEL_PIN" ]; then export CLAUDE_REVIEWER_MODELS="$CLAUDE_MODEL_PIN"; fi
   ```

   The order is the whole point, and getting it wrong is silent: initialised *after*
   the parse, the assignment clears the pin, the probe runs the default ladder, and a
   user who asked for `opus` gets whichever model the ladder reached — reported as
   valid. That is the substitution this rule exists to forbid, reintroduced by the line
   meant to make the rule safe.
2. **A leading positive integer** in what's left: use it as `MAX_PASSES` and
   remove it.
3. **Everything still remaining** is focus text (possibly empty).

So `/multi-reviewer-loop 3 --reviewers codex fix the retry path` means three
passes, codex only, focused on the retry path — and `--reviewers codex` must not
end up in the focus string.

In internal mode, focus text is applied to the **Claude reviewer's prompt only**. `codex review`
cannot take a prompt alongside `--base` (see § 2), so codex always reviews the
whole diff. That asymmetry is fine — and arguably useful, since one reviewer
staying unfocused is how the loop still catches what you weren't looking for —
but report it rather than implying both reviewers were focused.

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

Two reviewers cost roughly twice as much per pass as one. That is the point —
but if the user asks for a cheap check, `--reviewers codex` or
`--reviewers claude` is the honest way to give it to them, not silently dropping
a reviewer.

## Workflow

### 1. Preflight

1. Confirm this is a git repo and check both reviewer CLIs (`codex`, `claude`)
   plus `jq`. Record which reviewers are actually available; that set is the
   panel for every pass.

   **Resolve `$TO` here, unconditionally**, by validating each candidate:

   ```bash
   TO=""
   for _c in timeout gtimeout; do
     if command -v "$_c" >/dev/null 2>&1 && "$_c" --kill-after=1s 1s true >/dev/null 2>&1; then
       TO=$(command -v "$_c"); break
     fi
   done
   [ -n "$TO" ] || { echo "no GNU timeout (nor gtimeout) — cannot bound the reviewers"; exit 1; }
   ```

   Not inside § 1.5's model probe, even though that block can also resolve it. The
   probe is skipped on a codex-only panel while § 2's launches are not, so a `$TO` that
   originates there leaves `--reviewers codex` — a documented invocation — exiting
   before it reviews anything, reporting a missing GNU `timeout` on a host that has one.
   Validate rather than locate: `command -v` cannot tell GNU's from busybox's.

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
   is empty and both reviewers return clean having read nothing; when HEAD is AHEAD of it,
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

   Prefer `origin/<branch>` when it exists locally. Otherwise use the matching
   local branch name. Print both the chosen branch name and the exact
   `DIFF_BASE` ref you will review against. Both reviewers must get the same
   base — a panel comparing different bases produces incomparable findings.

3. Create a unique review directory:

   ```bash
   _PROJECT=$(basename "$(git rev-parse --show-toplevel)")
   _BRANCH=$(git branch --show-current 2>/dev/null | tr '/ ' '__')
   _TS=$(date -u +%Y%m%dT%H%M%SZ)
   # `mktemp -d`, not `mkdir -p`: this directory holds full reviewer output quoting the
   # code under review, the findings with excerpts, and the prompt, and under the common
   # 0022 umask a plain `mkdir -p` leaves it 0755. `mktemp -d` creates EXCLUSIVELY at 0700
   # — which `(umask 077; mkdir -p ...)` does not, since `-p` is "no error if existing"
   # and keeps an existing directory's mode, so on a shared host anyone can pre-create
   # this otherwise predictable path.
   REVIEW_DIR=$(mktemp -d "/tmp/review-${_PROJECT}-${_BRANCH:-detached}-${_TS}.XXXXXX") \
     || { echo "cannot create a private review directory"; exit 1; }
   printf 'None.\n' >"$REVIEW_DIR/follow-ups.md"
   ```

   Store each pass separately, one file per reviewer:
   - `pass-01.codex.txt` / `pass-01.codex.stderr.txt`
   - `pass-01.claude.txt` / `pass-01.claude.raw.json` / `pass-01.claude.stderr.txt`
   - `pass-01.merged.md` — the deduped finding table for that pass
   - `pass-01.notes.md` — dispositions and evidence
   - `summary.md`

   Named for the **slot**, not the model, because the model can change mid-run. Which
   model produced a file goes in `summary.md` and the pass header — never in the
   filename, where a fallback would turn the name into a false claim about who wrote
   it.

4. Check whether there is anything to review.
   Treat these as reviewable changes:
   - committed branch diff vs `DIFF_BASE`
   - staged changes
   - unstaged changes
   - untracked source files

   If all are empty, stop: "No changes detected against `<DIFF_BASE>`.
   Nothing to review."

5. **Select the [review mode](references/reviewer-panel.md#preparing-review-mode)** before probing.
   For someone else's PR or patch, set `FASTLANE_REVIEW_MODE=external` before that step.
   Automatic detection is a fallback.

   **Resolve `$CLAUDE_MODEL`** with the bounded probe in
   [references/reviewer-panel.md](references/reviewer-panel.md) § Resolving the Claude
   reviewer's model, and print the model you got. Do this once, here — not per pass,
   and not lazily inside the first pass, where an unreachable model burns the whole
   `RC_TIMEOUT` before anyone learns it was unreachable.

   **After** the no-work check above and **only if the panel includes the Claude
   slot.** The probe spends up to 90 seconds per unreachable rung and costs a real
   (if small) amount, so a `--reviewers codex` run must not pay it — and neither
   should a run that is about to stop with "nothing to review".

   If no candidate answers, the Claude reviewer is **unavailable for this run**. That
   is not a new state: drop it from the panel and every existing rule applies
   unchanged — do not launch it, run each pass on the survivor, label them `DEGRADED`,
   and finish no better than `CLEAN_DEGRADED`. Say which models were tried.

   **Unless it was the only reviewer.** On `--reviewers claude` or a model-only pin,
   dropping it leaves an empty panel, and "continue on the survivor" has no survivor
   to continue on. Report `BLOCKED` — nothing reviewed the code. Do not quietly
   substitute codex: the user pinned a reviewer, and running a different one is the
   substitution this whole section exists to prevent, one level up.

6. **Make untracked source files visible to codex, or the panel reviews two
   different things.** Measured behavior of `codex review --base`: it covers
   committed *and* uncommitted changes to **tracked** files, but **not untracked
   files** — and `--uncommitted` (which does cover them) cannot be combined with
   `--base`. The Claude reviewer is told to read untracked files, so on a tree
   with new files the two reviewers silently review different content.

   Before the first pass, if `git status --short` shows untracked source files:

   ```bash
   git add -N <each untracked source file>   # intent-to-add: shows in git diff, stages nothing
   ```

   `git add -N` makes them appear in `git diff` and in codex's base review without
   committing or staging content. If you can't or won't do that, say so in the
   pass summary and **never report `CLEAN` from a codex-only panel while
   unreviewed untracked files exist** — nothing looked at them.

7. If the working tree is dirty, continue, but say so explicitly.
   Do not clean, reset, or overwrite unrelated user changes. Only edit files
   tied to real findings.

### 2. Run one review pass

For each pass `N` from `1` to `MAX_PASSES`:

1. Run every panel reviewer **in parallel** and write full output to that pass's
   files. A pass can take 10-15 minutes. In Claude Code the Bash tool's timeout
   caps at 600000 ms, so either run the block in background mode or split it into
   two backgrounded calls; in Codex, the shell will wait naturally. **Backgrounding
   removes the harness's own timeout, so wrap each reviewer in `timeout` yourself** —
   an unbounded reviewer can hang with no output and no exit, and a backgrounded one
   has nothing left to reap it. The full
   command block, including the reviewer prompt, is in
   [references/reviewer-panel.md](references/reviewer-panel.md). Its internal-mode shape is:

   ```bash
   set -m          # each reviewer in its own process group; the escape hatch needs it.
                   # `set -m`, not `setsid` — that is util-linux and absent on macOS,
                   # which this skill supports. See references/reviewer-panel.md.
   PASS_ID=$(printf '%02d' "$N")
   # Reuse the validated $TO from § 1.1 PREFLIGHT — not from § 1.5's probe, which is
   # skipped on `--reviewers codex` and so cannot be its source. (Pointing this at the
   # probe is what made codex-only runs abort here reporting a missing GNU timeout on a
   # host that had one.) Do not re-resolve with `command -v timeout || command -v
   # gtimeout` either: that picks a busybox `timeout` whenever it exists, and these
   # calls then die instantly on `--kill-after` with nothing naming the dependency.
   [ -n "${TO:-}" ] || { echo "no validated GNU timeout — see references/reviewer-panel.md"; exit 1; }
   "$TO" --kill-after=60 1500 codex review --base "$DIFF_BASE" \
     -c 'model="gpt-6.2-sol"' -c 'model_reasoning_effort="high"' \
     </dev/null >"$REVIEW_DIR/pass-${PASS_ID}.codex.txt" 2>"$REVIEW_DIR/pass-${PASS_ID}.codex.stderr.txt" &
   CODEX_PID=$!
   "$TO" --kill-after=60 1500 \
     env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m claude -p "$(cat "$CLAUDE_PROMPT_FILE")" --model "$CLAUDE_MODEL" --effort high --output-format json \
     --tools "Bash,Read,Glob,Grep" --allowedTools "Bash,Read,Glob,Grep" \
     --disallowedTools "Edit,Write,NotebookEdit" \
     </dev/null >"$REVIEW_DIR/pass-${PASS_ID}.claude.raw.json" 2>"$REVIEW_DIR/pass-${PASS_ID}.claude.stderr.txt" &
   CLAUDE_PID=$!
   # `|| VAR=$?` — a timeout kill returns 124/137, and under `set -e` the bare
   # `; VAR=$?` form terminates the shell before the status is ever captured.
   CODEX_RC=0; wait "$CODEX_PID" || CODEX_RC=$?
   CLAUDE_RC=0; wait "$CLAUDE_PID" || CLAUDE_RC=$?
   ```

   For external mode use the [reference commands](references/reviewer-panel.md#running-the-panel).

   That is the two-reviewer panel. On a one-reviewer panel — pinned, missing CLI, or an
   exhausted ladder — launch only the reviewer in the panel and skip the other's launch,
   `wait` and unwrap as a unit, which is how this skill has always handled a reviewer it
   does not have.

   **Do not pass focus text as a `codex review` argument.** `codex review` rejects
   a `[PROMPT]` argument together with `--base` (`error: the argument '[PROMPT]'
   cannot be used with '--base <BRANCH>'`), so a focused run would fail arg
   parsing and degrade the internal panel. In the summary report whether focus went to Claude
   alone (internal) or both passes (external).

   Never run them sequentially just to read the first one's output — the panel's
   value is two *independent* reads. Feeding codex's findings into the Claude
   reviewer's prompt collapses it into an echo chamber.

   **Do not edit the repo until both `wait`s have returned.** An edit made to a
   tracked file while `codex review` is in flight is silently destroyed, and the
   commit that should have carried it prints `nothing to commit, working tree
   clean` with the content absent from the file and from `HEAD`. Backgrounding
   both reviewers is exactly what puts this loop in the hazard window: codex's
   findings are readable while the Claude reviewer is still running, and acting on them there
   is how the work disappears. If you must edit sooner, kill **both** reviewers by the
   PIDs you captured at launch and **then reap them** — `kill` only *sends* SIGTERM
   and returns immediately, so the wrapper and the reviewer are still shutting
   down when it comes back, and an edit right after is still inside the window:

   ```bash
   # BOTH reviewers, not just codex. The hatch abandons the pass, and this section's own
   # rule is that every reviewer has exited before you edit — leaving the Claude one alive holds a
   # Bash-capable process against the tree you are about to change, and unreaped besides.
   for _p in "$CODEX_PID" "$CLAUDE_PID"; do
     kill "$_p" 2>/dev/null || true        # never `pkill -f`; already-exited is fine
   done
   # Bounded escalation. Signalling the `timeout` wrapper from outside forwards TERM but does
   # NOT start its --kill-after timer, so a reviewer that ignores TERM leaves wrapper and
   # child alive and the waits below block until the original 1500s deadline — which is
   # exactly the hung-reviewer case this hatch exists for. Give it a few seconds, then KILL
   # the process group.
   sleep 5
   for _p in "$CODEX_PID" "$CLAUDE_PID"; do
     # Signal the GROUP unconditionally, never `kill -0 "$_p"` first: that probes the
     # former group LEADER, and a wrapper that exits on TERM while a TERM-ignoring child
     # retains its PGID leaves the leader dead and the child running — the probe fails,
     # the group KILL is skipped, and `wait` returns with that child still writing to the
     # worktree. KILL on an already-empty group is harmless, so the probe saves nothing.
     kill -KILL -- "-$_p" 2>/dev/null || true
   done
   CODEX_RC=0; wait "$CODEX_PID" || CODEX_RC=$?   # reaping is what closes the window
   CLAUDE_RC=0; wait "$CLAUDE_PID" || CLAUDE_RC=$?
   ```

   Both `||`s are load-bearing under `set -e`, and they guard different moments.
   `kill` fails if codex exited on its own between your decision and the signal —
   a race you cannot exclude — so an unguarded `kill` exits the shell before the
   `wait`. And `wait` on a TERM-killed process returns **143**, so an unguarded
   `wait` exits it before the edit this hatch exists for. Either way the Claude reviewer is left
   running unreaped. § 2's own `wait`s carry the same `|| VAR=$?` for the same
   reason.

   Then accept the lost pass. Full detail, the commit-time assertion, and the
   probe that gives a false all-clear are in
   [references/reviewer-panel.md](references/reviewer-panel.md).

2. Unwrap the Claude reviewer's JSON into a plain findings file with `jq`, and
   parse findings from both reviewers with the shared pattern in
   [references/reviewer-panel.md](references/reviewer-panel.md) § Parsing findings.
   Keep per-priority counts **per reviewer**. The orchestrator re-rates every
   finding on the policy rubric in
   [disposition-rules.md](references/disposition-rules.md): reviewer tags are
   evidence, not verdicts. Lowering P0/P1 needs a one-line reason with file:line
   evidence; raising to P0/P1 names the applicable clause. Codex's `--base` mode
   cannot take our rubric prompt, so re-rate its tags here too.

   **Do not tighten that pattern to "the severity tag is the first token."** Only
   the Claude reviewer is prompted, so only it obeys a format you dictate; `codex
   review` cannot take a prompt alongside `--base` and emits markdown bullets
   (`- [P1] …`). A first-token rule silently scores every codex pass as zero
   findings — which § 4 then treats as *ambiguous twice in a row* and aborts the
   loop while codex was working perfectly.

3. Detect clean vs ambiguous vs failed, per reviewer:
   - **Clean**: exit 0, zero findings, and output explicitly says there are none
     (`No findings.` for the Claude reviewer).
   - **Findings present**: one or more `[P*]` items.
   - **Ambiguous**: exit 0, no `[P*]` items, no explicit clean signal. Do not
     treat as clean — surface the log.
   - **Failed**: non-zero exit, `is_error: true` in the Claude JSON, or empty
     output. **Exit 124 or 137 is the timeout** and counts here — a reviewer that ran
     out of time reviewed nothing. (137 is the `--kill-after` path, used when the
     reviewer ignored TERM.) Record it, drop that reviewer from this pass, and mark
     the pass `DEGRADED`. See the recovery rules in the reviewer-panel reference.

4. Merge the two finding lists into `pass-NN.merged.md`. Dedupe on *claim*, not
   wording: same file, same code path, same defect = one merged finding. Tag each
   merged finding with its source — `BOTH`, `CODEX`, `CLAUDE`, or `CONFLICT` when the two
   reviewers explicitly disagree about the same code (§ 3.4 — those rows are the
   highest-value ones in the pass) — and keep both
   reviewers' phrasings when they differ in what they'd have you do about it.
   Cross-reviewer agreement rules are in
   [references/disposition-rules.md](references/disposition-rules.md).

5. Append a short entry to `summary.md` with:
   - pass number
   - **the model that filled the Claude slot for this pass**, and whether it came from
     the ladder default, a user pin, or a mid-run fallback. This is the durable record
     the slot-based filenames deliberately do not carry — omit it and the provenance
     gap the rename closed simply reopens somewhere else.
   - commands used, and each reviewer's exit status
   - counts by priority, per reviewer, plus merged/deduped totals
   - agreement counts (`BOTH` / `CODEX`-only / `CLAUDE`-only)
   - tokens line from stderr, if present
   - log file paths

6. **Disposition every finding under § 3. If open P0/P1 findings introduced by
   the whole change since `DIFF_BASE` or leaving the brief unmet remain, go
   straight to the repairs in § 3.** Their fixes, validation and next pass launch
   still have to happen before the summary (§ 3.7). A pass with only P2/P3 or
   older P0/P1 outside the brief finishes after FILE; it needs no repair pass.
   Continue to § 4b before finishing the loop.

   Show this only when the pass has no open introduced or brief-blocking P0/P1, or when a § 4 stop
   condition fires — the cases where stopping is the correct outcome rather than a lapse:

   ```text
   PASS N/MAX  [DEGRADED if a reviewer failed]
   Base: <DIFF_BASE>
   codex: P0=W P1=X P2=Y P3=Z  (ok|failed|ambiguous)
   claude (<model>): P0=W P1=X P2=Y P3=Z  (ok|failed|ambiguous)
   Merged: Total=T  (both=A codex-only=B claude-only=C)
   Filed: <n> (<ids or titles>; pending until finish)
   Logs: <REVIEW_DIR>/pass-NN.*
   ```

   Quote only the specific findings you are about to act on. Do not paste full
   reviewer output into the conversation unless the user asks.

### 3. Fix and validate

**Entry condition: every reviewer has exited.** Not "codex has finished and I can
see its findings" — both `wait`s returned. Editing a tracked file while `codex
review` is still running destroys the edit silently (§ 2), so the first fix of
this phase cannot legally start until the last reviewer of the previous one is
dead. This is an ordering rule, not a preference; the skill tells you to run the
reviewers in parallel, which is precisely what makes the early-start tempting.

First rate and disposition every merged finding using step 3 below, including
a pass with only follow-ups. If no introduced or brief-blocking P0/P1 remains
open, go to § 4b (the consistency pass), then finish and file. Reviewer health
still has to be checked separately; FILE does not turn a failed reviewer clean.

For findings requiring repair:

0. **Consider delegating the EDIT to a fresh implementer — see § 3a.** You still
   decide what is real; you do not have to be the one who types the fix. On a long
   loop this is usually the higher-leverage split.

1. Work the merged list, not two separate lists. FILE follow-ups before repairs;
   the class sweep below applies only to introduced or brief-blocking P0/P1.
   Group related P0/P1 findings before
   editing and prefer fixing the root cause once over patching each comment
   independently — including when the two reviewers describe the same root cause
   from different angles.

   **A finding names a class, not a line.** This is the single highest-leverage
   habit in the loop, and skipping it is what makes a run take six passes instead
   of two. A reviewer cites the one site it happened to read; the same mistake is
   usually elsewhere too. Before you mark a finding fixed, search the repo for
   every other instance of that class and fix them in the same edit:

   - a rule stated in one file is usually restated in two or three others — grep a
     distinctive phrase from it, not just the file you were pointed at
   - a snippet with a bug (`echo` where it needed `exit 1`, a missing flag, an
     unbounded command) usually has siblings that were copied from it
   - a fact corrected in one place (an exit code, a condition, a command name)
     leaves every other statement of it stale, and the stale ones now *contradict*
     the fixed one — a worse state than before you started

   Measured on one real run: findings per pass went 13 → 7 → 11 → 7 → 6 → 8 → 6,
   and **most findings after pass 2 were drift introduced by the previous pass's
   fixes** — a rule updated at the cited site and left stale two files over. Rising
   or flat counts late in a loop usually mean fixes are being applied line-by-line.

   **Prefer a guard keyed on the condition over one keyed on named cases.** A check
   written as "suppress this when the phase came from *X*" silently re-breaks the
   moment someone adds state *Y*; the same check written as "suppress this unless
   the record actually won" covers *Y* and everything after it. When a finding says
   "you handled case X but not case Y", that is the tell — do not add Y to the list,
   replace the list with the property the cases share.

   After the edits, spend one command confirming the class is gone repo-wide
   (`grep -rn '<the stale phrasing>' .`) rather than re-reading the file you just
   changed. Quote that check in the pass summary.

2. Order by confidence, then priority: `BOTH` findings first (two independent
   reads agree), then single-source findings by priority. Agreement is a
   prioritization signal, not a license to skip verification, and it is *not* a
   substitute for the over-specification test — two reviewers can both ask you to
   build something neither the code nor the threat model needs.

3. Classify each merged finding as `FIX`, `FILE`, `DEFER`, `REJECT`, or `CUT/SIMPLIFY`
   using the rules in
   [references/disposition-rules.md](references/disposition-rules.md).
   `FIX` is the default only for P0/P1 introduced by the whole change since
   `DIFF_BASE` or leaving the brief unmet. `FILE` every verified P2/P3 and older
   P0/P1 outside the brief; never repair P2/P3 in this change, even alongside a
   P0/P1 or on the same lines. `REJECT` needs concrete counter-evidence;
   `DEFER` stops for a P0/P1 whose safe fix needs a product or architecture call.
   Keep the over-specification test for `CUT/SIMPLIFY`; an accepted suggestion
   is listed once in the report, not filed, unless judged a P0–P3 defect.

   Maintain `$REVIEW_DIR/follow-ups.md` with FILE findings for every later Claude
   review and consistency prompt. A listed follow-up is not a finding again
   unless rated P0/P1 with a reason. After repairs, recheck against the working
   tree: remove items a repair resolved from the next prompt's list and record
   them as resolved in the report. Codex cannot receive this list with `--base`;
   disposition repeats yourself rather than repairing them.

   **The other reviewer's silence is not counter-evidence.** The two reviewers
   have different visibility (codex is diff-scoped; the Claude reviewer reads the
   wider repo), so one missing what the other caught is expected. Rejecting a
   `CODEX`-only or `CLAUDE`-only finding still takes the same concrete evidence
   any rejection takes.

4. When the reviewers **directly contradict** each other — one asserts a defect,
   the other explicitly says that same code is correct — do not average them and
   do not default to the more alarming read. Go read the code yourself and decide
   with `file:line` evidence, recording which reviewer was right in
   `pass-NN.notes.md`. These are the highest-value moments in the loop: a
   contradiction means at least one confident reviewer is wrong about code you
   are about to ship.

5. After edits, run the narrowest useful verification you can find from repo
   guidance:
   - nearby tests for touched behavior
   - targeted lint/typecheck commands for touched files
   - project-specific verification from `CLAUDE.md`, `AGENTS.md`, repo docs, or
     existing scripts

   Do not launch the next review pass with known failing validation unless the
   failure is pre-existing and unrelated. If you cannot find a meaningful
   verifier, say that explicitly in the pass summary.

   If the diff is non-trivial and the repo has a standard cheap verification
   command, run it once before declaring the loop clean.

   Passing validation supports a fix, but it does not by itself prove that a
   rejected finding was false.

   **When the finding is that a behavior is untested — or when your fix adds or
   changes a test — a green suite is not evidence the fix landed.** Invert the
   code the test is supposed to pin, confirm the test FAILS, then revert. A test
   written in answer to "nothing catches this" is worthless if it also passes
   against the defect, and running it green proves only that it runs. This is the
   one validation step that separates a test that *pins* a behavior from one that
   merely *exercises* it.

   Mutate the **code**, never the test's expected value — flipping the oracle
   turns any assertion red, including one that never reaches the behavior at all,
   so it proves nothing. Check that the failure names the assertion you meant to
   pin, and run **one mutation per property** the test claims: reddening the first
   of two leaves the second untested while looking verified.

   **Protect the fix before you invert it.** Your fix is uncommitted at this point, so
   `git restore <file>` / `git checkout -- <file>` to undo the mutation restores the
   *pre-fix* version and discards the fix along with it. The green run happened before that
   revert and nothing re-runs after it, so a later source-only pass can still report
   `CLEAN` over a tree missing the fix. **Mutate in a scratch copy, or save a patch of the
   fix first — those two only.** A green re-run is not a third option: when the fix and its
   new test live in the same file, restoring that file removes both, and the pre-existing
   suite then passes precisely because the test that would have caught the loss is gone
   too. If you must verify by re-running, diff the restored tree against the saved fix
   rather than trusting the green.

   **Isolate the run if the code under test touches anything live.** A fix on a
   money, data-loss or infrastructure path may be validated by a test that drives a
   real database, service or balance, and the inverted build can perform the harmful
   operation before the assertion notices — the mutation is not a dry run. Disposable
   environment, non-destructive mutation, or say the red run could not be done safely.

   Keep the trigger narrow — a coverage finding, or a test you touched — not
   every fix. It is one edit, one targeted test run, one revert. It earns its
   cost exactly where reading cannot help: a mapping, an ordering, a clock or
   lock choice, whose absence changes no test outcome. **If the mutation changes
   nothing, you have not verified the fix — you have found a second finding.**

   **And it blocks `CLEAN`.** Neither reviewer executes the test, so the panel cannot
   see this and § 5's verdict would otherwise be computed from their silence: the loop
   would report `CLEAN` and offer to ship a test unable to detect the behavior it claims
   to pin. Repair it and observe both runs — red against the inverted code, green against
   the correct code — or report the pass as **not** clean and say which test is unpinned.
   A verdict the panel is structurally blind to is one you have to enforce yourself.

6. **When this pass repaired open P0/P1 findings, launch the next pass before
   you write the summary.** Go back to § 2 with `N+1`, start the reviewers, and
   only then write up what this pass did. With only FILE or rejected findings,
   go to § 4b and finish without launching a repair pass.

   Writing a report to the user is the most turn-ending act available, so putting it last
   in a loop iteration reliably ends the loop instead of advancing it. Measured on a real
   run of this skill: every boundary whose final act was a summary stalled and needed a
   human "continue"; every boundary whose final act was a tool call did not. An explicit
   don't-stop instruction was already in place for both stalls and prevented neither — the
   failure is sequencing, not resolve, so inverting the order removes the failure state
   rather than asking you to resist it.

   Two things fall out: the reviewers work for 10-15 minutes while you write, and the
   summary becomes a fact ("pass 3 is running, task X") rather than a promise. Name the
   running task in it — a turn that ends with a pass running and one that ends with a pass
   merely announced read identically otherwise.

   The exceptions are § 4's stop conditions and § 4a/§ 4b, where the loop is deliberately
   not continuing.

7. Print a brief disposition summary in chat:

   ```text
   PASS N ACTIONS
   Next pass: <launched, task/PID> | <not launched — why>
   Fixed:
   - [P1][BOTH] <what changed>
   Deferred:
   - [P1][CLAUDE] <decision needed; stops the loop>
   Filed: <n> (<ids or titles>; pending until finish)
   Rejected with evidence:
   - [P3][CODEX] <why it is disproven>
   Cut/simplified (over-specification):
   - <suggestion not built, or P0/P1 remedy simplified; what covers the case>
   Contradictions resolved:
   - <claim> — codex right / claude right, per <file:line>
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

Stop early and surface the issue if any of these happen:

- the same materially identical finding survives two genuine fix attempts —
  but **check the current tree before you count a repeat**. A reviewer that
  re-reads a file often re-raises a finding it already got fixed, and a second
  sighting is not evidence the fix failed. Quote the line that closes it and
  reject; do not re-fix something already fixed.
- a reviewer's output is ambiguous or empty twice in a row
- a reviewer times out (exit 124 or 137) twice in a row — the hang is the finding; stop and
  say so rather than starting a third pass that may sit for an hour
- both reviewers fail in the same pass (nothing reviewed the code)
- an introduced or brief-blocking P0/P1 remains plausible but fixing it would require a larger architectural
  rewrite or product decision
- validation fails and the cause is unclear
- max passes reached

Stop normal passes and run a **skeptical audit** (§ 4a) instead when the loop
stops converging:

- findings stay roughly constant or rise across passes, and each pass's findings
  are clearly *ripples of the previous pass's fixes* (a new mechanism you added
  last pass now has its own flagged edge cases) — a fractal tail, not progress
- you have made many fixes with **zero `REJECT` and zero `CUT`** — a sign you are
  implementing every hypothesis credulously
- findings are getting more peripheral / deeper into edge-case handling while the
  core has been clean for several passes
- **one reviewer has gone clean and stayed clean for two or more passes while the
  other keeps producing findings** — the panel's own convergence signal. The
  quiet reviewer is evidence the core is done and the loud one is mining the tail

More normal passes will not converge these; they grow the change. The audit is
the corrective.

**Two different causes produce that same rising-count symptom, and they need
opposite corrections — diagnose before you reach for the audit.** Read a sample of
the last pass's findings and ask what each one *is*:

- **New mechanism acquiring its own edge cases** (a check you added now needs its
  own error handling, a flag now needs a fallback) → over-specification. Run § 4a
  and cut.
- **The same rule stale in a file you didn't edit**, a snippet's sibling still
  carrying the bug you fixed, a fact corrected in one place and now contradicting
  its restatement elsewhere → not over-specification at all. That is line-by-line
  fixing, and the corrective is the class sweep in § 3.1, not cutting. Cutting here
  removes correct material and leaves the drift.

The tell is whether a finding is about something the previous pass *added* (audit)
or something the previous pass *failed to update* (sweep).

**Falling severity is not the same as done.** P1 counts dropping pass over pass
feels like convergence, and usually is — but both reviewers are re-reading the
same diff each round, so what falls can just as easily be their depth. A run that
ends on `br blocked --limit 50` and JSON quote-escaping has converged *on the
diff*; it has said nothing about whether the artifact still hangs together. That
is what § 4b is for, and it is why a clean pass alone does not finish the loop.

**Expect your own fixes to generate the next pass's findings.** A fix changes the
shape of nearby code, and the next pass sees the new shape for the first time —
so a late pass turning up defects *introduced by the previous pass's fixes* is
the loop working, not the loop failing. Two consequences: never treat the last
fix round as unreviewed-but-probably-fine, and when you are at the pass limit
with fixes applied since the last review, say so rather than reporting the run as
clean. Those fixes have not been reviewed by anyone.

### 4a. Skeptical audit (the inverted pass)

When § 4's convergence signals fire, run one inverted review instead of another
normal pass. Point a reviewer at the *opposite* question: not "what's wrong?" but
"what here is **not required for correctness** and could be cut, simplified, or
deferred?" A useful prompt names the load-bearing core to leave alone and asks
the reviewer to hunt over-specification aggressively, with, per item: what it is,
why it isn't strictly required (what already covers the case), and a
recommendation of CUT / SIMPLIFY / MARK-OPTIONAL.

**Run the audit on the Claude reviewer when it is available.** It reads the
whole repo rather than just the diff, so it can see what already covers a case —
which is exactly the judgment a cut decision needs. `codex review` takes no
custom prompt alongside `--base` (they are mutually exclusive), so an inverted
codex pass needs `codex exec -c model_reasoning_effort=high` instead. Use the
[audit prompt and external-mode commands](references/reviewer-panel.md#the-inverted-skeptical-audit-prompt).

Then **reconcile, don't obey** — accepting every cut is the same credulity in
reverse. Run the audit's recommendations through your own judgment and the
over-specification test, push back where a flagged mechanism is actually
load-bearing. Apply agreed cuts/simplifications only for introduced or
brief-blocking P0/P1 defects; FILE verified P2/P3, and list accepted suggestions
once without filing or repairing them. If a real product or
architecture trade-off rides on how aggressively to cut, ask the user (the
choice changes what the artifact *is*). Re-verify after the cuts that the core is
intact and no dangling references to removed mechanisms remain.

### 4b. The consistency pass (the artifact-level pass)

Every normal pass reviews `git diff <base>`. That frame can only see defects
*inside changed lines* — and a whole class of real defects lives in the
**relationships between** the things you changed, which no hunk contains:

- a summary table, README, or overview that still describes the behaviour you
  tightened three passes ago
- two call sites of the same helper that drifted apart (one hardened, one not)
- a rule in one file that forbids what a rule in another file requires
- an example, template, or schema that no longer matches the code it documents
- a claim in the docs (a flag, a path, a command) that no longer exists

These survive any number of diff passes precisely because each individual hunk is
correct. They also get *created* by a long loop: you tighten a behaviour in one
file per pass and never re-read the file that summarises it.

**Entry:** a healthy normal panel pass has no open introduced or brief-blocking
P0/P1 after disposition; P2/P3 and older P0/P1 outside the brief are FILE.

**Who runs it:** a reviewer that accepts a custom prompt. The Claude slot by default
— it opens files the diff does not show, which is what cross-file agreement needs. On
a `--reviewers codex` pinned run use `codex exec --sandbox read-only -c model_reasoning_effort=high` with the
same prompt (it takes one; `codex review --base` does not — and the sandbox flag
matters, since `codex exec` is a general coding agent that may try to *fix* a
contradiction and mutate the tree during the final check). If no available
reviewer can take a prompt, the pass cannot run: finish `CLEAN_DIFF_ONLY` and say
consistency was never checked — not `CLEAN_DEGRADED`, which is about a *panel*
reviewer being unavailable and has to name which one.

**Scope:** the changed files *plus any file that documents them* — a README or
overview that was never touched is exactly where this drift hides, so an
unchanged file contradicting a changed one is in scope and is a finding.

**Loop:** re-rate and disposition what it finds. Fix only introduced or
brief-blocking P0/P1 consistency defects, then **re-run both the panel and this
pass** on the new diff. FILE P2/P3 and older P0/P1 outside the brief; never
repair them here. Repeat until neither pass leaves an introduced or
brief-blocking P0/P1 open on the same tree. These re-runs count against
`MAX_PASSES`; if the limit is exhausted after repairs, finish
`ISSUES_FIXED_UNCONFIRMED` and offer more passes.

Verify before fixing and correct whichever side is wrong rather than updating
both to match. Keep the FILE list in later consistency prompts too.

**There is no "too small to need this."** A single-file change can still be
contradicted by an untouched README or overview — that is the incident this pass
exists for. The trigger is whether anything *documents* what you changed, not how
many files you touched. If you skip it anyway, the run is `CLEAN_DIFF_ONLY`, not
`CLEAN`.

The prompt, invocation, and output filenames are in
[references/reviewer-panel.md](references/reviewer-panel.md) § The consistency
pass prompt.

### 5. Finish

The loop is `CLEAN` only when, **on the same tree**, every panel reviewer ran
successfully and neither the panel nor the § 4b consistency pass leaves open a
P0/P1 defect introduced by the whole change since `DIFF_BASE` or leaving the
brief unmet. P2/P3 and older P0/P1 outside the brief are dispositioned FILE;
rejected findings do not hold the loop. Gates must also be clean. Fixing
something after either pass requires re-running both.

At the finish, file each finding dispositioned FILE that still holds in the repository with the work you accept, committed or not; for this loop that is the working tree at the finish, since the loop never commits. List each one a later fix removed in the report as resolved, not filed. Leave the tracker write uncommitted, as the loop leaves everything.

Use [disposition-rules.md § Filing follow-ups](references/disposition-rules.md#filing-follow-ups):
search open issues, dedupe only the same defect at equal or higher priority,
and retain all required evidence, source, rating, smallest fix and verification.
This finish step also applies when blocked or stopped at the pass cap. Tracker
writes are finish metadata, not repairs requiring another panel.

If the final pass was degraded — a
reviewer failed, timed out, or was never available — report `CLEAN_DEGRADED` and
name which reviewer never weighed in. Do not round that up to clean; the user is
deciding whether to ship on it.

Two ways a run gets reported clean when it is not, both worth checking by name:

- **Fixes applied after the last review.** If you hit the pass limit, fixed the
  findings, and stopped, the diff you are shipping is one nobody reviewed. That
  is `ISSUES_FIXED_UNCONFIRMED`, not `CLEAN` — say which fixes are unreviewed and
  offer a confirmation pass.
- **Consistency pass never run** — you skipped it, or no reviewer could take a
  prompt. Diff-clean is not artifact-clean. Report `CLEAN_DIFF_ONLY` and name what
  it means: the changed lines are clean, and nothing checked whether the files
  still agree with each other.

When more than one status fits, report the **first** that applies:
`BLOCKED` → `ISSUES_REMAIN` → `ISSUES_FIXED_UNCONFIRMED` → `CLEAN_DEGRADED` →
`CLEAN_DIFF_ONLY` → `CLEAN`. A degraded panel that also never ran § 4b is
`CLEAN_DEGRADED`, and the report's consistency line carries the rest.

Report:

```text
MULTI-REVIEWER LOOP COMPLETE
Status: CLEAN | CLEAN_DIFF_ONLY | CLEAN_DEGRADED | ISSUES_FIXED_UNCONFIRMED | ISSUES_REMAIN | BLOCKED
Panel: codex (<ok|failed|not available>), claude/<model> (<ok|failed|not available>)
Claude model: <resolved model> (<ladder default | user pin | fell back at pass N from <model>>)
Passes run: N/MAX
Base: <DIFF_BASE>
Review dir: <REVIEW_DIR>
Fixed: P0=W P1=X
Filed: <n> (<ids or titles>)
Resolved follow-ups: <count or none>
Agreement: both=A codex-only=B claude-only=C
Deferred: <count or none>
Rejected with evidence: <count or none>
Cut/simplified (over-specification): <count or none>
Contradictions resolved: <count or none>
Remaining: <count or none>
Validation run: <short summary>
Consistency pass (§ 4b): <ran, N findings | not run — why>
Fixes since last review: <none | N, unreviewed>
```

Also provide:
- the latest pass log paths, per reviewer
- the `summary.md` path
- a short list of any remaining findings, each tagged with its source reviewer
- any deferred P0/P1 items, filed follow-ups and accepted suggestions (not filed)
- any rejected items with the evidence used
- any cut/simplified items with the over-specification rationale
- any reviewer contradictions and how you resolved them

Keep a copy of the latest pass under stable names:

```bash
cp "$REVIEW_DIR/pass-${PASS_ID}.codex.txt" "$REVIEW_DIR/review.codex.txt" 2>/dev/null || true
cp "$REVIEW_DIR/pass-${PASS_ID}.claude.txt" "$REVIEW_DIR/review.claude.txt" 2>/dev/null || true
cp "$REVIEW_DIR/pass-${PASS_ID}.merged.md" "$REVIEW_DIR/review.merged.md" 2>/dev/null || true
```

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
- A) Retry the failed reviewer (fix auth / rerun) before deciding
- B) Accept the single-reviewer result and ship
- C) Stop here

## Proactive suggestion

Suggest this skill after a substantial implementation, after a single review
found issues, or right before opening a PR or shipping.

Suggested phrasing (adapt the invocation syntax to your environment):
"Want me to run the multi-reviewer-loop — codex and a Claude reviewer in
parallel — fix introduced or brief-blocking P0/P1, file follow-ups, and check
consistency before finishing?"

## Guardrails

- Every finding ends as fixed (introduced or brief-blocking P0/P1 only), FILE,
  deferred for a P0/P1 decision, or disproven; accepted suggestions are reported once. You may delegate the EDITING (§ 3a) — that is not report-only — but the
  adjudication stays yours.
- Run the reviewers independently and in parallel. Never show one reviewer the
  other's findings or raw output — correlated reviewers are one
  reviewer. The only exception is the orchestrator's already-adjudicated FILE
  follow-up list from completed earlier passes, supplied to later prompted
  reviews and the consistency pass after both earlier reviewers finished.
- Keep chat concise; the logs hold the full reviewer output.
- Never commit, ship, stash, or reset automatically.
- Never edit unrelated files just because they are in the working tree.
- FILE verified P2/P3 and older P0/P1 outside the brief. For an introduced or
  brief-blocking P0/P1 you do not fix, defer it explicitly or cite counter-evidence. The other reviewer's silence is not evidence.
- Never report a degraded pass as clean, and never silently drop a reviewer that
  failed — say which one and why.
- If a reviewer's auth or CLI errors out, surface the exact problem. Continue
  degraded if the other reviewer is healthy; stop if both are down.
