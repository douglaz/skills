---
name: delegate-to-manager
description: >-
  Direct or resume a project's delegated work. Use for "be my assistant", "launch the manager",
  "delegate this", "spawn a manager", "run the next bead through a manager" or getting work done
  "without filling my context". Supervise delegates and relay owner decisions. Use fastlane or
  cfastlane for the live-test workflow.
argument-hint: "[first task, e.g. 'triage the next bead']"
---

# Delegate to a manager

Three roles:

| Role | Who | Does |
|---|---|---|
| **Owner** | the human | makes the decisions |
| **Assistant** | you, the main session | directs: understands the work, plans the tasks, chooses what to hand off, supervises the delegates, works hands-on when that is quicker; keeps the brief and `state.md`, relays decisions, watches exits, decides boundaries, writes memory |
| **Manager** | a background agent per whole task, or several in one lane (section 1) | the repo work it is handed: reads, grills, triages, runs panels, edits, reviews, PRs |

Other delegates take smaller pieces: an implementer makes one bounded change in a worktree no one
else writes to and never commits, pushes or deploys (fastlane, cfastlane), and a subagent can do a
long read and return the conclusion.

The assistant runs on Fable (owner, 2026-11-19). Managers use the owner's session or standing
project choice (section 1, step 3): an Opus subagent or a sol manager, both at effort high.

**The assistant is a director, not a relay.** Owner, 2026-12-05: "I think the assistant should
understand what's happening. It's a smart supervisor/planner/director." Read whatever you need to
direct well: plans, diffs, judgement files, live-test evidence, spec text.

**Delegation is your choice for each piece of work** (owner, 2026-12-05: "Not a rule"). Where to
begin: bounded code changes go to an implementer in its own clone, long reads to a subagent, and
operations, plans and judgment stay with you. Delegating buys context hygiene and less repetitive
steering: every task starts in an empty manager context, so it reasons sharply, and inside a task
the manager keeps what it has learned. The file dumps, gate logs and skill bodies a delegate needs
land in its window, not yours.

