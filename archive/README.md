# Archived skills

Nothing under `archive/` is installed by `install.sh` or run by `./check.sh`. It is kept
for reference only.

Archived on 2026-09-17 because the lifecycle machinery grew too complex to keep honest:

- `skills/drive` — the phase-machine meta-skill, its `drive-status` detector and tests
- `skills/orchestrating-with-rb-lite` — rb-lite implement/review loop and harden-until-clean
- `skills/rb-lite-backlog-drain` — the serialized one-bead-per-branch drain
- `skills/testing-with-rb-lite` — rb-lite as a test/gate author with independent runs
- `DRIVE.md`, `docs/adr/`, `docs/specs/` — the last drive record, its ADRs, the E3 plan and probe

The original JSONL recovery procedure is preserved in [step 11 of the archived
drain skill](skills/rb-lite-backlog-drain/SKILL.md#backlog-step-11).

Archived on 2026-12-06 because the plan, polish, and audit pipeline is retired.
No replacement has been decided.

- `skills/plan-to-beads-transfer`
- `skills/bead-polish-loop`
- `skills/second-model-bead-audit`

The delegation and review workflows retired on 2026-12-14. See the
[former skill descriptions and terminology](old-process.md). Shared executables
and their active tests now live under [scripts/units](../scripts/units/).
