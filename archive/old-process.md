# Delegation and review before retirement

Historical excerpts from the former README and terminology guide. Paths refer to the original checkout.

## Skills

### multi-reviewer-loop

Reviews the current branch with fastlane's `review.sh` panel. Opus and sol are
required by default, with grok and neon when available. Each seat runs in a
capped `systemd-run --user` unit and reads the same diff and brief.

Merge and verify findings, fix introduced or brief-blocking P0/P1, and file
P2/P3 and older P0/P1 outside the brief as follow-ups. Validate repairs and
re-review until no introduced or brief-blocking P0/P1 remains open. When the
change documents behaviour, run a consistency pass on the changed files and
their documentation before reporting `CLEAN`.

```
/multi-reviewer-loop              # up to 6 passes (default panel)
/multi-reviewer-loop 3            # up to 3 passes
/multi-reviewer-loop 5 focus on error handling  # 5 passes, focused review
/multi-reviewer-loop --reviewers opus           # pin a single seat
```

Renamed from `codex-review-loop` when the second reviewer landed. Rerun
`install.sh` to drop the stale symlink.

### delegate-to-manager

Turns the main Claude Code session into the owner's assistant, which runs on Fable. A background "manager" subagent,
one per task, handles grilling, triage, panels, edits, reviews and PRs. The
assistant relays both ways and filters out mechanical noise. It answers a question itself only when a
recorded decision already settles it, and says which one. Technical questions go to a reviewer panel
before they reach the owner. The assistant watches long jobs and starts a new manager only at a task or
milestone boundary, never because of the manager's context size. The manager
pushes and opens PRs without asking. On a greenfield or pre-production project
draining beads, the assistant asks at the start of every session whether to run the drain lane; it
stays off unless the owner says yes. In the lane the manager also works the bot rounds, merges once
`bot-gate` exits 0, and moves on to the next ready bead. There is no default manager: the assistant
asks the owner unless this session or a memory rule already settles it. It is an Opus subagent or a
sol manager, whose turns are codex `gpt-6.2-sol` turns at `high`, each run as a
`systemd-run --user` unit that the assistant watches.

```text
/delegate-to-manager triage the next bead
```

Best fit: you've been driving a multi-phase workflow by hand and want each phase in an empty context
while you keep only the decisions. `references/manager-brief-template.md` is the standing brief every
manager reads first. It keeps memory reads per activity, because a manager that read everything up
front used about 110k tokens before starting work.

### fastlane

The manager writes a short task file and calls codex (`gpt-6.2-sol` at `high`) directly.
opus and sol read the diff, joined by grok and neon when their one-word probes answer.
astra and fable join only when named,
and fable is never waited on. The manager judges the findings,
commits, deploys and runs the live test: one full end-to-end journey through the deployed system,
driven the way a real user would drive it. The loop repeats until the live test is perfect. Tests
are neither run nor fixed until then; test-only findings go on a deferred list, which becomes the
next task once the live test passes. For spec-only work there is no live test, and the lane is about
writing the spec.

```text
/fastlane get the signup flow working live
```

Every codex run and reader is a capped `systemd-run --user` unit that writes an exit file.
`scripts/wait.sh` takes its deadline in seconds and returns 0/1/2/124. `scripts/launch-unit.sh` refuses
below a free-space floor (45 GiB by default) and refuses a deploy during a live run and the reverse;
it and `wait.sh` keep the lane's wait record, one line per armed wait, so a finished job nobody waits
on shows up. `references/live-test-template.md` is where each project defines what its live test
means. `scripts/fastlane.test`, run by `./check.sh`, covers the record, the busy check and the floor.

