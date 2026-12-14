# <project and stage> — build

RUNDIR is <run directory>. Work in `RUNDIR/repo` on <branch> from <base>.
Read <project instructions, plan and spec pointers>. Respect <owner decisions and landing authority>.
Use <tracker and in-scope issue IDs or filter>. Leave unrelated issues alone.
Use <toolchain command> with <quick gate and base> and <full gate>.

Plan your own steps and build the milestone. File every bug you find in your work.
Rate P0 for data or money loss, security, secrets or broken core function, P1 for wrong
supported behaviour, unmet requirements or ineffective checks, P2 for a nonblocking
defect and P3 for no behaviour change. A fresh maintenance run reviews the branch next.

## How to work

- Before editing, check the quick gate's selection for the planned paths. If it cannot select
  them, repair only their selection first, without dropping or weakening checks. Commit that
  alone and run one full gate on it. Exit 124 never passes.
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
  entries. No Co-Authored-By, session or Generated with trailers.
- <project hard lines>
