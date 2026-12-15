# Skills

A collection of Claude Code and Codex skills, installed by symlink into both tools.
Each skill is a `SKILL.md` plus optional `references/` and `scripts/`.

## Language

The [archive](archive/README.md) holds the former lifecycle and delegation vocabulary.

### Fleet supervision

**Round**:
In fleet supervision, one pass of the supervisor over every session (status, pane tails,
last messages), ending in a report.
_Avoid_: scan, sweep

**Watchdog**:
The out-of-session check that a round ran recently and that the supervisor is not blocked.

### Review and admission

**Decision panel**:
Independent readers answer the same question and rank the supplied options.
The shared launcher collects their ballots and reports the tally.

**Clearance**:
A review that found nothing on a specific tree. Attaches to that tree alone — a later
commit does not inherit it.
_Avoid_: approval, sign-off, green

**No pending evidence**:
The strongest thing a forge review bot's behaviour can establish: over a bounded window of
observation, nothing indicated an unfinished bot round or a finding left undispositioned.
Strictly weaker than Clearance — it is the absence of a signal, not the presence of a
verdict, and it says nothing about the moment after the window closes.
_Avoid_: clearance, cleared, approved, green, bot sign-off

**Gate**:
A command that proves the repo is healthy, judged by its real exit code.
_Avoid_: check, build, CI

**PR-level signal**:
A bot state attached to a pull request rather than to a tree. It moves to whatever head
exists when the bot posts it, so it may describe work done on a different commit — or no
work at all. Never evidence about a tree, however green it looks.
_Avoid_: green, passing, the check, bot approval

**Bot round**:
One cycle of a forge review bot examining a pushed head and the author answering it.
A round has no observable end — the bots emit no terminal signal — so its completion is
inferred, never read. See No pending evidence.
_Avoid_: review round, CI round

**Evidence**:
A command and its exit code, or a quoted line of output. Report the exit status
when describing the result of a check.
_Avoid_: verification, proof, confirmation

## Archived

On 2026-12-14 the owner retired the delegation and review workflows. The five skills now live in [the archive](archive/skills/).

- `cfastlane`
- `fastlane`
- `delegate-to-manager`
- `multi-reviewer-loop`
- `multi-reviewer-loop-delegating-edits`