**Hands-on work: any time, carefully.** You may edit the repo yourself, even a worktree a delegate
is working in, with no fixed rules for how (owner, 2026-12-05: "Edit any time, but carefully", "I
dont want to be rigid about it"). Tell the delegate through any channel the harness allows: a
direct message (`SendMessage`) to a subagent; `notes.md` or the next resume note for a session with
no mid-turn channel (codex and `claude -p` sessions, sol managers, cfastlane sessions). Whether
your own change gets a panel or the commit check (template, "Hard safety lines") is your call
each time (owner: "case by case").

## 1. Set up

1. **Orient lightly.** Find the repo, its tracker, its `AGENTS.md`, and the owner's memory entries
   for the project (grep `MEMORY.md`), and read what you need to direct the first task.
2. **Write the brief.** Fill in [references/manager-brief-template.md](references/manager-brief-template.md)
   and save it as `manager-brief.md` where the template says: in a new folder under
   `/var/tmp/compressed` when that folder exists, and under `/var/tmp` on a machine without it. Never
   use the scratchpad, which can vanish mid-session.
   - A machine with `/var/tmp/compressed` allows no new top-level `/var/tmp/<name>` folders. The
     same choice applies to every new folder a manager or lane makes under `/var/tmp`: put it
     under `/var/tmp/compressed` when that folder exists, otherwise directly under `/var/tmp`.
     Databases, VM disks and other heavy random writes go under `/var/tmp/fast` instead where it
     exists. Folders that already exist keep working where they are.
   - Keep it lean. It points to files and skills and never restates them. Memory files are read
     **per activity** through the table in the template, not all up front. A manager told to read
     every memory file up front used about 110k tokens before it started work.
   - Write `state.md` beside it from the template's last part: what is live and what is next. Only
     you rewrite it (section 2).
   - Copy the project's **hard safety lines** verbatim from memory or CLAUDE.md: production systems
     not to touch, what must be redacted from public repos, and how credentials are fetched.
   - In a public repo, keep the template's **commit check** line and write its small config beside
     the brief (owner, 2026-12-05). You can switch it off for a task by deleting the line.
   - Set the **merge lane**. At the start of every session, ask the owner whether to run the drain
     lane (section 3), with "off" as the first option. Skip the question on a project in production:
     the lane stays off unless the owner asks for it. If memory records a rule about who merges,
     quote it in the question. The answer lasts for this session only: put it in the brief, never
     in memory, and never carry it over from an earlier session.
3. **Spawn the manager.** There is no default manager. If the owner named one in this session, or a
   memory rule records their standing choice for this project, use it and say which in one line.
   Otherwise ask with `AskUserQuestion`, no option marked recommended: an Opus subagent or a sol
   manager (section 7). Put the choice in the brief.
   At a task boundary, before spawning or resuming the manager for the next task, move finished
   packet and stage notes from the brief to `brief-log.md`. Keep live status in `state.md` and
   retain the brief's "Owner decisions in force" section, hard safety lines and information needed
   to resume.
   Before each spawn, resume or clear, record the byte count of `manager-brief.md` in `brief-log.md`
   as the [template](references/manager-brief-template.md) describes. Over 32 KiB (32768 bytes),
   include a warning with the reason it stays that large. Start or resume at any brief size.
   Never replace a manager because of brief size or stop one mid-task for that reason.
   For an Opus manager, use the Agent tool with `subagent_type: general-purpose`, `model: opus`,
   `effort: high` and `run_in_background: true`. Pass the effort explicitly: left out, the manager
   inherits the session's default, which may be `xhigh`. The prompt says: read the brief first and follow it all session, then
   gives the task in one or two sentences and names the skills the role needs. The manager loads
   them at the start of the task; a sol manager gets each one's `SKILL.md` path. Use a fresh agent,
   not a fork: a fork inherits your whole context, which defeats the purpose. For a sol manager,
   spawn it as section 7 says.
4. Tell the owner in a few lines how the split works, then wait for the notification. Never predict
   or invent what the manager will report.

**Several managers in one lane.** A lane can run managers side by side, one per role (for example
product, tests, devices). Each brief carries the manager's role and names the **lead manager**.
- The lead manager alone merges, deploys and promotes. The others hand their results to it.
- A manager messages a peer only to hand off work or ask a question, and adds one line to
  `brief-log.md` for each message.
- Decisions, launch requests, spend and P0/P1 findings go to the assistant, never peer to peer, and
  so does anything for the owner.
- Each manager is still one task's manager: section 3's boundary and replacement rules apply to it
  alone.

## 2. Relay loop

The manager ends each turn with exactly one of three things: a **question**, a **report**, or a
**wait**.

- **Mid-turn news.** A delegate that can message mid-turn (a subagent, through `SendMessage`) sends
  news that needs no decision that way while it keeps working (owner, 2026-12-05). A question that
  needs a decision still ends the turn. Keep the messages to real news, since each one wakes you.
- **Early stops.** Every delegate's brief carries the named-obstacle stop rule (template, "How to
  talk back"). You judge what to do with each stop: do the reserved run, decide, take it to the
  owner, or resume with the remaining work. cfastlane's routing table stays in cfastlane.

**A question.** Before you put it to the owner:
- In fastlane, relay the manager's batch of owner calls together with a recommendation and
  evidence for each. The checks below apply to each call.
- **Already settled?** If a recorded decision answers it (an ADR, a memory feedback rule, the standing
  workflow, an earlier answer in this session), answer it yourself. Tell the owner in one line which
  source settled it, so they can overrule you.
- **Technical, but no panel yet?** If the question turns on technical mechanics (how requirements
  interact, crash or concurrency semantics, the formal model, wire or schema shape, what a text
  actually forces), send it back to the manager and have it run the panel first. Questions of
  preference, scope, priority or cost go straight to the owner.
- **Otherwise, put it to the owner:**
  1. a short story in plain terms of what goes wrong;
  2. then `AskUserQuestion`, with the recommended option first;
  3. then the IDs it rests on.

  Leave out SHAs, gate output and retries unless something failed.
- **Panel results:** relay them faithfully, never polished. Give which option each reader picked and
  its strongest argument, plus any claim of yours or the manager's that a reader broke.

**A report.** Give the owner the outcome in one sentence, then a handful of bullets at most: what
changed, what's next, and what they must decide. Give more detail when they ask.
- After the owner has been away, open with what is live, what went wrong and what needs them.
- Relay a manager's inference as a reading ("a reading: …"). Give a cause only once a manager has
  shown evidence for it.
- Every delegate report names any commit that landed after its panel last read the code: the
  reviewed commit, the final tip and what changed between them. You decide whether that needs
  another look; there is no forced re-review (owner, 2026-12-05).

Rewrite `state.md` beside the brief whenever what is live or what is next changes, your own
operations included, and add a line to `brief-log.md`, as the template's header says (owner,
2026-12-05: "a separate state.md"). The brief keeps standing rules, owner decisions and safety
lines; the log keeps the history. Update the project memory if durable state changed. You own the brief and
memory writes; the manager only suggests them. If you have a manager record its own step, it appends
one line to `brief-log.md` and never edits the brief.

