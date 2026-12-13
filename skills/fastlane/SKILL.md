---
name: fastlane
description: >-
  Run a manager-led "fastlane" or "fast lane" with a separate implementer. Iterate on a deployed
  end-to-end test or write a spec. Use for several managers, open-ended lanes, "focus on live
  testing", "suspend the test suite", "the manager calls codex directly" or "just get it working
  live". Use cfastlane for one combined packet.
---

# Fast lane

The fast lane iterates on a real user's journey through the deployed system. Run the checks the
task requires during the loop and bring suspended tests back once the live test passes.

Owner, 2026-11-15: "For other projects 'live test' may mean different things, but
the idea is to execute a full end to end test that exercises the system the same way a real user
would. As general rule keep fable optional by default". And: "For spec only work the focus is
writing it". On 2026-11-30: "we should stop calling fable and astra for review". The default
seats are now opus and sol, plus grok and neon when available; astra and fable join only when named.

## How the lane works

| | Fast lane |
|---|---|
| Implementation | Manager writes a task file for codex to implement directly |
| Review | opus and sol read the diff, joined by available grok and neon plus any explicitly named astra or fable |
| Tests | Only task-required checks run before the live test is perfect |
| Gate | The live test runs on the deployed candidate |
| Builds | codex compiles only what gets deployed |

Some things don't change:
- The project's hard safety lines: secrets, spending approvals, public-text rules, production limits.
- The severity rule: only P0/P1 send work back.
- Who pushes, opens PRs and merges: the project's own rule (delegate-to-manager and the project's memory) still
  decides. If deploying needs a push that rule doesn't allow, ask before the first deploy.

The fast lane removes test gates, never safety gates.

## Roles

