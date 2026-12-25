---
name: pr-with-codex-bot-review
description: >-
  Open, review and land a GitHub pull request using the project's gate, required
  CI and review on the exact tip. Load the merge companion for landing.
argument-hint: "[pr-number-or-branch]"
allowed-tools:
  - Bash
  - Read
  - Edit
  - Write
  - Grep
  - Skill
---

# GitHub pull requests

Follow the owner's posting permissions and the project's gate and review requirements.
The GitHub review bot is disabled. Report unexpected activity to the supervisor with the
PR link and read any findings. Review-bot activity alone has no effect on merge admission.

## Workflow

### 1. Local gates before push

The point of running local gates is to fail fast before CI burns minutes. Run the
repository's own gate as named in its `AGENTS.md`. For example, this skills repository
names `./check.sh` as its gate.

When reproducing a CI job, use its exact commands and flags from the workflow file
(`.github/workflows/`). Use any stub-backend feature flag the job sets, since omitting it
can cause tests that exercise mocked backends to fail. If a linter failure appears only
with extra flags, confirm it against CI's flags before changing the code.

### 2. Review the exact diff and public text

Mandatory high-effort `sol` pre-post review applies to external, third-party, and
public-release repositories (all public repositories default here unless explicitly
confirmed internal-only, and any public repository publishing releases, downloads,
container images, or install scripts always requires review). Private or explicitly
confirmed internal-only repositories without external users or published artifacts land
on local gates and CI without pre-post `sol` review, except security-sensitive changes
(`.github/workflows/**`, permissions, secrets, signing/attestations, or install scripts),
which always receive one review pass (hard-capped at two, P0 exception) regardless of
diff size or repository visibility.

Where pre-post review applies, hard-cap the loop at **2 passes** (P0 exception only):
- **Pass 1:** Have `sol` review the exact diff or public text at high effort. Verify
  findings against the code, rate each P0–P3, fix real P0/P1 defects, and file P2/P3 or
  out-of-brief findings in the project tracker.
- **Pass 2 (only after a substantive Pass 1 fix):** Have `sol` verify only Pass 1's fix
  diff and updated public text, with no new scope hunt. If Pass 2 finds a real P1 in
  Pass 1's fix, fix it, re-run the project gate, and stop without starting a third pass.
  Stop after Pass 2 unless a genuine P0 regression appears.

For published tools and production releases, finish the maintenance run before opening
the PR. For owner code in development without outside users, it may follow landing. An
upstream contribution needs the scoped review of our diff and text. An unfixed P0 holds
landing.

An additional local review is optional. The following procedure prepares the review context
and runs a bounded Claude review when it is useful for the size or risk of the change.

