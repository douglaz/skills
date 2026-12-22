#!/usr/bin/env bash
# Shared checks for the run launcher and its remote probes.

whole_number() { [[ $1 =~ ^(0|[1-9][0-9]{0,8})$ ]]; }

free_gb() {
  local parent=$1
  while [[ ! -d $parent ]]; do parent=$(dirname -- "$parent"); done
  LC_ALL=C df -BG --output=avail -- "$parent" | awk 'NR == 2 { sub(/G$/, ""); print $1 }'
}

ssh_run() { ssh -o BatchMode=yes -o ConnectTimeout=8 -- "$@"; }

choose_host() {
  local config=$HOME/.config/session-supervisor/hosts.conf
  local laptop=${LAPTOP_SSH:-} desktop=${DESKTOP_SSH:-} key value host
  local probe command result load cores free present ratio
  local chosen= best= existing=
  if [[ -r $config && ( -z $laptop || -z $desktop ) ]]; then
    while IFS='=' read -r key value; do
      case $key in
        LAPTOP_SSH) laptop=${laptop:-$value} ;;
        DESKTOP_SSH) desktop=${desktop:-$value} ;;
      esac
    done < "$config"
  fi
  [[ -n $laptop || -n $desktop ]] || reject "auto host: configure LAPTOP_SSH or DESKTOP_SSH"
  probe=$(declare -f free_gb)
  probe+=$'\n''read -r load _ < /proc/loadavg
printf "%s %s %s " "$load" "$(nproc)" "$(free_gb "$1")"
if [[ -d $1/$2/repo ]]; then echo yes; else echo no; fi'
  printf -v command 'bash -s -- %q %q' "$root" "$name"
  for host in "$laptop" "$desktop"; do
    [[ -n $host ]] || continue
    [[ $host != -* && $host != *[[:space:]]* ]] || die "invalid SSH destination"
    if [[ $host == local ]]; then
      result=$(bash -s -- "$root" "$name" <<< "$probe") || continue
    else
      result=$(timeout 12 ssh -o BatchMode=yes -o ConnectTimeout=8 -- "$host" "$command" <<< "$probe") || continue
    fi
    read -r load cores free present <<< "$result"
    if [[ $present == yes ]]; then
      [[ -z $existing || $existing == "$host" ]] || reject "auto host: checkout exists on both hosts"
      existing=$host
    fi
    [[ $load =~ ^[0-9]+([.][0-9]+)?$ && $cores =~ ^[1-9][0-9]*$ ]] || continue
    whole_number "$free" && (( free >= min_free )) || continue
    ratio=$(LC_ALL=C awk -v average="$load" -v cores="$cores" 'BEGIN {printf "%.0f", 1000000 * average / cores}') || continue
    if [[ -z $best ]] || (( ratio < best )); then chosen=$host best=$ratio; fi
  done
  if [[ -n $existing ]]; then
    printf '%s\n' "$existing"
  elif [[ $mode != clone ]]; then
    reject "auto host: could not locate the existing checkout"
  else
    [[ -n $chosen ]] || reject "auto host: no reachable host meets the disk floor"
    printf '%s\n' "$chosen"
  fi
}

repo_identity() {
  case $1 in
    file:///*) realpath -m -- "${1#file://}" ;;
    *://*|*:*) printf '%s\n' "${1%/}" ;;
    *) realpath -m -- "$1" ;;
  esac
}

key_for() {
  local digest
  digest=$(printf '%s' "$1" | sha256sum)
  printf '%s\n' "${digest%% *}"
}

record_filter_stop() {
  [[ $# == 3 && -n $1 && -n $2 ]] || die "usage: $0 --record-filter-stop REPO BRANCH_PREFIX ELAPSED_SECONDS"
  whole_number "$3" && (( $3 < 720 )) || die "filter stop must be under 720 seconds"
  [[ $2 != *[$'\t\r\n']* ]] || die "invalid branch prefix"
  local identity
  identity=$(repo_identity "$1")
  mkdir -p "$ledger"
  printf '%s\t%s\t%s\n' "$(date -u +%s)" "$(key_for "$identity")" "$2" >> "$ledger/filter-cache.tsv"
}

filter_hit() {
  [[ ${RUN_IGNORE_FILTER_CACHE:-0} != 1 && -f $ledger/filter-cache.tsv ]] || return 1
  local epoch key prefix
  while IFS=$'\t' read -r epoch key prefix; do
    [[ $epoch =~ ^[1-9][0-9]{0,11}$ && $key == "$repo_key" && -n $prefix &&
       $branch == "$prefix"* ]] || continue
    (( epoch <= now && now - epoch < 7 * 86400 )) && return 0
  done < "$ledger/filter-cache.tsv"
  return 1
}

handoff_log() {
  python3 -I - "$1" <<'PY'
from collections import deque
from pathlib import Path
import re
import sys

with Path(sys.argv[1]).open(encoding="utf-8", errors="replace") as log:
    for line in deque(log, maxlen=40):
        line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
        line = re.sub(r"[\x00-\x09\x0b-\x1f\x7f]", " ", line.rstrip("\n"))
        if re.search(r"(?i)\b(?:authorization|bearer|password|passwd|secrets?|credentials?|"
                     r"[\w-]*(?:token|api[_ -]?key|private[_ -]?key))\b", line):
            print("[redacted sensitive line]")
            continue
        line = re.sub(r"\b\w+://[^\s<>\"']+", "[url]", line)
        line = re.sub(r"(?<![\w/])[\w.+-]+@[\w.-]+", "[address]", line)
        line = re.sub(r"(?<![\w/])(?:~|\.{1,2})?/[^\s<>\"'`]+", "[path]", line)
        line = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[address]", line)
        print("    " + line if line else "")
PY
}
