## Filing follow-ups

Keep the accepted FILE list across passes and supply it to prompted reviewers
under "Follow-ups (filed when the work ends; do not fix, do not report again)".
A listed follow-up is not a finding again unless rated P0/P1 with a reason.
Recheck before each next brief or prompted pass and at the workflow's finish;
keep only follow-ups that still hold in the repository with the accepted work.
The owning skill specifies the reference state. Report items a later repair removed as
resolved, not filed.

First search open issues. File one issue per distinct defect: only the same
defect already covered by an open issue of equal or higher priority becomes a
comment on that issue. Sharing a requirement or code path is not enough. Two
distinct P3s are two beads.

Each filed item carries what is wrong, file:line evidence at the commit where it
was seen (identify uncommitted evidence too), the Reviewers that raised it, its
severity and a one-line reason it is not higher, the smallest fix and how to
verify it, and its source task, Run Directory or PR.

| Kind | Priority | Type | Label | Link |
|---|---|---|---|---|
| P2 | 2 | `task` | `review-followup` | `related` to source bead |
| P3 | 3 | `task` | `review-nit` | `related` to source bead |
| Older P0/P1 outside the brief | 0 or 1, its own | `task` | `review-preexisting` | `related` to source bead |

For beads writes, load [`beads-jsonl-path`](../../beads-jsonl-path/SKILL.md),
resolve and check the JSONL before writing, review every write and flush through
that companion. Drains skip `review-nit` unless the owner asks
(`br ready --exclude-label review-nit`); a delegated drain also excludes
`review-followup` until the owner names it. No drain excludes `review-preexisting`.
Without beads use the repository's tracker; without any tracker, put the list in
the report or PR body. Do not create a tracker for this purpose.