Resolve `$CLAUDE_MODEL` with the ladder probe in
[Local pre-review](references/pre-review.md#resolving-the-claude-reviewers-model), and bound the call below the same way the
probe is bounded. An unreachable model does not return an error you can check — it does
not return at all, which is why the call below carries a `timeout`. With that bound in
place the failure is survivable but expensive: 25 minutes of wall clock before
`CLAUDE_RC` reports 124, on an *optional* step. The 90-second probe buys those minutes
back; it is not what makes the failure detectable.

**Treat the probe, the invocation and the unwrap as one optional operation**, because
this reviewer is optional and the rest of the skill must survive without it. The
canonical probe block carries **two** `exit 1`s — a missing GNU `timeout`, and a failed
`mktemp` for its scratch file — and either would abort the ship before any skip logic
here is reached. Run the probe in a subshell and treat any non-zero exit as "no model",
rather than gating on the one precondition you thought of: a full or unwritable
`TMPDIR` stops a PR just as thoroughly as a missing convenience binary, and neither is
a reason to. The panel skills can afford that `exit 1` — the panel
is their whole job. Here it would stop a PR over a missing convenience binary, which
is worse than opening it with the box unticked.

Find the default branch and make a private output directory before preparing the mode:

```bash
BASE=$(gh repo view --json defaultBranchRef -q .defaultBranchRef.name)
RD=$(mktemp -d "/tmp/pr-review-$(basename "$(git rev-parse --show-toplevel)")-XXXXXX")
```

Set `DIFF_BASE` to `origin/<default-branch>` for a regular clone. On a fork clone, resolve
and fetch the actual base as described in
[Fork bases](references/pre-review.md#fork-bases) and set
`DIFF_BASE` to that ref. Use the same resolved ref for the mode, trusted rules and diff.
Set `FASTLANE_REVIEW_MODE=external` in the shell running mode setup when reviewing someone else's PR or patch.
Automatic detection is a fallback.
Set `REVIEW_DIR` to `RD`, then run
[Preparing review mode](references/pre-review.md#preparing-review-mode)
with this skill’s `scripts/review-mode.py`. If external rules preparation fails, report the optional
review unrun and leave its box unticked.

Put the probe in a file and run it as a child, so its `exit 1`s end the child and not
your shell — and make the child print **only the model** on stdout:

```bash
# probe.sh:
#   { <the probe block from references/pre-review.md> ; } >&2
#   printf '%s' "$CLAUDE_MODEL"
CLAUDE_MODEL=$(env REVIEW_MODE="$REVIEW_MODE" bash probe.sh) || CLAUDE_MODEL=""
```

**The `>&2` is the load-bearing part.** Every progress line in that block is a plain
`echo`, i.e. stdout, so without it the command substitution captures the diagnostics
*as the model name*. Both failure modes are silent: on a successful fallback down a
named ladder such as `CLAUDE_REVIEWER_MODELS='fable opus'`
`--model` receives `"claude reviewer: 'fable' did not answer (exit 124)⏎claude
reviewer: using opus⏎opus"` and the call dies in argument parsing; on an exhausted
ladder the block still exits 0 and still prints `no ladder candidate answered — …`,
so `CLAUDE_MODEL` is **non-empty**, the skip below never fires, and the ship proceeds
believing it has a model. That would make the whole `_skip`/`CLAUDE_RC=127` mechanism
below dead code.

Redirecting the *substitution* instead (`CLAUDE_MODEL=$(bash probe.sh 2>/dev/null)`)
does not help and is a different bug: it discards stderr, which is empty, while the
stdout it needs to suppress flows straight into the variable.

If no ladder candidate answers, likewise skip and say so. No reachable model here means
no pre-review happened — a thing to report, not to work around.

After preparing the mode and probing, write the prompt and run the pre-review:

```bash
cat >"$RD/prompt.txt" <<EOF
Review the changes on this branch against ${DIFF_BASE}, as a pre-PR review.

Scope: \`git diff ${DIFF_BASE}\` plus untracked source files from
\`git status --short\` (they are not in the diff). Read CLAUDE.md / AGENTS.md and
the surrounding code when a finding depends on them.

Report real defects in the changed code: correctness, security, data loss,
concurrency, error handling, missing tests for changed behavior, and violations
of this repo's documented conventions. Before asserting any claim about behavior
in code the diff does not show, read that code and cite file:line; if you cannot
verify it, mark it a QUESTION, not a finding. One finding per line starting with
[P0]/[P1]/[P2]/[P3], then file:line, then the claim, then indented detail. Do not
propose mechanism no correctness/security/data-loss requirement needs. Do not
modify any file. Output exactly "No findings." if clean.

- P0: data or money loss, a secret exposed, a security hole, a crash or corruption of core function, or the
  deliverable fundamentally fails the brief.
- P1: should block acceptance: wrong behaviour in a supported case, a requirement of the brief not met, a test
  or gate that cannot fail or fails for the wrong reason, or a requirement the change makes false or
  contradictory (an implementation that follows the text would behave wrongly, or two requirements cannot both
  hold). Any defect that can lose or misdirect money, expose a secret or corrupt data on a reachable
  path is at least P1.
- P2: a real defect that does not block, such as an edge case beyond the brief, a missing test the brief does
  not require, or a statement that is wrong in a way that matters.
- P3: changes neither what the software does, what the specifications require, nor whether a check can catch a
  defect.

Verify before you claim; what you could not verify is a question, not a finding. A follow-up the brief already
lists is not a finding again unless you rate it P0 or P1; say why.
EOF
if [ -n "$REVIEW_CONTEXT" ]; then printf '\n%s\n' "$REVIEW_CONTEXT" >>"$RD/prompt.txt"; fi

# Validate, do not merely locate — the same rule the probe follows. A busybox `timeout`
# ahead of GNU `gtimeout` is non-empty here, so the `elif` below would blame an
# exhausted ladder for what is actually a missing dependency: the one misdiagnosis this
# ordering exists to prevent.
TO=""
for _c in timeout gtimeout; do
  if command -v "$_c" >/dev/null 2>&1 && "$_c" --kill-after=1s 1s true >/dev/null 2>&1; then
    TO=$(command -v "$_c"); break
  fi
done
# `if`, not `[ ... ] && _skip=...`: that form returns 1 whenever the condition is
# false, and this repo has already shipped one `set -e` abort from exactly that shape
# (install.sh --uninstall, #37). It is harmless mid-script and lethal as a function's
# last statement, so do not write the fragile version and rely on its position.
# `elif`, not two independent `if`s: with no `timeout` the probe never ran, so BOTH
# conditions are true and a second unconditional assignment would overwrite the real
# reason with "no model answered". That reason is the only signal the operator gets
# about why the pre-review box is unticked.
_skip=""
if [ -z "$TO" ]; then
  _skip="no GNU timeout (nor gtimeout) to bound the reviewer"
elif [ -z "${CLAUDE_MODEL:-}" ]; then
  _skip="no ladder candidate answered"
fi
if [ -n "$_skip" ]; then
  echo "skipping the optional local pre-review: $_skip"
  CLAUDE_RC=127          # not 0 — a skipped review must never read as a clean one
else
  # `|| CLAUDE_RC=$?`, never a bare `; CLAUDE_RC=$?`. The timeout wrapper is what makes
  # 124/137 reachable, and under `set -e` the bare form ends the shell before the
  # status is captured — leaving the "check both exit codes" rule below unreachable for
  # the exact failure the wrapper was added to catch.
  CLAUDE_RC=0
  "$TO" --kill-after=60 1500 \
    env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m claude -p "$(cat "$RD/prompt.txt")" \
    --model "$CLAUDE_MODEL" --effort high --output-format json \
    --tools "Bash,Read,Glob,Grep" --allowedTools "Bash,Read,Glob,Grep" \
    --disallowedTools "Edit,Write,NotebookEdit" \
    "${CLAUDE_REVIEW_FLAGS[@]+"${CLAUDE_REVIEW_FLAGS[@]}"}" \
    </dev/null >"$RD/claude.json" 2>"$RD/claude.stderr" || CLAUDE_RC=$?
fi

# Inside the same guard: on the skip path no JSON exists, and the INPUT redirect fails
# before jq runs — which under `set -e` aborts the ship on the branch that was meant to
# continue without a pre-review.
JQ_RC=127
if [ "$CLAUDE_RC" -eq 0 ]; then
  # `if`, same reason: jq's non-zero exit IS the documented `is_error` case, so a bare
  # capture would abort here instead of reaching the check below.
  if jq -er 'if .is_error then error(.result // "reviewer returned is_error")
             else (.result // empty) end' \
       <"$RD/claude.json" >"$RD/claude.txt"; then
    JQ_RC=0
  else
    JQ_RC=$?
  fi
fi
```

**Check both exit codes before believing the output.** `CLAUDE_RC != 0` or
`JQ_RC != 0` means the review never ran — auth, rate limit (429), overload
(529), or an unreachable model — and `$RD/claude.txt` is **not usable either way**, but
it differs by branch and existence alone will not tell them apart. When `CLAUDE_RC` is
non-zero the file is missing (`jq` never ran). When `JQ_RC` is non-zero it exists and
is **empty**: the shell creates and truncates it before `jq` starts, and `jq -er` then
aborts via `error()` having written nothing — which is every `is_error` case, i.e. rate
limit, overload and exhausted model, the failures this whole section is about. So
branch on the two status variables, and use `[ -s ... ]` rather than `[ -e ... ]` if
you must ask the filesystem. Either test aborts the ship step under `set -e` when
written bare, exactly as `cat` would; put it in an `if`. Do not pipe this straight
into `tee` and read the file: a failed reviewer and a clean reviewer both leave
you with no findings on stdout, and the difference is the whole point. The clean
signal is exit 0 plus exactly `No findings.`; empty output with exit 0 is
ambiguous, not clean.

Record only reviews that ran. A skipped optional review leaves any required
section 2 review of the exact diff and public text in place.

The block is bounded even though it runs in the foreground. "You would notice a hang"
is not a mechanism — an unreachable model is indistinguishable from a slow review
while you watch it, and the measured behaviour is that it does not exit on its own.

Every reviewer invocation *this skill and the panel skills own* is bounded for the same
reason.

### 3. Push and open the PR

Get the required posting authorization. Include the change summary, any relevant lineage
and trade-offs, the gate command and observed exit status, and the review performed.
List follow-ups with severity, evidence, and a way to verify the defect. Use a body file
with `gh pr create --body-file` to preserve the reviewed text.

### 4. Check required CI

`gh pr checks <N> --required` shows GitHub's required checks. Diagnose failures against the
gated candidate commit. For CI that exceeds the blocking budget, use the capped watcher below.

### 5. Watch pending CI

Use a clean checkout pinned to the gated candidate commit (the reviewed commit, or the
fixed tip after a final Pass 2 P1 fix). Keep its HEAD in place through the watch and do
independent work in another worktree. From the pinned checkout, start one capped watch
for the PR.

```bash
FASTLANE_CWD="$PWD" "$FASTLANE_SCRIPTS/launch-unit.sh" --kind other "$WATCH_UNIT" "$WATCH_OUT" -- \
  "$SKILL_DIR/scripts/pr-watch" "$PR" --repo "$REPO" --tip "$CANDIDATE_TIP"
```

If launch fails, report its exit and diagnostic before recording a pending watch. The
launcher checks the checkout and Nix store filesystems against `FASTLANE_MIN_FREE_GB`
(45 GiB by default). After successful submission, use `wait.sh` to collect the unit's exit within the watcher
deadline. The watcher polls when required CI is pending and exits on admission, a failure,
an unresolved human thread, a moved head, or the deadline. Restart for a new candidate tip.
When the watch finishes, it makes one bounded advisory lookup for disabled review bot
activity. The result has no effect on admission.

### 6. Address review findings

Read the conversation, reviews and line comments for the PR. Check findings against the
reviewed code and reply or resolve human threads after addressing them. Where section 2
requires review, have `sol` review the exact proposed replies before posting, and re-run
the project gate and applicable review (within section 2's 2-pass cap, P0 exception) on
any updated tip before landing. For internal-only repositories exempt under section 2,
re-run the project gate and CI on the updated tip without pre-post `sol` review.

### 7. Check merge admission

Run the gate on the clean checkout after the project's gate and any review required by
section 2 pass on the same commit (or after a final Pass 2 P1 fix passes the project gate).
Pin `--tip` to that gated candidate commit.

```bash
"$SKILL_DIR/scripts/bot-gate" "$PR" --repo "$REPO" --tip "$CANDIDATE_TIP" --json
```

Exit 0 prints `ADMITTED` with the full tip, repository, PR number, base, required checks
and human thread count. Exit 1 means admission is blocked, 2 means invalid usage, 3 means
admission could not be established, 5 means required CI failed, and 8 means required CI
is pending or the CI watch reached its deadline. If GitHub reports a blocked or unknown merge
state with no pending check listed, inspect the PR's requirements. A required check may
be missing from the rollup.

The script reports a review, conversation comment or inline comment from the disabled
bot created on or after December 19, 2026 UTC on stderr. It includes the PR link to report
and asks you to read any findings. If the advisory lookup fails, inspect the PR directly.

### 8. Land and confirm

Load the exact [merge companion](../pr-with-codex-bot-review-merge/SKILL.md) for the final
check, pinned merge request and landing confirmation. Companion unavailable: stop and
locate the installed skill. If the project has its own landing procedure, follow it with
the same admitted commit and admission requirements.

### 8a. Report the merge

Include the project gate command and exit status, the admission verdict and tip from
the saved JSON, and the confirmation result. Report unexpected bot activity separately
with the PR link and file any remaining follow-ups under the project's tracker rules.