`scripts/decision-panel.py` uses the same readers for owner questions with a set of options. It
records ballots, applies the owner's 2026-11-05 vote rule and writes a synthesis. If the first round
accepts no pick, run one evidence round. Readers see the first round's anonymous evidence and vote
again under the same rule. The owner decides if that round accepts no pick. See the
[decision panel instructions](skills/fastlane/SKILL.md#owner-decision-panels).

### cfastlane

The fast lane for one bounded packet, inheriting its rules with five exceptions: one session
plans, codes, builds and writes the handoff; a script commits after scans; the session fills the
fixed review brief, calls reviewers, waits, judges, repairs accepted P0/P1 and re-reviews in its
turn, ending for the owner before lowering a reviewer's P0/P1 or when it raises one it believes
should not or cannot be fixed; it stops early only for a named obstacle and reviews only a
complete candidate; tokens are measured per role without a
limit; and the scope stays bounded. The same session is resumed for repairs, with no separate
manager or implementer. opus and sol review before commit, plus grok and neon when available; astra
and fable join only when named, and fable is never waited on. The script commits, then the live test decides. Tests stay
suspended until it passes, just as in fastlane. Use fastlane for an open-ended lane or several
managers.

```text
/cfastlane add the admission step
```

`scripts/session.sh` starts and resumes the session. `scripts/close.py` commits after its banned-text
and allowed-path scans, and refuses any submodule with uncommitted or untracked files.
Before staging, it checks that the candidate diff matches the latest recorded review launch.
`scripts/closeout.py` opens the packet PR, starts the gate and bot watch, lands the PR on
request, and opens a separate PR for Beads follow-ups.
`scripts/review.sh` reuses fastlane's panel; `scripts/receipt.py` records post-live evidence for
close-out. `scripts/meter.py` reads Codex and Claude transcripts and reports token breakdowns,
model calls and estimated USD at dated list prices. Its `--cost-line` option summarizes new and
total tokens, turns and cost for the combined session, each reviewer seat and the assistant when
given a Claude transcript. It names unpriced models, unmeasured readers and missing seats.
The meter only measures and never limits work.
It reuses `fastlane`'s `launch-unit.sh`, `wait.sh`, `make-diff.sh` and `review.sh`, so install both.
Keep the packet's `waits` file at its root for the shared wait record and deploy/live busy check.
`scripts/cfastlane.test`, run by `./check.sh`, covers the meter, scans, receipt and launchers.

## Terminology

**Severity**:
A finding's P0–P3 rating measures what the defect does, not where it sits. P0 is
critical (data or money loss, secrets, security, core crash/corruption, brief
fundamentally failed). P1 blocks acceptance: wrong supported behaviour, unmet
brief, a test/gate that cannot fail or fails for the wrong reason, or false or
contradictory requirements. Reachable money-loss/misdirection, secret-exposure or
data-corruption defects are at least P1. P2 is a real non-blocking defect; P3
changes neither behaviour, requirements nor a check's ability to catch defects.
The judge re-rates; lowering P0/P1 needs file:line evidence, raising to P0/P1
names the clause. Only introduced or brief-blocking P0/P1 sends work back.
_Avoid_: bead priority (a separate scheduling field), reviewer verdict

**Follow-up**:
An accepted P2/P3, or older P0/P1 outside the brief, filed when the work ends, if it still holds then.
Each skill names its filing reference state. P2/P3 are never repaired in the same
change, even alongside P0/P1 repairs. One issue per distinct defect, deduped only
against the same defect open at equal or higher priority: P2 priority 2
`review-followup`, P3 priority 3 `review-nit`, older P0/P1 its own priority
`review-preexisting`. Drains skip `review-nit` unless asked; delegated drains also
exclude `review-followup` until named. An accepted suggestion is reported once,
not filed, unless judged a P0–P3 defect. No tracker means a list in the report or
PR body. See the [filing rules](skills/multi-reviewer-loop/references/disposition-rules.md#filing-follow-ups)
for required evidence and deduplication.
_Avoid_: repair, blocker, suggestion

### Delegated work

**Lane**:
A standing way of working on a project, such as the fast lane or the drain lane, with a named
scope. It ends on the owner's word or when its scope is done; a drain lane also ends with the
session.
_Avoid_: mode, track, session

**Assistant**:
The owner's director for delegated work. It understands what is happening, plans the tasks,
chooses what to hand off, supervises the delegates and works hands-on when that is quicker.
_Avoid_: relay, coordinator, orchestrator

**Manager**:
A background agent that runs a whole task, or its part of a lane, and reports to the assistant.
A lane may run several, one per role.
_Avoid_: coordinator, worker, orchestrator

**Implementer**:
A delegate that makes one bounded change, in a worktree no one else is writing to, and hands back
an uncommitted candidate. It never commits, pushes or deploys.
_Avoid_: worker, coder

**Packet**:
One bounded change run as a combined fast lane. Its combined session is the implementer, and it
also reviews and judges its own rounds. The assistant commits, deploys and runs the live test.
_Avoid_: task, ticket, lane

**Lead manager**:
The one manager in a lane that alone merges, deploys and promotes.
_Avoid_: coordinator, main manager, primary

**Promotion**:
Moving a build from the candidate address to the main address.
_Avoid_: deploy, release, ship
