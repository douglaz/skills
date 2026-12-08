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
# Optional ~/.config/session-supervisor/extra-checks.sh runs first (machine-specific checks such as account
# switchers). Emails and nostr keys are masked. Only the local round heartbeat is written.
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

[ -f "$fleet" ] || { echo "no fleet file at $fleet (see the skill's SKILL.md, Setup)"; exit 2; }
if [[ ! $hours =~ ^[+]?([0-9]+([.][0-9]*)?|[.][0-9]+)([eE][+-]?[0-9]+)?$ ]]; then
  echo 'HOURS must be a non-negative number' >&2
  exit 2
fi
if [[ ! -r "$fleet" ]]; then
  echo "cannot read fleet file at $fleet" >&2
  exit 2
fi

failed=0
mask_program=$(cat "$here/idle-questions.py") || exit 2
# Ship the same filter to the remote shell so its captures are masked before clipping.
remote_scan=$(printf '%s\n' "mask_program=\$(cat <<'SUPERVISOR_MASK_PROGRAM'" \
  "$mask_program" 'SUPERVISOR_MASK_PROGRAM' ')' "$(declare -f mask scan)" 'scan')
extra=$HOME/.config/session-supervisor/extra-checks.sh
if [ -x "$extra" ]; then
  echo '##### extra checks'
  "$extra" 2>&1 | mask || failed=1
fi
while read -r name target || [[ -n $name ]]; do
  case "$name" in ''|\#*) continue ;; esac
  [[ $name == local && -z $target ]] && target=local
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
done < "$fleet"
# A round with a failed host still ran. Write the heartbeat after every host was attempted.
source "$here/watchdog-common.sh"
if ! (
  umask 077
  state=${XDG_STATE_HOME:-$HOME/.local/state}/session-supervisor
  stamp=$(date +%s) && mkdir -p -- "$state" && save_state "$state/last-round" "$stamp"
); then
  echo 'could not write the round heartbeat' >&2
  failed=1
fi
exit "$failed"