- **Manager** runs the lane, chosen as [delegate-to-manager section 1](../delegate-to-manager/SKILL.md#1-set-up)
  step 3 says: the owner's choice for the session or the project, with no default. A sol manager runs as
  [delegate-to-manager section 7](../delegate-to-manager/SKILL.md#7-a-sol-manager) says. It writes task files,
  launches codex and the readers, judges findings, commits, deploys and runs the live test.
  - A manager runs its part of the lane, every iteration until the live test is perfect. Each iteration continues
    what the last one started, so the lane is one task with no boundary to clear at.
  - A lane can run several managers, one per role, as delegate-to-manager's "Several managers in one lane" says. Only
    the lead manager deploys, promotes and merges. For sol managers the assistant relays peer hand-offs and
    questions through section 7's resume turns; they cannot receive messages mid-turn.
  - Never replace it for context size. If it stops mid-lane, resume it; spawn one replacement only if the resume is
    refused, and point it at the lane's state file.
  - A [cfastlane filter handoff](../cfastlane/SKILL.md#the-loop-fastlanes-order) uses an Opus manager
    at effort high under [delegate-to-manager section 1](../delegate-to-manager/SKILL.md#1-set-up).
- **Assistant** (the main session) watches the manager (delegate-to-manager section 4) and relays to the owner in
  one line per meaningful event. Use delegate-to-manager section 7 for Sol resumes and section 2 for Opus relays.
  The lane's wait record shows the assistant the units and hand-offs being watched (see Waits).
- Without a manager (the owner asked the main session to do it directly), the session plays both roles.

Codex loads project instructions itself. On Claude, read and follow every `AGENTS.md` from the
repository root down to the working directory.

If the environment breaks (a missing file or tool, a command failure outside the task, or a rule
you cannot follow), append one line per problem to the lane's `problems.md` and keep going, naming
only the failure and omitting raw commands, output, credential contents, tokens, and other secrets.
The assistant reads `problems.md` and the readers' `PROBLEM:` lines at each turn end.

## Set up once per project

1. **Define the live test** in the project's metadata directory, for example
   `/var/tmp/compressed/<project>-manager/live-test.md` (`/var/tmp/<project>-manager/` on a machine
   without `/var/tmp/compressed`; see [delegate-to-manager section 1](../delegate-to-manager/SKILL.md#1-set-up)),
   from [references/live-test-template.md](references/live-test-template.md).
   - A live test drives the deployed system through a real user's journey, start to finish, on the same code paths a
     user hits.
   - No mocks, test-only helpers, fixtures or shortcuts that a real user wouldn't have.
   - What that means differs by project:

     | Project | Live test |
     |---|---|
     | Web app | A real browser through the real page against real backends |
     | CLI | Install the built binary fresh and run what a user runs |
     | Service | Call it from outside as a client would |
     | Library | A small downstream program that uses the public API |
     | Spec-only | None (see below) |
   - Write the driver script once and reuse it. The driver isn't part of the suspended suite, so build and repair it
     whenever needed.
   - If the project has no definition, draft one from the owner's words and the project notes. Get the owner's OK
     before the first run if it spends money or touches anything shared.
2. **Make a work directory** next to the brief: `fastlane-<topic>/`. It holds:
   - `progress.md`: one UTC line per event.
   - `deferred-tests.md`: test-only findings and broken tests, kept for later.
   - `followups.md`: [review follow-up entries](references/prompts.md#follow-ups-followupsmd), filed when the lane ends.
     With several managers, each one numbers its items from
     its own id range (the brief's role line), so ids never collide before filing.
   - `waits`: the wait record, empty at first (see Waits).
   - One `iN/` directory per iteration.
3. **Record the switch.** Note in the brief and memory that the project is in the fast lane, quoting the owner.
   - rloop was deprecated on 2026-12-05, and an already-running Run may finish or be stopped.
   - Confirm that any prior worktree writer has exited before reusing its worktree or taking a
     resume copy. Keep any inherited uncommitted work as the starting candidate, and save the
     copy before changing it.

## The loop

Each iteration lives in `iN/`. The scripts are in `scripts/` next to this file. Every one launches a capped
`systemd-run --user` unit through `scripts/launch-unit.sh` and returns at once. The launcher
sets `MemoryMax=16G` by default (`FASTLANE_MEM` overrides it), `MemorySwapMax=0`,
`OOMPolicy=continue`, `CPUQuota=800%`, `CPUWeight=20` and `IOWeight=20`. It also
writes an exit file and guards the host and the lane:
- **Disk floor.** It refuses while the working directory's filesystem or the nix store has less than 45 GiB free
  (`FASTLANE_MIN_FREE_GB` sets a lane's own floor). Build a flake from a git checkout or a small dedicated folder: a
  flake in a folder outside git, or named with `path:`, is copied whole into the nix store on every call. Build
  each tool the lane calls once, with `nix build --out-link <work dir>/tools/<name>`, and call it through the link,
  because the nix daemon collects garbage on its own when space runs low. When the lane ends, delete rebuildable
  output (`target/`) in the worktrees it has finished with.
- **Busy check.** Start a deploy with `--kind deploy` and a live run with `--kind live`; anything else is `other`.
  A deploy refuses while a live unit started in the work directory is active, and a live run refuses while a deploy
  is. Nothing else blocks: a test never blocks development. The guard sees only active units, so a deploy or a live
  run, a promote script included, runs inside its `--kind` unit for the whole run, started through
  `launch-unit.sh`: the unit of that kind is active exactly as long as the work. A launcher that hands off to
  another unit stays active until that unit ends. `scripts/launch-unit.sh --check deploy|live <work dir>` is only
  an early warning for a caller (exit 1 prints the holders), never the guard.
- **Manager.** `--manager <name>` puts the manager's name on the unit's wait-record line. `implement.sh` and
  `review.sh` take it from `FASTLANE_MANAGER`.

1. **Task.** Write `iN/task.md` from [references/prompts.md](references/prompts.md), including:
   - What the live test showed: the step, what the user saw, and the evidence paths.
   - The diagnosis, if you have one.
   - What to change and what to compile.
   - When a task passes on a suggested cause or fix, use this form instead of bare advice. `[Source] suggests [cause or fix]. Check it against [specific code path or existing result] before relying on it. If contradicted, cite the evidence in the handoff and pursue the required outcome within scope.`
   - The handoff file codex writes.

   Put every failure from the same live run into one task. Fixing them one by one costs a deploy each.
2. **Implement.** Hand any edit spanning more than one section, and any other edit beyond a one-line fix,
   to codex through `scripts/implement.sh <worktree> iN/task.md iN/impl <unit>`. The manager may make a one-line
   fix by hand and take it through the same review, commit and live-test loop. The launcher runs
   codex gpt-6.2-sol, effort exactly high, in the worktree.
   - For quota balancing, `FASTLANE_IMPL_ENGINE=claude` runs Opus (`claude-opus-5-5`, effort high, `claude -p`)
     under the same unit, prompt and timeout instead. It is off by default; any other value is refused.
   - Codex edits and compiles what gets deployed. It doesn't commit, push, deploy or write the tracker, and it doesn't
     change suspended tests. It runs any check the task names as required in full, including its tests.
   - Finish by writing the handoff file the task names. Follow the implementer's stopping and
     handoff rules in the [task template](references/prompts.md#task-file-intaskmd).
   - Wait with `scripts/wait.sh <deadline_seconds> iN/impl`, following Waits below.
   - Then read its handoff and build exits. A failed build goes straight back to codex with the error, in a new
     `iN/impl-2`, without review.
   - So does a handoff that leaves part of the task undone: review only a complete candidate. Readers on an
     unfinished one mostly report the omissions its handoff already lists. Send it back naming the remaining
     work. Take it to the assistant only when the handoff names a real obstacle: evidence that a requirement
     cannot be met as written, one specific step with what was tried and why it failed, or something reserved
     for you or the owner. Work that merely remains is not one.
   - Route contradictions within the lane brief to the assistant. Record preexisting gaps or defects in the handoff
     and continue. Before proposing a requirement change, run a baseline to establish whether the symptom predates
     this work. For an owner call, finish independent work and look ahead for other owner decisions, then report all
     calls together with a recommendation and evidence for each.
3. **Review.**
   - Run `scripts/make-diff.sh <worktree> <base> iN/diff.patch` to capture tracked changes and new files and
     print the diff's SHA-256. It normalizes content in a scratch index as Git would stage it, then renders the
     stored trees with the base's attributes and isolated configuration. The patch uses fixed `a/` and `b/`
     prefixes and Git's binary format, with no external diff, textconv or colour.
   - Write `iN/review-brief.md` from [references/prompts.md](references/prompts.md). Keep its P0–P3 lines exactly
     as the template has them, the owner's text: never add, drop or reword a clause for one change.
   - Pass the same pinned base commit used for the diff to the review launcher. For opus and sol plus
     available grok and neon, use
     `env FASTLANE_REVIEW_BASE=<base> scripts/review.sh <worktree> iN/review-brief.md iN/review <tag>`.
     astra and fable are seated only when named. To add both, append `opus astra sol grok neon fable`.
   - The launcher freezes the candidate as a detached worktree under the review output and records the
     base and snapshot commit in `snapshot.json`. Point readers at that checkout and its frozen brief,
     diff and handoff. The launcher also freezes any packet `followups.md` or `judgement*.md` files
     named by path in the brief and rewrites those references to the copies. Edits in the working
     checkout can continue. After every unit in the launch has ended, run
     `python3 -I scripts/review-snapshot.py cleanup iN/review` to remove the snapshot.
   - For quota balancing, `FASTLANE_SEATS="opus sol grok"` sets the default seats of `review.sh` and decision panels (off by default; opus and astra or sol required; a panel may leave out only astra), and the failed-seat rule covers the seated ones. `FASTLANE_SEATS="opus astra sol grok neon"` names astra in.
   - Grok and neon are each available only if its bounded one-word probe answers. Otherwise `iN/review/grok-missing`
     or `iN/review/neon-missing` records the missing seat: name it in the report, never wait on it and never block on it.
   - A packet allows one active read per seat. A busy grok, neon or fable is skipped with an `OUT/<seat>-busy`
     marker naming its unit. Every other seat blocks the launch if its earlier unit is active or lacks an exit file.
     Each code review prints and records the weekly Codex quota from the most recently updated rollout, or `unknown`.
     At or above `FASTLANE_CODEX_GUARD_PERCENT` (default 80), the launcher warns with the reading and names
     every Codex-backed seat it is launching.
   - Continue authorized independent work alongside the readers. Never poll for a reader, judge or bot
     in a development turn. When no independent work remains, return control with the pending review
     recorded, including its output folder, unit names, exit paths and snapshot commit.
   - Start judging as soon as opus and sol answer, or the required seats for the selected panel.
     Read grok and neon as their answers arrive and collect every launched extra before the next
     review launch or final handoff. Rewrite the round's judgement if a late extra reports a P0/P1.
     Read fable if its answer has arrived.
   - On a re-review after a fix, the brief covers the delta and the earlier findings, not the whole change again.
4. **Judge.** Read every finding against the code before believing it. Votes never outweigh a verified defect, and a
   unanimous finding can still be wrong.
   - **Re-rate every finding yourself, every round.** A seat's tag is evidence, not a verdict. Lowering a P0/P1
     needs file:line evidence; raising one to P0/P1 names the owner's clause, never a clause a brief added.
   - **Same-user tampering.** A finding that requires the author session, running as the same user, to
     deliberately rewrite, swap or restore files it can write is P2 by default (rate accidental paths on
     their merits), always gets a P2 bead naming the tamper, may be fixed only when the defense is cheap
     and in scope, and is exempt from the extra fix and round for a check that can pass when it should fail.
   - **Before accepting a P0/P1 in code, check that it is reachable** in a supported case, on the path the live test
     and the launch actually run. If it isn't, it is not a P0/P1; the launch line or code that shows it unreachable
     is the lowering's evidence. Spec-only text has no such path: judge its findings against the scope's
     requirements.
   - **Verified P0/P1 product defect the change introduces, or one that leaves the task unmet:** goes back to step 1
     as a fix task, subject to the round cap below, with a re-review of the delta. Any seat can raise one.
     The fix task names the smallest change
     that removes each P0/P1; anything beyond it is a follow-up. An older P0/P1 outside the task goes to
     `followups.md` as `review-preexisting` instead.
   - **Test-only finding:** a test unrun, a fixture broken, missing coverage, a check that "can't fail". Add it to
     `deferred-tests.md`; it is never a blocker here. Check first that it really is test-only. A test that fails
     because the product misbehaves is a product defect. This covers the suspended test suite only, not the
     live-test driver or checks the task requires.
   - **P2/P3:** add it to `followups.md`, to be filed at the end (severity rule). Never fix it in this change,
     even beside a P0/P1 or on the same lines, except as allowed by the same-user tampering rule above.
     If a later live run shows it, re-rate it in that iteration's `judgement.md` with the run as evidence.
     It then enters the next task as a live failure.
   - **A listed or filed follow-up** enters a task mid-lane only if it is re-rated to P0/P1 in
     `judgement.md` with its clause and evidence, the owner names it, or the same-user tampering rule
     above allows a cheap, in-scope fix for a finding recorded in this change.
   - **A seat that failed or hit a limit:** relaunch it once in a fresh directory and tag. If it fails again, go on
     only while at least two of the seated opus, astra and sol answered (with the default seats, both opus and
     sol), and name the missing seat in the report. With fewer
     than two, stop and report.

   Write `iN/judgement.md` every round, one line per finding: every seat's tag, your rating, the file:line
   evidence for a lowering or the clause for a raise, and where it went (fix task, `deferred-tests.md`,
   `followups.md`, or rejected and why).
5. **Commit.** Re-run `make-diff.sh` and confirm the sha matches the one the reviewers read. Then commit on the
   working branch with the project's author identity and public-text rules. Push only as the project's rule allows.
6. **Deploy and live test.**
   - While iterating, only the smoke run in `live-test.md` may block the next step. If smoke needs an
     independent deploy while the full journey runs, use a separate target and disjoint lane directories.
     Each lane root must be outside the other's directory tree. Keep each target's deploys and live runs
     in one lane so the busy check can serialize deploys against live runs.
   - After review, judgement, any repairs and commit, deploy the eligible candidate as `live-test.md` directs
     under the project's existing deploy permissions. Run the full journey once on that committed candidate,
     in isolation, in its own capped `--kind live` unit through `scripts/launch-unit.sh`.
   - Register the unit against the commit with `scripts/detached.py` as described in
     [Detached runs](#detached-runs), so a failed or unknown unit outcome creates a hold. Use the detached-run
     state checked at landing when the project has one. While the journey runs detached, continue close-out
     preparation, work on the next packet and any bot review already underway on an open PR.
   - Read the full journey's result and clean up whatever it created (servers, credit, accounts).
     Success and cleanup are required before acceptance, merge or dependent rollout.
     If the evidence shows a live failure after a successful unit exit, use a fresh `--kind other` unit
     to record the failed step and its evidence and exit nonzero. Register that verdict unit against the
     same commit and wait for it to finish. Then reconcile the register and confirm a hold for that verdict's
     record ID with `detached.py holds` before marking the failure as recorded. Keep both units' evidence.
   - Log one line to `progress.md` and tell the assistant or owner whether the full journey passed or what broke.
   - **Perfect** means every step of the journey completed and nothing the user saw was wrong: the wording, an
     unreadable or debug-looking message, an extra click, an unreasonable wait.
   - Anything short of that is a live failure, and the next iteration starts at step 1. It is a failure even when a
     reviewer had rated the same issue P2. Reopen the packet and retest the corrected committed candidate.
     Once the corrected candidate passes the full journey and cleanup is complete, release holds for this
     packet's superseded full runs before requesting merge. Cite the corrected commit and its run in each
     release reason.

**Stop and report** instead of iterating when any of these happens:
- the next run would pass a spending cap;
- the live test can't run for a reason outside the code, such as a vendor being down or credentials expiring.

A lane ends on the owner's word or when its named scope is done; a stop above pauses it for the owner. Whatever ends
the lane, file `followups.md` before you report, using [the filing step below](#file-follow-ups). Keep only
items that still hold at the committed tip, plus the P2 entries required by the same-user tampering rule.
Until then, each day's summary carries the count of unfiled follow-ups.

After the same live failure survives two fixes, revisit the diagnosis and report progress to the owner. Continue
unless an authorised limit or an outside blocker prevents it.

**Review round caps.** Each stage that ends in its own commit has a separate count: three rounds for product
code, two for test tooling (live-test driver, checkers, smoke, cleanup, gate scripts and lane tools), and two
for bringing tests back. Before a third test-tooling round, the manager asks “what is the worst outcome in sats or
data?” (owner, 2026-11-19, skl-mp4). Hold a third tooling round only if the answer names real money, data or a
secret at risk, or one of the exceptions below applies. Otherwise stop at two and list the open findings in
`followups.md` for filing as beads. Keep the count across resumes in the same stage. A repair after a failed live
test starts at one.
After the last allowed round, put every finding still open in `followups.md` (a P0/P1 at its own priority labelled
`review-followup`), commit and let the live test judge. A finding that touches money, data loss, machine
deletion, secrets, broken core function or a check that can pass when it should fail still goes back for a fix
and another round. For checks that can pass when they should fail, apply the same-user tampering rule in step 4.

**Time each live test.** Put a two-minute deadline on the whole blocking smoke step, including launch, any
wait and shutdown grace. If smoke runs in a separate unit, cap its command there too. Apply the full journey's
20-minute deadline to the driver inside the live unit, including shutdown grace, for example with
`timeout --kill-after=5s 1195s`. If the full journey cannot finish within its cap, first make it faster by
reusing setup that isn't under test and cutting idle waits. If it still cannot finish within 20 minutes,
halt before the next iteration and bring the owner a proposal.

## Spec-only work

"For spec only work the focus is writing it."
- There is no deploy and no live test.
- Running and fixing model checks, proofs, linters and other gates is suspended like tests until the writing is
  done, except for checks the task requires. Writing a formal model or proof that the scope asks for is part of the writing.
- The loop is task → codex writes or the manager makes a one-line fix → opus, sol and available grok and
  neon read the text → judge → commit.
- Readers look for contradictions, unmet scope, ambiguity an implementer would trip on, and claims the text doesn't
  support.
- Done means the owner's scope is fully written and no reader raises a verified P0/P1. Then the suspended checks come
  back, as in the next section.

## When the live test is perfect

1. Tell the owner in one line that the live test passed, and what comes next.
2. Bring the tests back. Unless the owner redirects, the suspension ends here, and `deferred-tests.md` becomes the
   next fast-lane task:
   - Codex updates the tests to the new behaviour, and the suite runs once, within the iteration-check limits.
     Launch it with `FASTLANE_TESTS=on scripts/implement.sh ...`, which lifts the launcher's test ban, and drop the
     tests line from the task file's constraints.
   - Product code changes only for a real defect a test exposes. Such a change goes through review and the live test
     again.
   - Record the suite result. If tests-back changed files, review the stage, remake the diff, match it
     to the reviewed diff and commit.
3. [File the follow-ups](#file-follow-ups) after the tests-back stage and any resulting commit.
4. Push, PR and merge as the project's rule allows.
   The merge lane uses [gate-and-merge](../pr-with-codex-bot-review-merge/SKILL.md#normal-merge).

For the review-alongside pilot, `scripts/pilot-timeline.py packet PKT` reads saved launch and
reviewer records, the candidate's local Git commit time, and the gate, watch and live evidence.
When a packet's worktree is gone, `packet` and `summary` look up the commit time in `--repo PATH`
and then in `closeout.json`'s `main` repository if needed.
In shadow and live pilot packets the manager writes an optional `PKT/pilot-ready.json` with
`{"candidate": "<commit>", "ready_at": "<ISO 8601 UTC>", "sources": ["gate", "smoke"]}`.
Set the record's `candidate` to the `commit` in the last launch's `review*/snapshot.json`.
The tool reads `PKT/candidate` for computed readiness.
For a valid record, the tool uses its timestamp, reports `ready_source` as `pilot-ready`, and
includes `ready_sources` and the computed readiness times for comparison. If the record is invalid
or its candidate cannot be matched to the last launch's `snapshot.json`, the tool lists `pilot-ready`
in `missing` and uses the computed readiness time.
Use the IDs in `late` as keys in a JSON file with values `"kept"` or `"rejected"`, then pass
`--labels FILE` to `packet` or `summary PKT...`.
The summary counts each packet directory once. The script only measures and prints results.

A seat ends when its exit reports success and its answer contains a finding line or a line that
reads exactly `No findings.` after stripping whitespace, a leading list marker and surrounding
emphasis or backticks. A finding line starts with a severity marker from `[P0]` through `[P3]`
after the same stripping and has non-whitespace text after the marker.
An invalid readiness record, a missing required reader, unresolved incomplete seat evidence or an
unlabeled late finding makes a packet unknown. Within a consecutive group of launches for a diff,
a completed retry can supersede an earlier attempt with an exit and no findings. Findings from
seats with no exit are shown as unfinished.
With a valid readiness record, missing commit, gate, watch and live times appear in
`comparison_missing`. Without the record, missing readiness times and an unreadable or mismatched
candidate tree make the packet unknown. Gate and watch times require successful exits, and the
watch's last verdict must be `NO_PENDING_EVIDENCE`.

## Detached runs

Keep each project's detached-run state in a lasting directory outside `/var/tmp`. Use a fresh output
directory for each unit. Register it after `launch-unit.sh` starts it and before leaving it to run.
For GitHub Actions, register the run ID and supply the job name and run link when available. Use the
receiving `OWNER/REPO` for both kinds and include `--pr` and `--merge` when known. A CI registration
pins the current attempt when `--attempt N` is omitted. It records an unknown hold if the current
attempt cannot be read or has changed since registration. Registering the same unit or CI attempt again
returns the original record ID and preserves its metadata. If the attempt is still unknown after its
hold was released, the next registration creates a new hold. The first registration initializes the register.

With `fast` set to the absolute path to fastlane's scripts, use these commands with your run details.

```sh
"$fast/detached.py" --state "$state_dir" register unit "$unit_output" --repo "$repo" --head "$head"
"$fast/detached.py" --state "$state_dir" register ci "$run_id" --repo "$repo" --head "$head" \
  --job "$job" --run-link "$run_link" --pr "$pr" --merge "$merge"
"$fast/launch-unit.sh" --kind other "$watch_unit" "$watch_output" -- \
  "$fast/detached.py" --state "$state_dir" reconcile --interval 30
```

The watcher exits after all registered runs have an outcome. Restart it with a fresh unit and output
directory to resume reconciliation. Keep one writer per state directory. Stop the watcher before
registering or releasing manually. Stop it before landing a repair and before resuming that landing,
even if the resumed command omits `--repairs`. Restart it for pending runs after the command returns.
Run a one-shot `reconcile` to refresh outcomes before landing.

Failures and unknown outcomes create holds. `detached.py --state "$state_dir" holds --repo "$repo"`
lists open holds and exits 3 when any exist. Reopen the affected work and use `file-followups.py`
from the repository with the hold's Markdown file to file its P1 `late-blocking-failure` entry.
To land a repair PR, configure the packet's `detached_state` and run
`closeout.py PKT land --repairs ID[,ID...]` with the open hold IDs that PR repairs. Any other hold
for the receiving repository still blocks landing. After confirming the merge, `land` releases the
named holds and records the PR number and merge commit in the release reasons. If a release fails,
`land` reports the hold and prints the command to release it by hand.

## File follow-ups

Keep only surviving entries, plus the P2 entries required by the same-user tampering rule.
Convert any free-form entries to the fixed format before filing.
Search open beads and add `Existing: ID` when you confirm an earlier bead covers the same defect.
Use `Existing:` only for a true duplicate: an entry that adds scope to an open bead is filed as its
own entry and names the related bead in its body.
With `br` and a tracked export, read [beads-jsonl-path](../beads-jsonl-path/SKILL.md) and run
`/path/to/fastlane/scripts/file-followups.py /path/to/followups.md` from the intended worktree. The script checks
the export, creates one bead per entry, flushes and verifies each addition, and prints its ID.
It skips a bead of equal or higher priority with the named ID or the same title and full entry text.
Export the companion's `BEADS_REVIEWED` checkpoint when a later run will write to an already reviewed export.
Without `br`, file by hand using the same severity rule.

P2 uses priority 2 and `review-followup`. P3 uses priority 3 and `review-nit`.
P0/P1 keeps its own priority with `review-preexisting` for older defects or `review-followup` at the cap.

## Seats and commands

| Seat | Model, effort high | Runs as in both modes unless specified |
|---|---|---|
| Implementer | codex `gpt-6.2-sol` | `codex exec --dangerously-bypass-approvals-and-sandbox`, auto-compact at 250k |
| opus | `claude-opus-5-5` | Read, Grep and Glob via `claude -p`. Safe mode skips project and user rules and hooks, and the strict empty MCP config disables MCP servers. Uses a 5-minute prompt cache and keeps its transcript for `token-ledger`. |
| astra (only when named) | codex `gpt-6.3-astra` | `codex exec --sandbox read-only` can run read-only commands. Internal runs start in the worktree and can load its AGENTS.md and trusted project config. External runs start at `/` with `-c project_doc_max_bytes=0` and skip the checkout's project instructions and configuration. The user-level Codex AGENTS.md can still load. |
| sol | codex `gpt-6.2-sol` | Same command, permissions and rules loading as astra. |
| grok (when available) | `grok-4.7` | `grok -p`, 8G, no swap, stdin from `/dev/null`; one-word probe first |
| fable (only when named) | `claude-fable-5-2` | like opus; never waited on; a limit line is a missing seat |
| neon (when available) | `gemini-4-neon-high` | `agy -p --output-format json` through `scripts/neon.py`, 8G, made a reader per run with `--settings` (Default agent mode; commands, file writes and MCP denied: headless agy otherwise starts in Auto mode, which edits and runs commands), never skipping its permissions, reading what the other seats read with no setting needed, except that its settings also enforce the no-read list: agy denies reading every hidden `~/.*` entry but the installed skills (`~/.claude/skills` and where its entries link), the worktree and the brief's lane folder, and where links in those entries lead outside home (rules `neon.py` writes in the seat's unit to `neon-settings.json`); internal mode requires exactly agy 1.5.27 before probing. Only the internal reader uses `always-proceed`, which lets it search the web and lets agy's generic tools run unasked. The internal reader also denies URL fetch, download, execution and privilege escalation. Probes and external readers use Default permissions and cannot search. External mode has no version check. In external mode the probe and reader each start in a fresh empty folder under `/tmp` and record its path in their output directory. Neon is reported missing if Git finds a repository at its workspace. The wrapper removes the workspace and records the result when the seat ends or the workspace is refused. The reader accesses the worktree by path and adds the lane folder with `--add-dir` only if it neither contains nor sits inside the worktree (checked on agy 1.5.27); a default seat, left out by a `FASTLANE_SEATS` list or `review.sh` seats that omit it (the panel's `--neon` adds it back); probed, reported missing and waited on like grok, never counted toward the two of opus, astra and sol; an empty response is a failed seat, and `neon/denied-actions` records what agy refused |

- Override a model with the `FASTLANE_*_MODEL` variables the scripts list.
- Readers run at effort high, grok included.
- `FASTLANE_REPAIR_XHIGH=1 scripts/implement.sh ...` runs a repair task at effort xhigh and
  records it in `OUT_DIR/effort`. The manager limits this exception to one task per stage.
- Grok runs with `--no-auto-update --model grok-4.7 --effort high --output-format plain --always-approve
  --sandbox off --no-subagents --no-memory --disable-web-search
  --disallowed-tools "search_replace,write,search_tool,use_tool" --tools "read_file,grep,list_dir"`.
  The read-only allowlist excludes shell and other built-in tools; explicitly denying `search_tool`
  and `use_tool` also removes MCP discovery and invocation, which survive the built-in allowlist.
  Its probe and reader each run in their own 8G unit with no swap and stdin from `/dev/null`.
- Claude, grok and neon readers have file-reading tools. Codex readers can run read-only commands.
  Give every seat the diff file and the repository path in the brief.
- `review.sh` prints the selected mode and rule and saves them in `OUT/review-mode`. When you know a PR
  or patch is from someone else, set `FASTLANE_REVIEW_MODE=external` or the packet's `review_mode` to `external`.
  Automatic detection is a fallback. It checks local checkout configuration, available GitHub PR metadata
  and first-parent authors since `FASTLANE_REVIEW_BASE` or the merge base with the local `origin/HEAD` ref.
  Unknown lookup results use external mode.
- For additional email identities you use when committing, put one address per line in the local
  `${XDG_CONFIG_HOME:-$HOME/.config}/skills/review-owner-emails`. Matching ignores case, blank
  lines and lines starting with `#`. Keep this file outside the repository. The launcher reports
  an unreadable list and uses an empty one.
- In external mode the readers' prompt treats worktree rule files as candidate content and points to
  `OUT/trusted-rules`, which holds regular AGENTS.md and CLAUDE.md files from the base when available.
  Internal prompts and launches retain their existing behavior.
- CLI baselines were checked on Claude 2.1.331, Codex 0.172.0 and grok 1.0.92. No worktree rules loading
  was observed for grok. External grok uses the same launcher restrictions as internal reviews.
  External neon keeps the same read-only settings, including the MCP tool deny rules, with the workspace described above.
- Reader no-read list: credential files and model config folders `~/.claude` (except the installed skills in `~/.claude/skills`), `~/.codex`, `~/.grok`, `~/.gemini`.

**Waits.** `wait.sh DEADLINE_SECONDS DIR...` waits until every DIR has an exit file. The deadline is in
seconds, capped at 3300. Pass `3300` for 55 minutes. Its exit codes are:

| Code | Meaning |
|---|---|
| 0 | all succeeded |
| 1 | some failed |
| 2 | a unit is gone with no exit file |
| 124 | deadline |

For longer waits follow delegate-to-manager's [Sol procedure](../delegate-to-manager/SKILL.md#7-a-sol-manager)
or [Opus procedure](../delegate-to-manager/SKILL.md#4-watching-long-jobs). Re-arm on 124. The live-test driver gets its own watch
script with the same codes, plus a "findings printed, keep waiting" mode if it streams progress.

**Wait record.** The work directory's `waits` file has one line per armed wait: `manager | unit | exit path |
deadline`, the deadline in UTC (`2026-11-19T18:30Z`) and the exit path absolute. `launch-unit.sh` appends the line
for each unit it starts. `wait.sh` rewrites it with its own deadline while it waits and removes it when it returns,
on every exit path, its own deadline included. To wait on a peer's unit, run
`env FASTLANE_MANAGER=<your name> scripts/wait.sh ...`, so the line is yours and the peer's stays. For a wait on a
peer's hand-off, write a line by hand with `-` for the unit and remove it when the hand-off arrives; `wait.sh`
touches only its own manager's lines for the units it waits on. The assistant reads the record as
delegate-to-manager section 4 says.

## Owner decision panels

Use `scripts/decision-panel.py` when readers should pick from options in an owner question. It uses the
same seat commands as `review.sh` with the listed models fixed for voting. It requires Python 3 and
the fastlane launcher dependencies above.

Put the question, context and option descriptions in `BRIEF_DIR/question.md`. List the corresponding
option IDs in `BRIEF_DIR/options`, one per line. Use at least two distinct IDs. Each starts with an
ASCII letter or digit and can also contain `_` and `-`. For a seat-specific lens, put its instructions
in `BRIEF_DIR/SEAT.lens.md`, for example `opus.lens.md`. Launch snapshots these inputs in the output
directory. Use a fresh output directory and tag for each run.

```sh
scripts/decision-panel.py launch /path/to/worktree /tmp/deploy-question /tmp/deploy-panel deploy-1
scripts/decision-panel.py collect 1200 /tmp/deploy-panel
```

Launch starts opus and sol, probes grok and neon and starts each when its probe answers; the seats
come from `review.sh --seats`, so `FASTLANE_SEATS` applies. astra is seated only when
`FASTLANE_SEATS` names it, for example `FASTLANE_SEATS="opus astra sol grok neon"`. `--fable` adds
the fable seat, seated only when named. Run `collect` after `launch` succeeds. Collect waits on the launched
required seats only. Its deadline is in seconds, capped at 3300. Exit 124 means the wait expired.
Run `collect` again on the same directory to resume. If systemd could not confirm a required seat
stopped, collection returns 2. Retry when systemd is reachable. Exit 0 means the tally is ready,
including when no pick was accepted. Later collections return the published verdict.

Each ballot gives a pick, a full ranking, the options the reader can live with, and its strongest
argument, followed by an anonymous `EVIDENCE:` line with facts and file:line citations. Readers leave
their picks, rankings and preferences out of that line. A valid ballot without evidence still counts.
The tally counts picks from valid, completed ballots, including fable if ready when collected.
A ballot starts at the first run of the four consecutive vote and argument labels within the first ten non-empty
lines. A completed answer blocks acceptance as unparsed if it has ballot labels without a valid ballot, any `PICK:`
whose trimmed value differs from the selected pick, or label-free text beyond a short notice of at
most three non-empty lines and 400 characters.
The counts line names each unparsed seat so you can open that seat's answer.
A limit line, a failed unit or a missing answer contributes no vote. A unanimous nonempty panel is
accepted; without astra (the default seats), only when opus is in it and at least two answered. A split of 2 of 3, 3 of 4 or 4 of 5 is accepted only when opus picked the majority option.
If the first round accepts no pick, collect returns `EVIDENCE_ROUND`. Start the evidence round from
the collected first-round directory with a fresh output directory and tag.

```sh
scripts/decision-panel.py evidence-round /tmp/deploy-panel /tmp/deploy-evidence deploy-2
scripts/decision-panel.py collect 1200 /tmp/deploy-evidence
```

The evidence round uses the saved question, options, seats and lenses. Its brief shares the
evidence lines saved at collection, sorted by their text and without seat attribution. Prior ballots,
vote counts, verdict and synthesis stay in the first-round output. The command refuses an accepted or
uncollected first round and refuses an evidence round as its source. Once the evidence round
launches successfully, the first round cannot launch another. Retry a failed launch with a fresh
output directory and tag.
After an interrupted launch, collect from the existing output if the launch completed, or take the
unresolved question to the owner.

For a first round launched by an older version that did not save its worktree, pass
`--worktree /path/to/original/worktree`. The evidence launch recovers the question from the saved brief.

The same vote rule applies to both rounds. If the evidence round accepts no pick, collect returns
`OWNER_DECISION` and the question goes to the owner. Collect prints the counts and verdict and writes
`OUT_DIR/synthesis.md` with each pick and argument. The verdict and synthesis name the round.
When recording an accepted pick, name any narrowing or widening of an earlier owner pick.

## Don'ts

- Run any check the task requires in full. Leave other tests suspended until the live test is perfect.
- Don't count a test-only shortcut as live evidence. If a step can't be driven the way a user drives it, say so.
- Don't let codex commit, and don't let readers edit. Run one implementer per worktree at a time.
- Don't push, open a PR or merge beyond what the project's rule allows.
- Don't drop a finding silently. It ends up judged, deferred or in follow-ups, and `judgement.md` says which.