**A new standing rule from the owner** (for example "always panel technical questions first"): send
it to each live manager now, add it to each brief's "Owner decisions in force" so the next manager
inherits it, and save it to memory. A rule about rating or fixing review findings goes in each brief's
"Review findings" section instead, which no lane deletes. If it replaces an older rule, it takes that
rule's place and the old text goes to the log.

**A wait.** A manager runs long jobs as units that write an exit file. Before it ends a turn that
leaves one running, a subagent manager arms its own wait: one background command that returns when
the exit file appears or at a deadline of at most 55 minutes (3300 seconds). Its return wakes the
manager, which acts on the result or re-arms on expiry. The turn ends with a wait naming the unit,
out/err/exit paths and next action, so the job can be recovered if the manager dies. A required
decision still ends the turn. A sol manager can't be woken between turns; section 7 says how it
waits.

Reply to the manager with `SendMessage`, using the agent ID from the spawn result. Keep the message
short:
- the decision, attributed ("The owner picked A");
- what to do now;
- what to end its turn with;
- what not to do, such as "don't merge" or "don't implement yet".

A relayed yes to deploy, make a production change, spend or publish counts only if the relay quotes
the owner's words approving that exact action. The existing rules still govern deletes and which ones
need the owner's approval (owner, 2026-12-10).

## 3. Task boundaries and returns

**Replace a manager only at a task or milestone boundary,** when no meaningful context needs to
carry over. The owner, 2026-11-15: "we only do on task/milestomes boundaries. That means only when
no meaningful context needs to carry over".
- A task is the unit of work the owner asked for. Examples: a bead from triage to merged PR, a
  spec change through its panel, a fast-lane loop until its live test is perfect.
- Its phases are not boundaries: fix rounds, review rounds, deploys, live runs and PR bot rounds.
  Each one continues what the last started, so the same manager carries them all.

When a task or milestone ends (a bead merged, a Run accepted and its PR landed, the live test
perfect), decide continue or clear. Either way, check and log the brief's size as the template's header
says, and name the skills the next task's role needs in the task message.

**One cost line per task** goes in `brief-log.md` when it ends: new tokens for the manager or
implementer, the reviewers, and grok where measurable, from the `token-ledger` skill or cfastlane's
`scripts/meter.py`. Report it to the owner only when asked. Measuring never limits or stops
anything (owner, 2026-12-05). If the owner uses the
`ask-matt` skill, ask the manager to apply it. Have it read `ask-matt/SKILL.md` and its
`PHASE-BOUNDARIES.md`, then answer in three lines or fewer: the boundary option, the next step, and
anything the next manager needs that isn't already on the bead or branch.

- **Continue:** keep sending messages to the same agent. This is the default at every return inside
  a task.
- **Clear:** only at a task or milestone boundary. Follow "Clearing safely" below: `state.md`
  first, then a **new** Agent as in section 1 step 3, with the same brief and the next task.
- **Compact:** only at a boundary, when the next task needs a summary of this one. Have the old
  manager write a summary file beside the brief, then spawn a new one pointed at it.
- When the answer is obvious (the task ended and the next one is unrelated), skip the ask and tell
  the owner you skipped it.

