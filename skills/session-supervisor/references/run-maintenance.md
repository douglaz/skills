# <project and stage> — maintenance

RUNDIR is <run directory>. Work in `RUNDIR/repo` on <branch> from <base>.
Read <project instructions, plan and spec pointers>. Respect <owner decisions and landing authority>.
Use <tracker and in-scope issue IDs or filter>. Leave unrelated issues alone.
Use <toolchain command> with <quick gate and base> and <full gate>.

## Two-tier review

- Pass 1 reads the build notes, branch diff and filed bugs. Confirm each bug by
  inspection or a failing test and close disproved findings with a reason.
  Fix real P0s and P1s and file P2s and P3s as non-blocking tracker items.
  Hold landing for an open P0. Escalate it to the owner when it affects live
  production or real funds, needs an owner-only step, or cannot be fixed.
  Keep any simplification tied to maintenance scope. New features are out of scope.
- Any Pass 2 after `fix1` verifies only Pass 1's P0/P1 list and its regression
  checks. File any newly noticed style or wording nits as tracker items and
  proceed with landing once the blockers and gates clear.
- If `sol` fails `fix1` on the same failure, route `fix2` to `astra` or `opus`.
- Run maintenance after every milestone until the project has had three runs.
  Where the owner has approved a risk-tiered cadence, skip maintenance on slices
  below 150 LOC and batch it every three to five milestones on mature internal
  projects. Run maintenance before opening PRs for published or production code,
  including money-path code. For upstream contributions, have the designated
  reviewer read the exact diff and text before posting.

## How to work

- Before editing, check the quick gate's selection for the planned paths. If it cannot select
  them, repair only their selection first, without dropping or weakening checks. Commit that
  alone and run one full gate on it. Exit 124 never passes.
- Pin any read-only, Explore or diff-summary subagent to `haiku` or `sonnet`.
- Fold tracker changes into the corresponding code commit. Standalone
  `chore(beads):` commits are prohibited.
- Commit in small steps with the quick gate passing on each. Run one full gate at a time.
  Run the full gate on the exact final commit and record its exit status.
- Use the project toolchain above throughout. Start full gates, long suites and long builds
  through `<install>/scripts/units/launch-unit.sh --kind other NAME DIR -- CMD`.
  Wait once per check with `<install>/scripts/units/wait.sh DEADLINE_SECONDS DIR` (3300 maximum).
  No detached shell jobs or sleep-and-poll loops.
- Nobody answers during the run. Log owner questions about switch-ons, deploys, spending,
  deletes, sign-ins, scope or preference and what you decided or set aside. Continue independent work.
- Append a short line to `RUNDIR/runs/log.md` for each start, commit, finding or decision,
  with a UTC time from `date -u`. The supervisor reads it during the run.
- Finish with `RUNDIR/runs/notes.md` covering work by spec item, bug IDs, checks with exit
  statuses and code and test lines added and removed. Write `RUNDIR/runs/GATE` as one line
  `COMMIT EXIT` for the final full gate. Remove build output you made including `RUNDIR/target`,
  then write the full final commit ID to `RUNDIR/runs/DONE`.
- Leave landing to the supervisor after maintenance and a passing full gate. No push,
  merge, pull request or forge writes.

## Hard lines

- No sudo or system changes. Stay inside RUNDIR except to read the files named here.
- Never seek or print secrets or credentials.
- Keep AI, assistant and model mentions out of commit messages, code comments and tracker
  entries. Keep hostnames, raw IPs, emails and credentials out of commit messages.
  No Co-Authored-By, session or Generated with trailers.
- <project hard lines>
