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

**Merge admission**:
A clean checkout at the reviewed and gated PR head, green required CI and resolved human review threads.

**Gate**:
A command that proves the repo is healthy, judged by its real exit code.
_Avoid_: check, build, CI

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
