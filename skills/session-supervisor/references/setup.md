## Setup (once per machine you supervise from)

- **Fleet file** `~/.config/session-supervisor/fleet`: one line per machine. Use `local` or `name local` for this
  machine and `name ssh-target` for a remote machine. For example `remote example.invalid`.
  The scripts read it; nothing else is hardcoded.
- **Plan registry** `plans.tsv` beside the fleet file: one row per project, with four tab-separated fields
  in this order: project name, fleet machine name, absolute plan path on that machine, session name.
  Leave out the header. Blank lines and lines starting with `#` are ignored. Use unique project names
  and match each machine name to an entry in the fleet file. Remove the registry when no projects are
  registered. To update it, write the new rows to a file beside it and rename that file over `plans.tsv`
  so a round can read a complete registry during edits.
  Fields may contain spaces. Keep them on one line and use tabs only as separators. Invented example
  (the gaps are tabs):
  ```text
  Tool inventory	local	/srv/workshop/notes/PLAN.md	inventory-session
  ```
- **Optional** `~/.config/session-supervisor/extra-checks.sh` (executable): machine-specific checks that run first
  in every round, such as account-switcher logs. Keep secrets out of its output.
- **Recurring check:** a 30-minute cron (CronCreate, or `/loop 30m …`) with a prompt like: *"Check the other
  sessions for anything that needs the owner. Use ListAgents for status. On every fleet machine, capture the end
  of each Claude tmux pane, reading only. Look for open questions to the owner, permission prompts, dialogs,
  blocked work, failures and idle sessions. Report only new items, in one short line each, or one line saying
  nothing is new. Relay the owner's answers as they give them. Answer permission prompts only
  when a written owner rule allows it, within the limits in Permission prompts."*
- **Watchdog and standby.** Installation only links the skill and creates neither the supervisor's config nor
  its state folder. On the supervisor machine, set `SUPERVISOR_PANE` to the supervisor's tmux pane ID and
  run `scripts/launch.sh watchdog`. Pane IDs are specific to their tmux server. Inside tmux the
  launcher uses that shell's server, and outside tmux it uses the default server. If the supervisor
  uses a different server, set `SUPERVISOR_TMUX_SOCKET` to its absolute socket path. From a shell
  on the supervisor's server, `tmux display-message -p '#{socket_path}'` prints that path.
  If the watchdog should send heartbeats to a standby machine, set
  `SUPERVISOR_STANDBY_TARGET` to its SSH target and run `scripts/launch.sh standby` on that machine.
  Each launcher starts the requested role locally as a capped user unit. Use `--dry-run` before the role
  to inspect the command. The supervisor's round script and watchdog must use the same `XDG_STATE_HOME`.
  Set the standby's `XDG_STATE_HOME` consistently in its launcher and SSH login environment.
- **Settings.** Put literal `NAME=value` lines in `watchdog.conf` under
  `${SUPERVISOR_CONFIG_DIR:-$HOME/.config/session-supervisor}` on each machine, or export the same variables
  before starting the role. Exported variables take precedence. Use one setting per line, with no quotes
  or spaces around the equals sign. State is under `${XDG_STATE_HOME:-$HOME/.local/state}/session-supervisor`.
  The watchdog and standby log status to the journal when launched as units.
  The owner can enable alerts by putting their ntfy topic on the first line of `ntfy-topic` in the config
  folder on each machine. Each alert reads the file when needed and sends only “supervisor needs you”.
  With no file, the role logs “alert wanted”. Use `scripts/decision-alert.sh` to send an alert for a decision in the report.

| Setting | Default |
|---|---|
| `SUPERVISOR_PANE` | Required for the watchdog |
| `SUPERVISOR_TMUX_SOCKET` | When unset or empty, uses the launching shell's `TMUX` socket or the default tmux server outside tmux |
| `SUPERVISOR_STANDBY_TARGET` | Unset (no heartbeat push) |
| `SUPERVISOR_WATCHDOG_INTERVAL_SEC` | 300 seconds |
| `SUPERVISOR_STALE_MIN` | 75 minutes before a round is stale |
| `SUPERVISOR_NUDGE_REPEAT_MIN` | 30 minutes between round requests |
| `SUPERVISOR_BUSY_MIN` | 180 minutes of round age before alerting for a busy pane |
| `SUPERVISOR_QUESTION_MIN` | 30 minutes before closing an unanswered question dialog |
| `SUPERVISOR_WATCHDOG_ALERT_MIN` | 60 minutes between watchdog alerts of the same kind or between report alerts |
| `SUPERVISOR_STANDBY_INTERVAL_SEC` | 600 seconds |
| `SUPERVISOR_ALIVE_MIN` | 20 minutes before the primary's alive stamp is stale |
| `SUPERVISOR_STANDBY_ROUND_MIN` | 120 minutes before the primary's last-round stamp is stale on the standby |
| `SUPERVISOR_STANDBY_ALERT_MIN` | 120 minutes between standby alerts of the same kind |
| `SUPERVISOR_IO_TIMEOUT_SEC` | 20 seconds for alert and heartbeat transport |