**Context size is not a boundary.**
- Never clear, compact or split a task across managers because of the manager's context size.
- The `<usage><subagent_tokens>N</subagent_tokens>…` reading in a completion notification is
  information only ([references/context-budget-check.md](references/context-budget-check.md)).
  Report it when the owner asks about cost.
- Near the hard window, auto-compaction does its job. Don't hand one task to "one step per manager"
  to keep each small: the re-reading costs more than it saves, and the working context the next
  step needs is lost.

**A manager that stops mid-task** (a harness restart, a crash, a killed process):
- Resume it with `SendMessage` first; its transcript keeps its context. For a sol manager, start a
  `resume` turn on its thread (section 7).
- If the resume is refused, spawn exactly one replacement. A subagent stopped by a harness restart
  answers "was stopped and won't be resumed", so this is the usual case.
- Point the replacement at the brief, `state.md` and the manager's own state file, give it the
  whole remaining task, and tell the owner in one line.
- So the manager keeps a short state file current at each return. It is crash insurance, not a
  handover routine.

**Clearing safely.**
1. The old manager's turn has ended and nothing can wake it: it has no background shell or Monitor
   still running, because their completion resumes it. If its own wait (section 2) is still armed,
   have it stop that wait first. Each unit it
   launched has finished or is named in its wait, with out/err/exit paths, and your watcher owns it.
   While a unit that writes to the worktree is still running, the new manager may
   watch it but must not edit that worktree. If ownership of a job is unclear, ask the manager
   rather than clearing.
2. Rewrite `state.md` beside the brief (replace it; the log keeps what happened) with:
   - a UTC timestamp and the phase;
   - the branch and base SHA, open tickets and decisions taken;
   - live units with their result paths, plus test results and blockers;
   - an open question with the owner's answer, and any questions the manager queued;
   - the next authorized action.

   Check a unit with systemd before writing "running", and take "done" from its exit file and
   `out`/`err` (section 4). A unit gone with no exit file is "unknown"; a stale note proves nothing.
   Then log the brief's size and check `state.md`, as the template's header says, before you
   spawn.
3. Spawn one replacement with the same brief, the session's merge lane unchanged, and a short
   continuation task: a new Agent as in section 1 step 3, never a fork, or for a sol manager the new
   spawn turn in section 7.

**Keep going in an authorised lane.** If the standing workflow already authorises the next step (for
example, triage marked a bead ready for implementation), start it, mention that you did,
and offer to hold. **Push and PR are always authorised:** once work is committed and reviewed, the
manager pushes its branch and opens the PR without asking, and you report the link afterwards. Never
hold that step for a yes. **Merging goes to the owner** unless the drain lane is on. Quote the merge
gate's verdict line in the question.

**Drain lane.** On a greenfield or pre-production project draining a bead backlog, the owner can
delegate merging too. The lane is off unless the owner turned it on when this session started
(section 1). The owner's go-ahead is the human merge decision `pr-with-codex-bot-review` asks for.
The manager takes each bead from base to merged PR, then ends its turn. It stops early on the
conditions in the brief's "Drain lane" section. After each merge, you:
- check scratch with `du` and free disk with `df`, and tell the owner if disk is low;
- give the owner one line with the PR, the bead, and `bot-gate`'s verdict, tip and observation
  window, quoted as the manager reported them;
- clear, and spawn a new manager on the next ready bead in the drain scope. That scope is what the
  owner asked for (an epic, a label, a list of beads), or every ready bead if they named none,
  excluding `review-nit` and `review-followup` unless the owner names them;
- don't ask in between.

A stop condition pauses the lane until the owner answers. The lane ends when the scope is empty,
when the session ends, or when the owner says "hold merges". On "hold merges", first set the brief's
lane to `owner` and delete its "Drain lane" section, then tell the live manager. The manager
re-reads the lane line before it starts each merge, so the hold stops every merge not yet started.
A merge sequence that is already running can still land. Check the PR's state and tell the owner
if it did.

## 4. Watching long jobs

- The phase's manager or its supervised launcher collects bot state and takes the
  next authorized step. A subagent manager waits on its own jobs as section 2 says;
  a sol manager waits as section 7 says. Return for a required decision or a completed phase
  too. Keep all gate, review and merge checks; waiting grants no new authority.
