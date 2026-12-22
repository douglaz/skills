# <project and stage> — build

RUNDIR is <run directory>. Work in `RUNDIR/repo` on <branch> from <base>.
Read <project instructions, plan and spec pointers>. Respect <owner decisions and landing authority>.
Use <tracker and in-scope issue IDs or filter>. Leave unrelated issues alone.
Use <toolchain command> with <quick gate and base> and <full gate>.

Plan your own steps and build the milestone. File every bug you find in your work.
Rate P0 for data or money loss, security, secrets or broken core function, P1 for wrong
supported behaviour, unmet requirements or ineffective checks, P2 for a nonblocking
defect and P3 for no behaviour change. Follow the project's approved maintenance timing.

## How to work

- Before editing, check the quick gate's selection for the planned paths. If it cannot select
  them, repair only their selection first, without dropping or weakening checks. Commit that
  alone and run one full gate on it. Exit 124 never passes.
- Aim for a vertical slice that takes at most 45 minutes, touches at most 15 files
  and adds at most 800 net lines.
- Pin any read-only, Explore or diff-summary subagent to `haiku` or `sonnet`.
- Fold tracker changes into the corresponding code commit. Standalone `chore(beads):`
  and `File finding, closed by its fix` commits are prohibited.
- Quarantine flaky browser smoke tests and run them with `workers=1` and one
  retry for infrastructure failures.
- Commit in small steps with the quick gate passing on each. Run one full gate at a time.
  Run the repository's exact local CI parity script before finishing
  (`scripts/ci-local.sh` if present). Run the full gate on the exact final
  commit and record both exit statuses.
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
- Leave landing to the supervisor after the required reviews and a passing full gate. No push,
  merge, pull request or forge writes.

## Launch and landing controls

- For `RUN_HOST=auto`, set `LAPTOP_SSH` and `DESKTOP_SSH` in the environment or
  as plain `KEY=value` lines in `~/.config/session-supervisor/hosts.conf`.
  Use the selected host for watching. Fresh and resumed steps follow the
  existing checkout.
- Set `RUN_PROJECT` when the source repository basename does not identify the
  project. The branch ledger and filter cache are stored on the execution host
  under `~/.local/state/run-ledger/`.
- On that host, record a confirmed content-filter stop with
  `run-start.sh --record-filter-stop REPO BRANCH_PREFIX ELAPSED_SECONDS`.
  The recorder accepts stops under 720 seconds. A matching stop from the last
  seven days routes the next launch to the fallback runner. A fresh fix or
  reopen on the fallback runner gets a brief pointing to `runs/PRIOR_ATTEMPTS.md`.
  The handoff includes aggregate diff statistics and fixed diagnostic labels
  from the last 40 lines of the previous output.
- Use `safe-nix-gc.sh` for garbage collection while runs share the machine.
  It checks active services and holds the launch lock during collection.
- The supervisor can combine an authorized `run-land.sh --push` with
  `--prune-repo` to remove the disposable checkout or
  `--update-plan PLAN.md` to refresh Git and Tests under `## Snapshot`.

## Hard lines

- No sudo or system changes. Stay inside RUNDIR except to read the files named here.
- Never seek or print secrets or credentials.
- Keep AI, assistant and model mentions out of commit messages, code comments and tracker
  entries. Keep hostnames, raw IPs, emails and credentials out of commit messages.
  No Co-Authored-By, session or Generated with trailers.
- <project hard lines>
