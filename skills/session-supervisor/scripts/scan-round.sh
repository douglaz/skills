#!/usr/bin/env bash
# usage: scan-round.sh [FLEET_FILE] [HOURS]
# One read-only scan round over every machine in the fleet file (default ~/.config/session-supervisor/fleet).
# Per machine it prints:
#   - "panes": each pane's last status lines, flagged DIALOG for an open prompt or picker and STALL for a
#     visible limit retry, plus [Q] and [D] lines that ask for a decision (from the last ~120 lines of scrollback);
#   - "last messages": each interactive session's last assistant message age and the lines in it that ask the
#     owner something (idle-questions.py), which catches what scrolled out of the pane.
#   - "stalled sessions": routing metadata for headless sessions and subagents in a limit retry or with a
#     quiet pending model request (stalled-sessions.py).
#   - "manager briefs": path and size of recent manager briefs (manager-brief-sizes.py).
#   - "plans": project plan counts and flags (plan-status.py), with a private overview saved in local state.
# Optional ~/.config/session-supervisor/extra-checks.sh runs first (machine-specific checks such as account
# switchers). Emails and nostr keys are masked. The round writes only local supervisor state.
# Tracing would print private overview text and unmasked captures before filtering.
set +x
here=$(cd "$(dirname "$0")" && pwd)
fleet=${1:-$HOME/.config/session-supervisor/fleet}
hours=${2:-72}
set -o pipefail

scan() (
  failed=0
  panes=$(tmux list-panes -a -F '#{pane_id} #{pane_current_command}') || return 1
  while read -r p command; do
    case "$command" in claude|codex) ;; *) continue ;; esac
    if ! t=$(tmux display -p -t "$p" '#{pane_title}') ||
       ! visible=$(tmux capture-pane -p -J -t "$p") ||
       ! recent=$(tmux capture-pane -p -J -t "$p" -S -); then
      failed=1
      continue
    fi
    recent=$(printf '%s\n' "$recent" | mask | grep -v '^\s*$' | tail -120)
    body=$(printf '%s\n' "$recent" | grep -vE '^[─╌]+')
    flags=""
    visible_tail=$(printf '%s\n' "$visible" | grep -v '^\s*$' | tail -15)
    if printf '%s\n' "$visible_tail" | grep -E 'Esc to cancel|Enter to select|Enter to confirm|Do you want to (proceed|make|create|allow)' >/dev/null; then
      flags="DIALOG"
    fi
    if printf '%s\n' "$visible_tail" | grep -iE '\blimit[[:space:]]+reached\b' | grep -iE '\bretrying[[:space:]]+in\b' >/dev/null; then
      flags="${flags:+$flags }STALL"
    fi
    echo "=== $p $t $flags"
    printf '%s\n' "$body" | grep -vE 'accept edits on|auto mode on|\| (Opus|Fable|Sonnet|Haiku)|^  ● main|tokens$|remote-control|Remote Control' | tail -7 | cut -c1-170
    printf '%s\n' "$recent" | grep -E '\?\**\s*$|❓' | grep -vE 'How is Claude|^❯' | tail -3 | sed 's/^/  [Q] /' | cut -c1-200
    printf '%s\n' "$recent" | grep -iE 'you decide|your (decision|yes|go-ahead|answer|call|pick|merge)|waiting on you|say the word|asked of (the )?owner|awaiting (the )?owner|merge question|needs your|"yes" means|may I ' | grep -vE '^❯' | tail -2 | sed 's/^/  [D] /' | cut -c1-200
  done <<EOF
$panes
EOF
  return "$failed"
)
mask() {
  python3 -I -c "$mask_program" --mask
}

check_plans() {
  # The fixed loader reads two Python sources, the UTC reference date, then the registry rows.
  printf '%s\n' "$mask_program" "$plan_boundary" "$plan_program" "$plan_boundary" "$round_day" "$plan_rows" |
  if [[ $target == local ]]; then
    timeout 200 python3 -I -c "$plan_loader" "$@"
  else
    local command=$plan_command
    if [[ ${1:-} == --overview ]]; then command+=' --overview'; fi
    ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$target" "$command"
  fi
}

scan_plans() {
  local plan_rows details heading
  heading=$(printf '##### %s: plans\n' "$name" | mask) || return 1
  printf '%s\n' "$heading"
  if (( ! registry_present )); then
    echo 'no plan registry (see references/setup.md in the skill)'
    return
  fi
  printf 'Plan reference date: %s\n' "$round_day"
  overview+="$heading"$'\n'
  if ! plan_rows=$(printf '%s\n' "$registry_snapshot" | python3 -I "$here/plan-status.py" --select="$name"); then
    echo 'could not read the plan registry' >&2
    return 1
  fi
  [[ -n $plan_rows ]] || return 0
  check_plans 2>&1 | mask || return 1
  if ! details=$(check_plans --overview 2>/dev/null | mask); then
    echo 'could not refresh the private plan overview for this machine' >&2
    return 1
  fi
  overview+="$details"$'\n'
}

[ -f "$fleet" ] || { echo "no fleet file at $fleet (see references/setup.md in the skill)"; exit 2; }
if [[ ! $hours =~ ^[+]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$ ]]; then
  echo 'HOURS must be a non-negative number' >&2
  exit 2
fi
if [[ ! -r "$fleet" ]]; then
  echo "cannot read fleet file at $fleet" >&2
  exit 2
fi

