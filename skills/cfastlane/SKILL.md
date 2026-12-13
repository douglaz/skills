---
name: cfastlane
description: >-
  Use "cfastlane" or "combined fast lane" for one bounded change that one session plans and
  implements. Applies to "single manager/implementer", "one sol session for both", "no separate
  manager", "manager-less fast lane" or when manager turns cost more than the change. Use fastlane
  for several managers or open-ended work.
---

# Combined fast lane

Read [fastlane](../fastlane/SKILL.md) in full first. **Everything there applies**, including its
setup, loop order, review and re-review rules, records, stops, spec-only work, live-run cleanup,
waits and return to tests. This skill is a delta on it and must be installed beside it.

## The five exceptions

| | cfastlane exception | Why |
|---|---|---|
| Session | One session plans, codes, builds and writes the handoff. The defaults are Codex `gpt-6.2-sol` and effort high. Resume the same session for repairs. No separate manager or implementer. | One session holds the packet's context. |
| Commit | The session never commits. The assistant runs `close.py`, keeping its banned-text and allowed-path scans. | Commit checks stay mechanical. |
| Review ownership | The session writes the fixed brief, reviews a complete candidate, judges first, repairs and re-reviews under fastlane's round caps. It never lowers a reviewer's P0/P1 itself: it ends the turn with the proposed lowering and file:line evidence for the assistant. It batches those proposals with owner calls, such as deciding a raised P0/P1 must stay open outside the round-cap rule. The assistant reads `PKT/judgement.md` every round and can overrule any rating through a resume note; lowering a P0/P1 still needs file:line evidence. | The owner chose the session as first judge and the assistant to overrule, with these guards. |
| Tokens | Measure per role and record one cost line; report it to the owner only when asked; never impose a token cap, checkpoint or stop. | Record the cost of finished work. |
| Scope | One bounded change, called a packet. | Use fastlane for an open-ended lane or several managers. |

The assistant starts and resumes the session, reads its report, its final review round and each
round's `judgement.md`, relays owner calls, and performs the commit, deploy, live-test and close-out
steps. It launches no reviewers for the session. The session judges first and the assistant
overrules (owner, 2026-12-05: "the session judges first, the assistant overrules"): to change a
rating, the assistant names the finding, its rating and the reason in a resume note, with
file:line evidence to lower a P0/P1. It may settle a P0/P1 lowering the session proposes with file:line
evidence the same way, without the owner, and tells the owner in one line each time (owner, 2026-12-05:
"the assistant may settle a P0/P1 downgrade the session proposes, when it carries file:line evidence,
without the owner, and tells the owner in one line each time"). It may take that call to the owner
instead; a proposal without file:line evidence goes to the owner. It writes one page of scope; the session plans its own work. The session never
commits, pushes, deploys or writes the tracker; it launches other models only through the reviewer
launcher. Reviewers are the same panel as fastlane: **opus
and sol by default, plus grok and neon when their one-word probes answer**. astra and fable are
seated only when named, and fable is never waited on. Use fastlane's failed-seat rule (relaunch once;
at least two of the seated opus, astra and sol must answer: by default both opus and sol), and name
missing seats, including unavailable grok or neon, in the report.

The assistant reads the packet's `problems.md` and the readers' `PROBLEM:` lines at each turn end,
along with the session's handoff.

## Stopping early

The session does all the work the task asks before it stops. A partial handoff is for a **named
obstacle**, never for work that merely remains:

- evidence that a requirement cannot be met as written, with a baseline before proposing a
  requirement change;
- one specific step, with what was tried and why each attempt failed;
- a run or decision the task reserves for the assistant or the owner;
- a pending review once independent work is finished;
- the turn's time limit.

A task's own stop condition ("if X cannot be finished, stop") means one of these, so write it that
way: name the obstacle that justifies the stop. In one packet a session read "not yet proved" as
"cannot be finished", stopped 35 minutes into a six-hour turn without attempting the proof, and
finished it within the hour once resumed.

Two rules follow:

- **No review of a partial candidate.** When the candidate is incomplete, write the handoff
  without launching reviewers. A panel on a candidate its own handoff calls unfinished mostly reports the
  omissions the handoff already lists; in that packet it cost more new tokens than the session.
- **A required fix is not an owner call.** A P0/P1 the task already requires fixing is repaired in
  the turn under the round-cap rule, whoever rated it. For owner calls, finish independent work,
  look ahead for other owner decisions and report them together with a recommendation and evidence
  for each. Record preexisting gaps or defects in the handoff and continue. Run task-required checks
  in full, tests included.

