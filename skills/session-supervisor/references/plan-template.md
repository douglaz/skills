# Project plan

Updated: YYYY-MM-DD

## About

This project catalogs the equipment available to a community workshop.

## Big goal

Vision: Every piece of workshop equipment is listed in one inventory the members trust.
Next milestone: The two equipment lists are reconciled, no date.

Publish the first inventory, as agreed in `decisions/first-inventory.md`.

Target: 2099-04-19 target

| Stage | Status | Blocked on | Needs owner |
|---|---|---|---|
| Gather equipment lists | done | | |
| Reconcile the lists | in progress | | |
| Confirm the inventory | not started | | Workshop owner confirms the inventory |
| Publish the inventory | blocked | Switch-on only: workshop owner's confirmation | |

## Current task

Check that the two equipment lists agree on shared items.

Stage: Reconcile the lists

## Next task

The workshop owner confirms the inventory once the lists agree.
The owner decision in `decisions/first-inventory.md` authorizes confirmation and ends at recorded sign-off.

## Needs the owner

Record the workshop owner's confirmation when the lists agree.

## Risks

Equipment moves between rooms and some lists may be out of date.

## Using this template

Keep one `PLAN.md` per project outside `/var/tmp`. Link it from the top of the
project brief and from its memory index. Keep the four opening sections to a few
lines each. Update the plan when a stage changes, hits a block or needs an owner
decision.

Open Big goal with two lines, one directly under the other with no blank line
between them, because the daily overview shows a section's first two lines.
Write each as a single unwrapped line of at most 120 characters, label
included: the overview cuts a line at 120 characters, and a wrapped line counts
as two. The two lines:

- `Vision:` is the broad destination, in one sentence.
- `Next milestone:` is the nearest concrete deliverable a person could check off,
  taken from the stages. End it with `target YYYY-MM-DD` only when the owner set
  that date, otherwise with `no date`. Change it when the milestone is reached.

Below them keep the goal's source files and anything else the plan needs.
The check flags `NOMILESTONE` when either opening line is missing, has no text after its label,
or exceeds 120 characters, or when the lines are out of order or separated. An unset milestone
such as `none`, `none set` or `none set: the owner picks after the pilot` also gets `NOMILESTONE`.

Replace `YYYY-MM-DD` on the `Updated:` line with the date you updated the plan in UTC.
The check reads this date below the title, the four opening headings
in this order and their opening text, `Target:`, the stage table and `Stage:`.
Use `Target: none` or `Target: YYYY-MM-DD target` (or `commitment` when committed).
Keep the table directly after the target, with the four columns shown and a single
line per stage. Stage names are unique and may not contain a pipe. Use `done`,
`in progress`, `not started` or `blocked` for status. Give owner-only steps their
own stage rows. In the last column, leave the cell blank or use `none` when there
is no owner item. Start each blocker with `Build:` or `Switch-on only:` to say
whether it blocks the build or only live use. An authorized build can proceed
while an unrelated switch-on waits.

Use `Stage: none` if the current task serves no stage. To record an explicit
owner hold, put `Owner hold: YYYY-MM-DD` on the first non-blank line of Current
task with no indentation. Use the UTC date the owner put the project on hold.
Put any explanation and the rest of Current task on later lines. The check
shows `HELD` with the hold's age in days in place of `STALE`. A held project
stays held until the owner lifts the hold and the owning session removes the
line.

Use the first two lines of Next task to name the successor and its start
condition, then cite the project's own owner decision authorizing it and give
its stopping point. A one-cycle approval ends at its stated stopping point.
If the next task is unset, an opening line such as `Not set` or `The owner picks`
gets the advisory flag `NONEXT`.

Prepare the next owner question when the last approved step starts. Ask it then
only if the answer does not depend on that step's result.
