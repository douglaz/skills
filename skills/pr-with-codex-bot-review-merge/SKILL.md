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

# Merge and confirm landing

## Normal merge

Use the project's approved merge method. The script below handles squash landing for
workflows that use it. It requires the clean checkout, green required CI, resolved
human review threads, and the project gate plus any review required by section 2 of
the owning skill on the same commit—or, when Pass 2 found a real P1 in Pass 1's fix,
the fixed tip after the project gate passes without a third review pass.

Use `scripts/gate-and-merge` beside `scripts/bot-gate` in the installed
`pr-with-codex-bot-review` skill. Pass the intended repository, PR number and full
admitted tip (the reviewed tip, or the gated tip after a final Pass 2 P1 fix). Save
stdout outside the checkout as evidence and record the exit status.

```bash
/path/to/pr-with-codex-bot-review/scripts/gate-and-merge owner/repo 42 0123456789abcdef0123456789abcdef01234567 > /path/outside/checkout/gate.json
```

The script verifies the local tip and checks admission again. It verifies base ancestry,
checks for retargeting and pins the forge merge request to that admitted head. Exit 0 means
GitHub accepted the request. If admission or GitHub refuses, investigate the reported
reason and retry after the applicable requirements pass. For unexpected review bot activity,
report the PR link to the supervisor and read any findings.

## Confirm landing and reset

From the checkout to reset, use the same repository, PR number and admitted tip as
the merge request. Keep the saved JSON for the
[merge report](../pr-with-codex-bot-review/SKILL.md#8a-report-the-merge).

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
tree equals the admitted tip. The fetched base can include later commits. The script checks the
worktree again after waiting, including untracked files and submodules. It creates a missing local
base at the fetched commit or checks out the existing base and fast-forwards it. Git refuses a
divergent fast-forward, an occupied branch on checkout or an overwrite of an ignored file.
The script refreshes initialized submodules individually with Git's ignored-file protection. If
Git refuses a submodule checkout, the base may already have advanced. Preserve the files Git names
and complete the guarded submodule refresh shown below before retrying. Only a clean checkout at
the fetched commit proceeds to the health command.

For a same-name fork PR, the local base may be the feature branch itself. The script lists the
local-only commits and prints a manual reset command if the local branch is still exactly the
admitted tip. Use that command only after confirming all of the following in the checkout to reset.

- `$BASE` is the PR's target branch and `$TARGET` is the freshly fetched target from the receiving
  repository. The squash commit is on `$TARGET` and its tree matches `$TIP`, the full admitted tip.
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
command's exit status. Report the pending Follow-ups from the PR body and complete
filing after the base is repaired and the post-merge gate passes.

## File Follow-ups after the post-merge gate

File each item in the PR body's Follow-ups that still holds at the merged base, the commit the metadata PR's branch starts from; name each one that no longer holds there as resolved in the merge report, not filed.

1. Read the source PR's body and retain its URL. After the successful post-merge
   gate, record the freshly fetched base commit and create a fresh metadata
   branch from that commit **before any tracker writes or commits**. Never
   commit or push directly to the local base: a local-only base commit would
   make the next safe reset refuse.
2. Apply [the filing procedure](../pr-with-codex-bot-review/references/filing.md#filing-follow-ups).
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
