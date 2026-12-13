# Combined fast-lane prompts

Use [fastlane's task and review templates](../../fastlane/references/prompts.md) as the source.
Everything there applies, including the task's test suspension, exact P0–P3 lines, PRODUCT/TEST
format, spec-only variants and delta-only re-review with earlier findings and listed follow-ups.
Tokens are measured, never limited; add no token cap, checkpoint or reading restriction.

## Task (`PKT/task.md`)

Copy fastlane's task template, changing only these combined-session details:

- Use PKT paths instead of `iN/` paths.
- Add an `## Owner decisions` section, empty at first. Each owner decision the assistant relays to
  the session goes there too, in the owner's words and dated, for example
  `- 2026-12-05, owner: "<words>"`.
- Prepend: "You are one session doing this whole bounded packet: plan, code, build and write
  the handoff. There is no separate manager or implementer. Work in <worktree> and <PKT>; read
  AGENTS.md. A script commits. You launch reviews and start judging when the required readers answer."
- Keep its constraints, including running every task-required check in full while other tests
  are suspended. Add "Launch models only through cfastlane's reviewer launcher;
  don't start other agents or models."
- Add: "Do all the work this task asks before you stop. End early only for a named obstacle:
  evidence that a requirement cannot be met as written, one specific step with what you tried and
  why each attempt failed, a run or decision reserved for the assistant or the owner, a pending
  review once independent work is finished, or the turn's time limit. Work that merely remains is
  not an obstacle. Review only a complete candidate. Write a partial handoff naming the obstacle. Send contradictions
  within the packet brief to the assistant. Apply the baseline and preexisting-observation rules."
  If the task has its own stop
  condition, write it as one of these obstacles, never as "if X cannot be finished".
- Before Handoff add: "Once the candidate is complete, review it unless the tests-back no-change
  handoff in cfastlane's close-out step applies:
  Read <absolute cfastlane skill path>/SKILL.md for review and wait rules,
  and <absolute fastlane skill path>/references/prompts.md for the exact fixed review template.
  Before each review put the current candidate's required check commands and exits in the handoff.
  Refresh checks a repair can affect before re-review.
  Make the diff with fastlane's make-diff.sh. Fill that template without rewording reviewer
  instructions or P0–P3 lines. On the packet's first round run cfastlane's review.sh PKT
  (it runs the grok and neon probes). Continue authorized independent work after launch. Never
  poll for a reader, judge or bot in a development turn. Judge every finding under fastlane's
  round caps. Count three for product code and two each for
  test tooling and tests-back. Each separately committed stage and each failed-live-test repair
  starts at one. Follow fastlane's cap exceptions and disposition. Repair eligible P0/P1 and re-review
  the delta, retaining earlier findings and follow-ups. For each later launch, including the first
  round of a new stage or a seat retry, use review.sh PKT --out <fresh-output> --tag <fresh-tag>
  [SEAT...]. Keep active readers' directories in place. Start judging when the current launch's
  required seats answer. Read grok and neon when they answer and before the next launch or final
  handoff. Rewrite the round's judgement if a late extra reports a P0/P1. Read grok-missing and
  neon-missing in the current output. Put suspended test-only findings in deferred-tests.md and P2/P3 in
  followups.md. Use fastlane's fixed entry format for all follow-ups.
  Never lower a reviewer's P0/P1 yourself: end the turn with the proposed lowering and its
  file:line evidence for the assistant, who may settle it or take it to the owner. Take owner calls
  before leaving a raised P0/P1 open outside the cap rule. Finish independent work, look ahead for other owner decisions, and batch the calls with
  a recommendation and evidence for each. Read <PKT>/notes.md if present before each review round,
  each repair and the handoff. If a review is pending when independent work runs out, record it
  and return control. The assistant waits outside the development turn and resumes the same
  session when the required seats end. If only extras are pending, resume when those seats end."
- Append to Handoff: "Write <PKT>/commit-subject.txt (one line) and <PKT>/commit-body.txt.
  Include the final review and judgement paths, missing seats and any owner call. Leave the
  worktree uncommitted. If partial, name the obstacle and one precise remaining goal. For a
  pending review, write a Review pending line with the output folder, unit names, exit paths and
  snapshot id so the same session collects those readers without launching duplicates.
  When the round cap leaves one or more P0/P1 open, end with
  `HANDOFF: complete, N P0/P1 left open at the round cap`, where N is the number of `[cap]` entries
  you wrote to `followups.md` for that cap. Use `HANDOFF: complete` for other complete handoffs
  and `HANDOFF: partial` for partial handoffs."

After the live test passes, lift the task's test ban exactly as fastlane requires and use
`FASTLANE_TESTS=on` for every tests-back resume. Use the no-change handoff in cfastlane's close-out
step if the completed tests-back stage matches the last accepted commit.

## Resume note

```markdown
<Why the last turn ended, in one sentence.> The task and its rules still stand with the corrections
named here. Re-read <PKT>/task.md and any corrected packet files.

<The owner's decision on the session's call, the live failure, or the remaining goal.>
<Any rating the assistant overrules: the finding, the session's rating, the assistant's rating and
why, with file:line evidence for a lowered P0/P1. Apply it as given.>
<Next step.> Continue in the same session; reuse what you already learned.
For a pending review, collect the recorded readers before launching a new round. For a complete
candidate, launch reviewers and continue independent work under the task's pending-review
rules. Judge, repair and re-review under fastlane's round caps
unless the tests-back no-change handoff applies. Keep the count in the same stage. Follow the task's rules for
notes, named checks and batching owner calls. Stop early only for a named obstacle.
Do not reword the fixed review brief.
```

When the last turn ended partial with no named obstacle, say so in the first sentence, list the
remaining work in order and resume; that needs no owner decision. When it named one, follow the
table in SKILL.md's "Stopping early" before writing the note, even if the build also failed. What
the table sends to the owner gets the owner's result or decision first, and the note carries it;
what it reserves for the assistant, the assistant does first, and the note carries that result.

An owner decision the note relays is also added, in the owner's words and dated, to the task's
`## Owner decisions` section before the resume; the note says it was added.

A review repair names only verified P0/P1 within the cap rule or a cheap, in-scope fix allowed by
[fastlane's same-user tampering rule](../../fastlane/SKILL.md#the-loop). Suspended test-only findings stay deferred.
When a repair note passes on a suggested cause or fix, use this form instead of bare advice. `[Source] suggests [cause or fix]. Check it against [specific code path or existing result] before relying on it. If contradicted, cite the evidence in the handoff and pursue the required outcome within scope.`
The session judges first; the assistant reads each round's `judgement.md` and overrules a
rating only through this note, with file:line evidence to lower a P0/P1. A P0/P1 lowering the
session proposes with file:line evidence may be settled the same way, without the owner; the
assistant then tells the owner in one line each time.

## Review brief (`PKT/review-brief.md`)

Copy fastlane's review brief verbatim, substituting PKT paths for `iN/` paths. The only additions:

- Under Read, give the paths to `PKT/task.md`, `PKT/handoff.md` and any packet plan or claim
  the task required. Review the uncommitted candidate; do not require a commit or a live receipt.
- On the fixed diff line, give the full patch's path and SHA-256 from `make-diff.sh` against
  `PKT/base`. Pass `--diff DIFF_FILE` before the seats if the patch is named differently from
  `PKT/diff.patch`. `review.sh` verifies the brief's patch against the candidate and records the
  launch. `close.py check` and `close.py commit` compare against that record. For a re-review,
  run `review.sh PKT --out OUT --tag TAG --prepare-delta` with the same `--diff` choice as the
  launch. Put its printed path on the template's delta line. The launcher builds the delta
  from the previous saved patch and the candidate, and checks that the brief names that file.
- The session receives and judges the report, following the owner-call guards above.

Keep fastlane's Report section and severity lines unchanged. For re-review, retain its earlier
findings, delta and listed-follow-ups entries. Use its spec-only variants when applicable.