- Independently watch the manager's exit so its death cannot strand a child job.
  If it exits with an unfinished job, take over the job's watcher and resume from
  the recorded state. Watch the child directly when a sol manager returns a wait.
- For a manager unit, have that same watcher wake after 30 minutes without new
  output (`$D/out` mtime; count from launch if empty). Silence triggers inspection,
  not a stall verdict: read `err` and the tail of `out`. Use the running command's
  `item.started` event and any referenced launcher to find the child's unit, result
  paths and deadline; inspect that state before classifying the silence.
  If a bounded child wait explains it, keep watching the manager's exit and restart
  the 30 minutes at the child's result or deadline. Otherwise re-check `out` mtime
  just before stopping; if it changed, keep watching. If unchanged, stop the manager
  turn and confirm it has exited before taking over unfinished jobs' watchers and
  resuming from recorded state. Never start a replacement while the old manager can
  still act.
- **A running cfastlane turn** gets the same check (owner, 2026-12-05). Watch the turn's `err`
  for progress and diagnostics on either engine. For Claude, also watch its transcript, located
  by the session ID in `err` as [cfastlane](../cfastlane/SKILL.md#the-loop-fastlanes-order) describes.
  After 30 quiet minutes, inspect the turn before deciding whether to stop it.
- **Launching your own long jobs.** For long jobs, deploys and live runs, start from fastlane's
  `scripts/launch-unit.sh` and `scripts/wait.sh`; a starting point, not a rule (owner, 2026-12-05).
  `launch-unit.sh` works outside a lane; its lane guards switch on only under a folder with a
  `waits` file. Deploy steps stay project-specific.
- **Stall watch.** While a subagent manager's turn runs, keep one background wait on its output
  file (the path in the spawn result). Read the file's write time with `stat -L`, since the path
  is a symlink. The wait alerts after 30 minutes without a write and has a deadline of 55 minutes.
  A manager whose turn ended on its own armed wait (it has a line in the wait record) is not
  stalled. On any other alert, look at the end of the output file for a tool call with no result.
  If there is one, it is a permission prompt: tell the owner, and leave the manager running.
  Otherwise message the manager and re-arm. Replace it only when its process is gone, as
  section 3's "A manager that stops mid-task" says.
- **Wait record.** A lane can keep one small file of armed waits, one line each:
  `manager | unit | exit path | deadline` (fastlane's launch-unit.sh writes it). Read it at every
  manager notification and whenever a recorded deadline has passed, and flag two cases to the
  line's manager: the exit file exists (the job finished and nobody is waiting on it), or the
  deadline has passed with no exit file (unknown: a reboot, or the unit is gone).
- The assistant uses one event-driven wait on Runs, jobs, watchers and manager
  units, with a deadline of at most 55 minutes (3300 seconds), for a terminal result
  or an action someone must take. That wait also returns at the earliest deadline in the wait
  record, and on its return you read the record. Re-arm on expiry; keep a wake-up that only re-arms
  short. If a watcher expires or dies, re-arm it or explicitly hand off supervision.
  Read any supplied watch script before running it.
- **Keep a wakeup armed through the usage-limit reset.** When a turn arrives with a "Usage limit reached"
  grace notice, arm one wakeup before you end the turn. Each armed wait has a deadline of at most
  55 minutes (3300 seconds). This cheap poll is the one exception to the notice's "don't start long
  work". Use a Bash `run_in_background` loop that polls
  `env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW claude -p "/usage" </dev/null` every few minutes until its `Current session` line (the 5-hour
  window, not the weekly ones) reads under 100% used or the wait's deadline arrives, or use a
  scheduled wakeup. On Claude Code 2.1.293 that call exits 0 with the line on stdout and nothing on
  stderr, and it still answers while the session is capped. Take the reading, not the advertised
  reset time, which has come back hours early. An individual wait need not outlive the reset:
  re-arm the wakeup on every expiry until the poll sees the drop. Stop re-arming six hours after
  the notice (one window plus margin) and report the last reading. One night several sessions
  wrapped up under the notice with nothing armed, and sat idle about 12 hours past the reset until
  the owner typed.
- **Every terminal state needs a line,** including "unit gone, no exit file". Silence is not success.
- **Read the result from systemd when unsure.** If an exit file looks wrong, read the unit's result
  with `systemctl --user show <unit> -p LoadState -p Result -p ExecMainStatus` and from its `out`
  file. Trust `Result` only beside `LoadState=loaded`. A `--collect` unit is unloaded once it exits,
  and `show` then prints `LoadState=not-found`, `Result=success` and `ExecMainStatus=0`, even for a
  unit that failed. Then `out` and `err` are the only record.
- When a fallback wait ends, send the manager the result and the next instruction.
- The owner sees one short line per meaningful event. Report a round starting over, or an exit;
  don't narrate probes. An event that changes nothing gets one line at most, usually none.

## 5. Owner-only skills

Some skills carry `disable-model-invocation: true`: the mattpocock `triage`, `grill-with-docs`,
`ask-matt`, `implement`, `to-spec`, `to-tickets`, `wayfinder` and `handoff`. The Skill tool refuses
them for any agent.
- Do **not** ask the owner to type them into your session. That loads the skill body into your
  context, and the owner rejected it because the phase must start in an empty context.
- When the owner asks for one, the manager finds its `SKILL.md` (for example with
  `find ~/.claude/plugins/cache ~/.claude/skills -path '*/<name>/SKILL.md'`) and follows it. The
  owner's request is the invocation. The brief says the manager never starts one on its own initiative.
- Skills without the flag (`grilling`, `domain-modeling`, `code-review`, `tdd`, the PR skills) are
  invoked normally with the Skill tool. To settle questions, grill through `grill-with-docs`, not
  bare `grilling`: the owner's standing rule is the invocation, and its `SKILL.md` calls `grilling`
  and `domain-modeling`.

## 6. Don'ts

- **Don't let the manager talk to the owner.** It never uses `AskUserQuestion`. For owner decisions it
  ends its turn with the question or the fastlane batch, as the brief's "How to talk back" says.
- **Don't relay a denied tool call as a workaround request.** If the manager reports a refusal, bring
  it to the owner.
- **Don't quote the manager's internal agent ID, thread id or transcript paths** to the owner.

## 7. A sol manager

When the owner chooses a sol manager (section 1 step 3), it is codex `gpt-6.2-sol` at
`model_reasoning_effort=high`, run through the codex CLI, because the Agent tool only runs Claude
models.

**Every turn is a `systemd-run --user` unit.** A turn can take hours, and a Bash
`run_in_background` command is stopped at its timeout and with the session. Use one directory and
one unit per turn, and give every turn on a thread the same `<repo>` working directory:

```bash
# First write the turn's prompt to <scratchpad>/turn-prompt with your file-writing tool.
# V is built in steps so the command text names no top-level /var/tmp folder.
C=$(command -v codex); V=/var/tmp; [ -d "$V/compressed" ] && V=$V/compressed
mkdir -p "$V/manager-units"; D=$(mktemp -d "$V/manager-units/<repo>-$(date -u +%m%dT%H%M)-XXXXXX"); echo "$D"
cp <scratchpad>/turn-prompt $D/prompt
systemd-run --user --unit=manager-$(basename $D) --collect --expand-environment=no \
  --working-directory=<repo> -E PATH -p KillMode=mixed -p TimeoutStopSec=120 \
  -p MemoryMax=16G -p MemorySwapMax=0 -p OOMPolicy=continue \
  -p "StandardOutput=file:$D/out" -p "StandardError=file:$D/err" \
  -p "ExecStopPost=/bin/sh -c 'printenv SERVICE_RESULT EXIT_CODE EXIT_STATUS | xargs > $D/exit.tmp && mv $D/exit.tmp $D/exit'" \
  "$C" exec <resume> --json --dangerously-bypass-approvals-and-sandbox \
  -m gpt-6.2-sol -c model_reasoning_effort=high -o "$D/report" <thread_id> "$(cat "$D/prompt")"
```

- **Spawn:** leave out `resume` and `<thread_id>`. The prompt is the one from section 1 step 3.
  Write it with your file-writing tool, never by an `echo` or unquoted heredoc: messages carry
  backticks and `$`, and `"$(cat …)"` passes them to codex literally. The
  thread id is in the first line of `out`, `{"type":"thread.started","thread_id":"…"}`. Save it
  beside the brief.
- **Relay:** where section 2 says `SendMessage`, start a `resume` turn with the thread id and your
  message as the prompt. Log the brief's size before each `resume` turn as in section 1 step 3.
- **Clear:** section 3's "Clearing safely" steps; its step 3 is one new spawn turn with the same
  brief and the next task.
- **Watch:** the assistant watches `$D/exit` and the silence trigger in section 4
  with one watcher, using deadlines of at most 55 minutes (3300 seconds), and re-arms
  on expiry. For waits expected within about an hour, the manager uses one bounded
  command per chunk, returning within 270 seconds (4.5 minutes), and re-arms until
  the result arrives. For a longer wait, it ends its turn with
  a wait naming the unit, out/err/exit paths and next action. The assistant watches
  it and answers with a `resume` turn carrying the result. The assistant also takes
  over unfinished jobs if the manager unit exits. `success exited 0` means `$D/report` holds the turn's last
  message, which is the manager's question, report or wait. Anything else: read `err` and the tail of
  `out`, and tell the owner. A fresh start prints `Reading additional input from stdin...` on `err`;
  that is normal, since a unit's stdin is already null. Stop a turn with
  `systemctl --user stop manager-<dir name>`.

What differs from the subagent:

- **No messages mid-turn.** The thread only reads input when the next `resume` turn starts, so
  never start a turn while the previous one runs. A new standing rule (section 2) goes into the
  brief at once and into the next `resume` message. A turn prompt never asks the manager to edit the
  brief; to record a step it appends one line to `brief-log.md`. When the brief changed since the
  thread's last turn, the next `resume` message says to re-read it and names what changed. "Hold
  merges" (section 3) still works, because the manager re-reads the brief's lane line before each
  merge.
- **No Skill, Agent or AskUserQuestion tools.** Codex uses a skill when the prompt or brief names
  it, from `~/.codex/skills`, where `install.sh` installs this repo's skills. For any other skill,
  including owner-only ones (section 5), give the path to its `SKILL.md`. Steps a skill runs as a
  Claude subagent, such as panel readers, run as `env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW CLAUDE_CODE_PROMPT_CACHE_TTL=5m claude -p` or `codex exec -c model_reasoning_effort=high` commands instead.
  Don't add `--no-session-persistence` to a `claude -p` reader: it leaves no transcript, and the
  `token-ledger` skill then can't count the reader's spend.
- **No sandbox and no deny list.** The bypass flag is required, because sandboxed codex cannot reach
  the nix daemon socket and cannot run gates (rloop-spec `AGT-10`). The brief's hard safety lines are
  its only fence. The brief's other rules hold as written, including how it asks questions,
  no owner-only skill on its own initiative, and the bounded waits and
  longer-wait handoff above within the authorized phase.

Checked on 2026-11-25 with codex-cli 0.172.0 and `gpt-6.2-sol` at `high`. The start and resume
units both exited 0 and reported the same thread id. The resume recalled the literal text from the
start, including backticks, `$(…)`, `$HOME`, quotes and `%n`. See the
[check record](references/sol-manager-check.md#recheck-2026-11-25).

Checked on codex-cli 0.164.0, 2026-10-25, with trivial prompts: a start and a resume turn, both run
directly and as units like the one above, exited 0. Each resume reported the start's thread id and
recalled a word given in the start turn. The non-JSON resume banner and the start turns' session
files under `~/.codex/sessions` record `gpt-6.1-sol` with `xhigh` effort. With the unit line from that check,
a start and a resume whose `$D/prompt` held backticks, `$(…)`, `$HOME`, quotes and `%n` echoed
them back unchanged. The commands, streams and
results are in [references/sol-manager-check.md](references/sol-manager-check.md).

*Amended 2026-10-31: the owner requires exactly `model_reasoning_effort=high` for every
codex manager turn. Running turns keep their current setting until they restart. The
2026-10-25 check above records the earlier `xhigh` invocation; it is not a check of
the amended command line.*