What the assistant does with a partial handoff depends on what it names:

| The handoff names | The assistant |
|---|---|
| No obstacle: work merely remains | Resumes the same session with a note that says so and lists the remaining work. No owner call. |
| The turn's time limit | Resumes the same session to continue. No owner call. |
| A run or decision reserved for the assistant | Does the run or makes the decision, then resumes with the result. |
| Review pending | Waits on the recorded units, then resumes the same session. No owner call. |
| A contradiction within the packet brief, including task versus live-test instructions | Resolves it and resumes with the corrected brief. |
| A run or decision reserved for the owner, or evidence that a requirement cannot be met as written | Takes it to the owner with the session's evidence and resumes only with the owner's result or decision. Never resumes against the unchanged requirement. |
| One specific step that failed | Resumes once if it can add something the session lacked (a fact, a pointer, a different approach). Otherwise, or if the same step fails again, takes it to the owner. |

The assistant sorts a handoff into these rows by what it says; that is routing, not judging a
review finding.

## Set up a packet

Use fastlane's setup and records in a folder beside the brief, for example
`/var/tmp/compressed/<project>-manager/packet-<name>/` (under `/var/tmp/<project>-manager/` on a
machine without `/var/tmp/compressed`), called PKT below. Create `progress.md`,
`deferred-tests.md`, `followups.md`, `notes.md` and an empty `waits` in **PKT itself** so fastlane's launcher
finds the packet as its lane folder. Define `live-test.md` from fastlane's template (spec-only
work follows its spec-only section). Use a working branch; keep any inherited uncommitted
candidate and save its resume copy before launching, as fastlane requires.

Write `PKT/config.json` (only `name` and `worktree` are required):

```json
{
  "name": "n1",
  "worktree": "/abs/path/to/worktree",
  "banned_text": "<regex for text the project forbids in commits>",
  "allowed_paths": ["src/"],
  "identity": {"name": "…", "email": "…"}
}
```

Either `"review_mode": "external"` or `FASTLANE_REVIEW_MODE=external` in the launcher's environment
forces external-contribution review. The packet defaults to `"auto"`, which detects the mode
against `PKT/base` when neither switch is set. Each launch row records `mode` and `mode_reason`.

Write `PKT/task.md` using [references/prompts.md](references/prompts.md) and keep fastlane's test
suspension with its exception for task-required checks. When the assistant relays an owner decision
to the session, it also adds it, in the owner's words and dated, to the task's `## Owner decisions`
section (owner, 2026-12-05), so every later turn and resume reads it.

## The loop: fastlane's order

Scripts here are in `scripts/`; `F` below is fastlane's `scripts/` folder. Use fresh review and
live-run output directories each round; keep earlier findings and judgments for re-review.

1. **Task and session** (fastlane steps 1–2): the assistant runs `scripts/session.sh PKT`, which records the base, stamps
   the meter and starts the one combined session. The first turn also saves the config SHA-256 and base contents under
   `${XDG_STATE_HOME:-$HOME/.local/state}/cfastlane/`, keyed by the packet's absolute path. A link in
   `$HOME/.local/state/cfastlane/` keeps the location available if `XDG_STATE_HOME` changes. Use
   `scripts/session.sh PKT --restamp REASON NOTE_FILE` on a resume to replace the stamp and record why.
   Wait for each session turn with
   `scripts/session.sh --wait <deadline_seconds> PKT/turns/N/session`, starting at turn 1.
   Handle a content-filter exit before reading `PKT/handoff.md` and build exits.
   On a partial handoff, follow the table in "Stopping early" before anything else, whether or not the build also failed: some
   obstacles go to the owner before any resume. Otherwise, on a build failure, write a short note
   and run `scripts/session.sh PKT NOTE_FILE`, resuming the same session; wait on
   `PKT/turns/N/session`. Keep `FASTLANE_TESTS=on` on every resume within tests-back.
   Never start a separate implementer. The same session owns review and judgement across resumes
   before writing its final handoff. The default turn timeout is six hours
   (`CFASTLANE_TIMEOUT` overrides). This is a wall-clock limit, never a token limit.

   If the session stopped early or missed an obvious requirement, the assistant can set
   `CFASTLANE_REPAIR_XHIGH=1` on the resume for that repair, once per packet. The session records
   the effort in `turns/N/session/effort`, and the cost line in `brief-log.md` names the xhigh turn.
   New sessions and readers stay at high.

   For quota balancing, `CFASTLANE_ENGINE=claude` on the first turn runs the session on Opus
   (`claude-opus-5-5`, effort high, `claude -p`) instead. It is off by default, and resumes keep the
   first turn's engine. Exit 4 below is codex-only: a Claude refusal or limit line is an
   ordinary wait result. After a review launch the session continues authorized independent work.
   It never polls for a reader, judge or bot in a development turn. When review is pending and no
   independent work remains, the session writes a `Review pending` line in `PKT/handoff.md` with the
   output folder, unit names, exit paths and snapshot commit, and ends with `HANDOFF: partial`.
   The assistant waits outside the turn and resumes the same session to collect those readers.
   The session wait uses fastlane's exit codes and adds exit 4 (`CONTENT_FILTER`). On the
   first filter stop, resume the same session once with a plainly worded note. If the resume
   also exits 4, move the packet and its existing work to fastlane with an Opus manager.
   The assistant does this directly and tells the owner in one line.
   The assistant may append to `PKT/notes.md` during a turn. The session reads it before each
   review round, each repair and its handoff. The assistant may also edit the worktree itself,
   carefully, and tells the session through `notes.md` or the next resume note. For an urgent
   change, stop the session unit with `systemctl --user stop UNIT`, then resume with a note. A wait
   exiting 1 after that stop is expected.
   While a turn runs, use delegate-to-manager section 4's silence check. Watch the turn's `err`
   for progress and diagnostics on either engine. For Claude, also watch
   `~/.claude/projects/<encoded worktree path>/<session ID>.jsonl`. To encode the absolute
   worktree path, replace every character outside `A–Z`, `a–z` and `0–9` with a hyphen.
   `scripts/meter.py` uses that same path rule. The launcher writes Claude's session ID to
   `err` and sends its final answer to `answer.md`. After 30 quiet minutes, inspect the
   turn before deciding whether to stop it.
