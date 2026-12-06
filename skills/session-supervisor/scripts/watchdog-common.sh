#!/usr/bin/env bash
# Shared configuration, timestamps, and alerts for the watchdog and standby.
supervisor_settings=(
  SUPERVISOR_PANE SUPERVISOR_TMUX_SOCKET SUPERVISOR_STANDBY_TARGET
  SUPERVISOR_WATCHDOG_INTERVAL_SEC SUPERVISOR_STALE_MIN SUPERVISOR_NUDGE_REPEAT_MIN
  SUPERVISOR_BUSY_MIN SUPERVISOR_QUESTION_MIN SUPERVISOR_WATCHDOG_ALERT_MIN
  SUPERVISOR_STANDBY_INTERVAL_SEC SUPERVISOR_ALIVE_MIN SUPERVISOR_STANDBY_ROUND_MIN
  SUPERVISOR_STANDBY_ALERT_MIN SUPERVISOR_IO_TIMEOUT_SEC
)

log() { printf '%s\n' "$*"; }

load_settings() {
  state=${XDG_STATE_HOME:-$HOME/.local/state}/session-supervisor
  config=${SUPERVISOR_CONFIG_DIR:-$HOME/.config/session-supervisor}
  local file="$config/watchdog.conf" line key setting
  if [[ -e $file ]]; then
    while IFS= read -r line || [[ -n $line ]]; do
      case $line in
        ''|\#*) continue ;;
        *=*)
          key=${line%%=*}
          for setting in "${supervisor_settings[@]}"; do
            [[ $key == "$setting" ]] || continue
            if [[ ! -v $setting ]]; then
              printf -v "$setting" '%s' "${line#*=}"
            fi
            break
          done
          [[ $key == "$setting" ]] && continue
          ;;
      esac
      log 'invalid entry in watchdog.conf' >&2
      return 2
    done < "$file" || return 2
  fi
  : "${SUPERVISOR_IO_TIMEOUT_SEC=20}"
  positive_integer SUPERVISOR_IO_TIMEOUT_SEC
}

nonnegative_integer() {
  if [[ ! ${!1} =~ ^(0|[1-9][0-9]{0,8})$ ]]; then
    log "$1 must be a nonnegative integer of at most nine digits" >&2
    return 2
  fi
}

positive_integer() {
  nonnegative_integer "$1" || return
  if [[ ${!1} == 0 ]]; then
    log "$1 must be positive" >&2
    return 2
  fi
}

read_stamp() {
  local stamp=
  if [[ -f $1 ]]; then
    IFS= read -r stamp < "$1" || true
  fi
  if [[ $stamp =~ ^[1-9][0-9]{0,11}$ ]]; then
    printf '%s\n' "$stamp"
  else
    printf '0\n'
  fi
}

save_state() {
  local dest=$1 value=$2 temp
  temp=$(mktemp "$dest.XXXXXX") || return
  if ! printf '%s\n' "$value" > "$temp" || ! mv -fT -- "$temp" "$dest"; then
    rm -f -- "$temp"
    return 1
  fi
}

old_enough() {
  local stamp=$1 minutes=$2
  (( stamp == 0 || now - stamp >= minutes * 60 ))
}

alert() (
  # The topic must stay private even if the caller enabled Bash tracing.
  set +x
  local kind=$1 mark="$state/$role-alert-$1" topic=
  old_enough "$(read_stamp "$mark")" "$alert_min" || return 0
  save_state "$mark" "$now" || return
  if [[ ! -f $config/ntfy-topic ]]; then
    log "alert wanted ($kind)"
    return
  fi

  IFS= read -r topic < "$config/ntfy-topic" 2>/dev/null || true
  if [[ ! $topic =~ ^[a-zA-Z0-9_-]+$ ]]; then
    log "alert failed ($kind): invalid or unreadable topic file"
    return
  fi
  # Keep the topic out of argv and suppress response bodies and transport diagnostics.
  if printf 'url = "https://ntfy.sh/%s"\n' "$topic" |
     curl -q --config - --fail --max-time "$SUPERVISOR_IO_TIMEOUT_SEC" \
       --data-binary 'supervisor needs you' >/dev/null 2>&1; then
    log "alert sent ($kind)"
  else
    log "alert failed ($kind)"
  fi
)

open_state() {
  umask 077
  mkdir -p -- "$state" && exec {state_lock}>"$state/$role.lock"
}
