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
| Confirm the inventory | not started | | Confirm who can sign off |

## Current task

Check that the two equipment lists agree on shared items.

Stage: Reconcile the lists

## Next task

Ask the workshop leads to confirm the reconciled inventory.

## Needs the owner

Confirm who can sign off on the first inventory.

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
or exceeds 120 characters, or when the lines are out of order or separated.

Replace `YYYY-MM-DD` on the `Updated:` line with the date you updated the plan in UTC.
The check reads this date below the title, the four opening headings
in this order and their opening text, `Target:`, the stage table and `Stage:`.
Use `Target: none` or `Target: YYYY-MM-DD target` (or `commitment` when committed).
Keep the table directly after the target, with the four columns shown and a single
line per stage. Stage names are unique and may not contain a pipe. Use `done`,
`in progress`, `not started` or `blocked` for status. In the last column, leave
the cell blank or use `none` when there is no owner item. Use `Stage: none` if
the current task serves no stage. Everything else is free text, including the
`Vision:` and `Next milestone:` lines and the content under Needs the owner and
Risks.