2. **Review** (step 3), by the session, once the candidate is complete (see "Stopping early"):
   Before each review, put the required check commands and exits for its candidate in
   `PKT/handoff.md`. Refresh checks a repair can affect before re-review.
   `F/make-diff.sh WORKTREE BASE PKT/diff.patch`, where BASE
   is the commit in `PKT/base`. Fill `PKT/review-brief.md` from the fixed template in our
   references; never reword reviewer instructions or P0–P3 lines. `scripts/review.sh PKT` checks
   the fixed instructions and Report section against fastlane's source, and compares the brief's
   diff and SHA-256 with a fresh `make-diff.sh` from `PKT/base` before any reader starts. It records
   the launch in `PKT/review-launches.jsonl` once fastlane confirms a reader started, including
   when the launcher is interrupted during a later seat. Each row includes both launchers' entry paths,
   resolved paths and SHA-256 digests, the snapshot commit and the hash of the frozen reader brief.
   The launch record includes the weekly Codex quota. A busy grok, neon or fable gets an `OUT/<seat>-busy` marker, and any other busy seat blocks the launch.
   The matching launch receipt is saved under `$HOME/.local/state/cfastlane/review-briefs/`.
   For a full patch named differently from `PKT/diff.patch`,
   name it in the brief and pass `--diff DIFF_FILE` before the seats. Readers use the frozen inputs
   in the review output while the working checkout stays available for edits.
   For a re-review, first run `scripts/review.sh PKT --out OUT --tag TAG --prepare-delta` with
   the same full diff option as the launch. It verifies the current patch, builds both trees
   from the packet base using the previous launch's saved patch, and prints the delta path.
   Put that path on the fixed brief's delta line. Start the review with the same options and
   without `--prepare-delta`. The launcher checks the reference, saves the verified full patch,
   and records the delta path and SHA-256. Restore a missing or changed saved patch from the
   packet backup before re-reviewing. A retry on the same candidate keeps its existing delta.
   The session runs it; the shared launcher launches opus and sol and probes grok and neon.
   Let `<review-output>` mean this launch's output: `PKT/review` on the packet's first round.
   Use fresh `--out` and `--tag` for every later launch, including a new stage's first round.
   The assistant waits with `F/wait.sh <deadline_seconds> <recorded-seat-directories...>` outside
   the development turn. Resume the session for judgement when the required seats answer.
   Collect launched grok and neon readers as their answers arrive, leaving another pending
   handoff if an extra is still outstanding when the session runs out of independent work.
   Read `<review-output>/grok-missing` and `<review-output>/neon-missing` if present. Never use an earlier round's exits.
   astra and fable are seated only when named; to add both, name every seat:
   `scripts/review.sh PKT opus astra sol grok neon fable`. Fable is optional for judgement.
   `session.sh` names the packet's seats in the session's prompt: fastlane's default, or `FASTLANE_SEATS` when set (off by default; opus and astra or sol required), for example `FASTLANE_SEATS="opus sol grok"` for quota balancing or `FASTLANE_SEATS="opus astra sol grok neon"` to add astra. The failed-seat rule covers only the seated ones.
   Fastlane's neon seat (`agy`) is probed and reported missing like grok, and never counts toward the failed-seat rule's two. It reads what the other seats read, with no setting, and agy itself refuses the hidden `~/.*` no-read locations (fastlane's neon row).
   For a failed seat's one retry, run `scripts/review.sh PKT --out PKT/review-retry-N
   --tag <fresh-tag> <seat>` and record that output directory for the assistant. Keep active
   seat directories in place.
3. **Judge** (step 4), by the session: follow fastlane's judgment rules and round caps and write
   `PKT/judgement.md` each round. Apply fastlane's [same-user tampering rule](../fastlane/SKILL.md#the-loop)
   when judging severity, repairs, follow-ups and the cap exception for checks. Apply its deferred-tests
   and follow-up rules. Batch owner calls under "Stopping early" and resume with their decisions.
   Repair accepted P0/P1 as fastlane requires and write the handoff for the assistant to commit when
   the cap calls for it.
   When a fix needs re-review, keep the old review and judgment and make the new full diff.
   Use the launcher's `--prepare-delta` with fresh `--out` and `--tag` values and re-review
   using fastlane's earlier-findings and follow-ups rules.
   Start judgement as soon as the required seats under that `--out` answer. Read extras before the
   next launch or final handoff and rewrite the judgement if a late extra finds a P0/P1.
   No commit yet.
4. **Commit** (step 5), by the assistant: read the handoff and final review round; unresolved owner
   calls return to the owner.
   Read the handoff's last line, and if it gives a count, read those `[cap]` entries in
   `PKT/followups.md` before running `close.py` and give the count in the cost and merge reports.
   Run `scripts/close.py PKT check`, inspect the scans, then `scripts/close.py PKT commit`.
   Both rerun `make-diff.sh` from `PKT/base` before staging and require the recorded review SHA-256 and
   a successful exit with a nonempty review answer from every required seat in the matching panel's output
   folder. Close uses the resolved `make-diff.sh` recorded for that panel and refuses if the copy is missing
   or its SHA-256 has changed. Older launch rows use the installed script with a note.
   Close also names and refuses any active unit or missing exit file across the packet's review launches,
   including extras. After all units in a launch end, use fastlane's snapshot cleanup command for that output.
   Close checks the launcher paths and hashes, launch receipt and brief snapshot, and notes launcher changes since
   review. It refuses launchers inside the worktree or packet and prints a note when an unstamped packet has a legacy launch row.
   Close refuses changes to the stamped config or base and a missing stamp or locator for a stamped packet.
   Legacy packets without a stamp get a note.
   Launch a fresh full panel for admission when a required seat's answer came only from a seat retry.
   They use a scratch index to ensure the patch would produce the same tree Git stages.
   Close remembers the packet ref before Git stages and commits in the worktree as usual. It
   records a candidate only when that ref advances to a commit whose first parent and tree match
   the expected HEAD and reviewed tree. If the ref does not advance, close reports where HEAD
   points. On a mismatch it reports both trees and parents. It restores the original ref with a
   guarded update if the rejected commit's only parent is the expected HEAD and no Git operation
   was in progress. The update preserves the index and worktree. If restoration is ineligible
   or fails, close prints the conditional undo command for the packet ref. A post-commit hook can
   run before close detects a mismatch.
   A refusal calls for a fresh diff and delta review. If the rules already allow a commit
   without a matching cfastlane review record, pass `--allow-unreviewed REASON` to close. It prints
   and records the reason, time and hashes in `PKT/review-overrides.jsonl`. Close checks the resulting
   commit against the tree the scans saw when using this override.
   It blocks banned text, disallowed paths, a session that committed by itself and, before
   anything is staged, any submodule (nested ones too) with uncommitted or untracked files. After a live
   failure, repairs build on its last candidate; reviews still cover the packet from its base,
   with re-reviews focused on the delta.
5. **Deploy and live test.** Follow [fastlane's step 6](../fastlane/SKILL.md#the-loop) and the packet's
   `live-test.md`, with full-run output under PKT. Keep the packet worktree at the tested commit and preserve
   the reviewed `PKT/diff.patch` until `scripts/receipt.py PKT <summary and exit files>` writes
   `PKT/manifest.json` after the run, then keep that receipt with its evidence for close-out.
6. **Close out**: follow fastlane's end-of-lane records, stops, follow-ups and cleanup. After the
   live test is perfect (or spec writing is done), bring tests and checks back as fastlane says:
   update the task to lift its test ban and include the no-change handoff, then resume with
   `FASTLANE_TESTS=on scripts/session.sh PKT NOTE_FILE`. Record the suite result. If tests-back
   is complete, HEAD matches `PKT/candidate` (or `PKT/base` before the first commit), and
   `git status --porcelain --untracked-files=all --ignore-submodules=none` succeeds with empty output,
   finish the handoff without a new review or close.
   For the reviewed tests-back changes, run `scripts/close.py PKT check` and
   `scripts/close.py PKT commit` again before filing follow-ups. Both check the SHA against the
   recorded tests-back review. Any resulting product fix goes through
   review, script commit and live test again. Push, open a PR and merge only as the project's
   rules allow. When using GitHub, the assistant can run `scripts/closeout.py PKT open`,
   wait on the printed directories with `F/wait.sh`, and run `scripts/closeout.py PKT land`
   once the configured gate and the bot watch pass. Relative executable paths in `gate_command`
   run from the gate's checkout. Read the gate exit and output first.
   With an absolute `detached_state` path in `config.json`, open [detached-run holds](../fastlane/SKILL.md#detached-runs)
   block new merge requests. Land a repair with `scripts/closeout.py PKT land --repairs ID[,ID...]`
   using the open hold IDs this PR repairs. Any other hold for the receiving repository still blocks.
   Stop the detached-run watcher before running or resuming the repair landing. Once `land` confirms
   the merge, it releases the named holds. Restart the watcher for pending runs after `land` returns.
   Where the project has no standing merge approval, get the merge decision before calling `land`.
   It calls [gate-and-merge](../pr-with-codex-bot-review-merge/SKILL.md#normal-merge).
   Quote the saved gate verdict and observation window in the merge report. After the
   post-merge gate, keep follow-ups under [fastlane's filing rule](../fastlane/SKILL.md#file-follow-ups)
   and run `scripts/closeout.py PKT file` for a tracker PR backed by a tracked Beads export.
   Follow the project procedure for other trackers. See [closing commands and configuration](references/closeout.md).
   Packets already following the project's manual close-out can continue that procedure.
   Run `scripts/meter.py PKT --cost-line --assistant-transcript FILE` with the assistant's Claude
   transcript and put the line in `brief-log.md`. Report the result, findings and missing seats.
   Give the owner the cost only when asked (owner,
   2026-12-05).

Use fastlane's wait record and busy check unchanged: session and review units are `other`, and
nothing about naming the lane folder a packet changes the guards. Set `FASTLANE_MANAGER` to the
assistant's name for recorded waits. `wait.sh` takes seconds. Pass `3300` for 55 minutes. Use its
bounded polling and wait hand-off rules, re-arming on 124. Never override a busy deploy or live run.

## Measuring tokens

The meter only measures. It never stops, caps, checkpoints or warns. Give the owner the cost
only when asked. Run `scripts/meter.py PKT --cost-line` for one line with new tokens, total tokens,
turns and estimated USD for the combined session and each reviewer seat. Add
`--assistant-transcript FILE` for the assistant's Claude usage from `meter-start` through now,
or use `--until ISO_UTC` to give the end of the window.

`scripts/meter.py PKT` and `scripts/meter.py PKT --phase review` write the detailed session and
review JSON. They show uncached input (including cache writes), cached reads, output, new tokens
(uncached input plus output), total tokens (new plus cached reads), model calls and costs.
When a Codex rollout has per-response records, the meter counts and prices those records. Older
rollouts use increases in the cumulative counter. The legacy JSON totals preserve the last
snapshot. If it misses a response, the cost line shows both the response and snapshot token counts.
The meter selects the combined session by its recorded ID and keeps it out of the review totals.
Keep `review-start` and the review folders to include earlier rounds. Launched seats without usable
transcripts and seats whose probes failed are named separately. Costs use the dated token-ledger
prices file (`--prices FILE` overrides it). Missing model rates are listed as unpriced.

`scripts/meter.py --claude-transcript FILE --since ISO_UTC` still reads a single Claude transcript.
For other assistant transcript formats use the project's token ledger. Memory, disk, wall-clock
and project quota limits still apply as in fastlane.

## When not to use it

Use fastlane when the scope is open-ended or needs several managers. A bounded packet can repeat
its deploy-and-live-test loop with the same session. If a few edits suffice without a lane, do them.
