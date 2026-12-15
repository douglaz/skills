# Combined fast-lane prompts

Use [fastlane's task and review templates](../../fastlane/references/prompts.md) as the source.
Everything there applies, including the task's test suspension, exact P0–P3 lines, PRODUCT/TEST
format, spec-only variants and delta-only re-review with earlier findings and listed follow-ups.
Tokens are measured, never limited; add no token cap, checkpoint or reading restriction.

## Task (`PKT/task.md`)

Copy fastlane's task template, changing only these combined-session details. Point to
[cfastlane's Session rules](../SKILL.md#session-rules) for shared procedure.

- Use PKT paths instead of `iN/` paths.
- Add an `## Owner decisions` section, empty at first. Each owner decision the assistant relays to
  the session goes there too, in the owner's words and dated, for example
  `- 2026-12-05, owner: "<words>"`.
- Prepend: "You are one session doing this whole bounded packet: plan, code, build and write
  the handoff. There is no separate manager or implementer. Work in <worktree> and <PKT>. A script
  commits. Follow the Session rules in <absolute cfastlane skill path>/SKILL.md."
- Keep the task template's constraints. Name any packet-specific limits and checks.
- Put any task-specific stop condition in terms of a named obstacle under Session rules.
- Replace the task template's stopping and owner-call instructions in Handoff with "Follow
  Session rules for the handoff." Add "Write <PKT>/commit-subject.txt (one line) and
  <PKT>/commit-body.txt."

After the live test passes, follow [cfastlane's close-out step](../SKILL.md#the-loop-fastlanes-order)
for the test ban, tests-back resumes and the no-change handoff.

## Resume note

```markdown
<Why the last turn ended, in one sentence.> The task and its rules still stand with the corrections
named here. Re-read <PKT>/task.md and any corrected packet files.

<The owner's decision on the session's call, the live failure, or the remaining goal.>
<Any rating the assistant overrules, in the form specified in cfastlane's Judgement and owner
calls rules. Include the session's previous rating.>
<Next step.> Continue in the same session; reuse what you already learned.
Follow cfastlane's Session rules for the next step.
```

Follow [Stopping early](../SKILL.md#stopping-early) before writing the note, even if the build also
failed. Lead with the reason for the partial handoff, and list the remaining work in order if it
named no obstacle. Carry any result or decision the table requires in the note.

An owner decision the note relays is also added, in the owner's words and dated, to the task's
`## Owner decisions` section before the resume; the note says it was added.

A review repair names only verified P0/P1 within the cap rule or a cheap, in-scope fix allowed by
[fastlane's same-user tampering rule](../../fastlane/SKILL.md#the-loop). Suspended test-only findings stay deferred.
When a repair note passes on a suggested cause or fix, use this form instead of bare advice. `[Source] suggests [cause or fix]. Check it against [specific code path or existing result] before relying on it. If contradicted, cite the evidence in the handoff and pursue the required outcome within scope.`
Follow [Judgement and owner calls](../SKILL.md#judgement-and-owner-calls) for overruling a rating.

## Review brief (`PKT/review-brief.md`)

Use the fixed review template at the path named in the session prompt. Copy fastlane's review
brief verbatim, substituting PKT paths for `iN/` paths. The only additions:

- Under Read, give the paths to `PKT/task.md`, `PKT/handoff.md` and any packet plan or claim
  the task required. Review the uncommitted candidate; do not require a commit or a live receipt.
- On the fixed diff line, give the full patch's path and SHA-256. Follow
  [cfastlane's review step](../SKILL.md#the-loop-fastlanes-order) for the full patch and delta.
- The session receives and judges the report under [Session rules](../SKILL.md#session-rules).

Keep fastlane's Report section and severity lines unchanged. For re-review, retain its earlier
findings, delta and listed-follow-ups entries. Use its spec-only variants when applicable.