failed=0
plan_failed=0
round_started=$(date +%s) && TZ=UTC printf -v checked '%(%FT%TZ)T' "$round_started" || exit 2
round_day=${checked%%T*}
mask_program=$(cat "$here/idle-questions.py") || exit 2
registry=$(dirname -- "$fleet")/plans.tsv
overview=
plan_program=$(cat "$here/plan-status.py") || exit 2
plan_boundary='# supervisor program boundary'
plan_loader='import sys; source = lambda: "".join(iter(sys.stdin.readline, "# supervisor program boundary\n")); masking = {"__name__": "supervisor_mask"}; checker = {"__name__": "supervisor_plan"}; exec(source(), masking); exec(source(), checker); checker["main"](masking["mask"], sys.stdin.readline().strip())'
plan_command="timeout 200 python3 -I -c '$plan_loader'"
# Ship the same filter to the remote shell so its captures are masked before clipping.
remote_scan=$(printf '%s\n' "mask_program=\$(cat <<'SUPERVISOR_MASK_PROGRAM'" \
  "$mask_program" 'SUPERVISOR_MASK_PROGRAM' ')' "$(declare -f mask scan)" 'scan')
extra=$HOME/.config/session-supervisor/extra-checks.sh
if [ -x "$extra" ]; then
  echo '##### extra checks'
  "$extra" 2>&1 | mask || failed=1
fi
names=() targets=() machines=()
while read -r name target || [[ -n $name ]]; do
  case "$name" in ''|\#*) continue ;; esac
  [[ $name == local && -z $target ]] && target=local
  names+=("$name")
  targets+=("$target")
  if [[ -n $target ]]; then machines+=("$name"); fi
done < "$fleet"

registry_present=0
registry_snapshot=
if [[ -e $registry || -L $registry ]]; then
  registry_present=1
  registry_snapshot=$(python3 -I "$here/plan-status.py" --check-fleet -- "${machines[@]}" < "$registry") || plan_failed=1
fi
for index in "${!names[@]}"; do
  name=${names[index]} target=${targets[index]}
  if [[ -z $target ]]; then
    printf 'missing target for %s\n' "$name" | mask >&2
    failed=1
    continue
  fi
  echo "##### $name: panes"
  if [ "$target" = local ]; then scan </dev/null
  else ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$target" "$remote_scan" </dev/null
  fi 2>&1 | mask || failed=1
  echo "##### $name: last messages (interactive sessions, last $hours h)"
  if [ "$target" = local ]; then timeout 200 python3 -I "$here/idle-questions.py" "$HOME/.claude/projects" "$hours" </dev/null
  else ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$target" "timeout 200 python3 -I - .claude/projects '$hours'" < "$here/idle-questions.py"
  fi 2>&1 | mask || failed=1
  echo "##### $name: stalled sessions"
  if [ "$target" = local ]; then timeout 200 python3 -I "$here/stalled-sessions.py" "$HOME/.claude/projects" </dev/null
  else ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$target" "timeout 200 python3 -I - .claude/projects" < "$here/stalled-sessions.py"
  fi 2>&1 | mask || failed=1
  echo "##### $name: manager briefs"
  if [ "$target" = local ]; then timeout 200 python3 -I - /var/tmp < "$here/manager-brief-sizes.py"
  else ssh -o BatchMode=yes -o ConnectTimeout=10 -- "$target" "timeout 200 python3 -I - /var/tmp" < "$here/manager-brief-sizes.py"
  fi 2>&1 | mask || failed=1
  scan_plans || plan_failed=1
done
(( plan_failed == 0 )) || failed=1
# A round with a failed host still ran. Write the heartbeat after every host was attempted.
source "$here/watchdog-common.sh"
if ! (
  umask 077
  state=${XDG_STATE_HOME:-$HOME/.local/state}/session-supervisor
  stamp=$(date +%s) && mkdir -p -- "$state" && save_state "$state/last-round" "$stamp" || exit 1
  exec 9> "$state/plans.lock" || exit 1
  flock 9 || exit 1
  publish_time=$(date +%s) && TZ=UTC printf -v day '%(%F)T' "$publish_time" || exit 1
  marker=$state/plans-summary-day
  summary_day=$(cat -- "$marker" 2>/dev/null) || summary_day=
  if [[ $day != "$round_day" ]]; then
    # An earlier day's scan must not replace an overview another round may have published today.
    if [[ $summary_day != "$day" ]]; then
      echo 'daily owner summary pending (UTC date changed during the round)'
    fi
    exit 0
  fi
  overview_file=$state/plans-overview
  if (( plan_failed )); then
    # Keep the complete snapshot and its original check time after a failed round.
    warning='Plan checks failed. Any overview below is from the last complete round.'
    overview='No complete plan overview yet.'
    if [[ -s $overview_file ]]; then overview=$(cat -- "$overview_file") || exit 1; fi
    if [[ $overview != "$warning"$'\n'* ]]; then overview="$warning"$'\n'"$overview"; fi
  elif (( registry_present )); then
    overview="Plans checked: $checked"$'\n'"$overview"
  fi
  save_state "$overview_file" "${overview%$'\n'}" || exit 1
  if [[ $summary_day != "$day" ]]; then
    if (( plan_failed )); then
      echo 'daily owner summary pending (plan checks failed)'
    else
      save_state "$marker" "$day" || exit 1
      echo 'daily owner summary is due'
    fi
  fi
); then
  echo 'could not write the round state' >&2
  failed=1
fi
exit "$failed"
