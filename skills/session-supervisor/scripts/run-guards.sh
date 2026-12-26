#!/usr/bin/env bash
# Shared checks for the run launcher and its remote probes.

whole_number() { [[ $1 =~ ^(0|[1-9][0-9]{0,8})$ ]]; }

free_gb() {
  local parent=$1
  while [[ ! -d $parent ]]; do parent=$(dirname -- "$parent"); done
  LC_ALL=C df -BG --output=avail -- "$parent" | awk 'NR == 2 { sub(/G$/, ""); print $1 }'
}

read_run_limits() {
  local conf=$1 line lkey lval
  [[ -e $conf || -L $conf ]] || return 0
  [[ -f $conf && ! -L $conf && -r $conf ]] || die "run-limits.conf must be a readable regular file"
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\r'}
    [[ $line =~ ^[[:space:]]*(#|$) ]] && continue
    [[ $line == *=* ]] || continue
    lkey=${line%%=*}
    lval=${line#*=}
    lkey=${lkey#"${lkey%%[![:space:]]*}"}
    lkey=${lkey%"${lkey##*[![:space:]]}"}
    lval=${lval#"${lval%%[![:space:]]*}"}
    lval=${lval%"${lval##*[![:space:]]}"}
    case $lkey in
      RUN_MAX_LOAD) cfg_max_load=$lval ;;
      RUN_MAX_UNITS) cfg_max_units=$lval ;;
      RUN_MIN_FREE_GB) cfg_min_free=$lval ;;
      RUN_MAX_IO_FULL_AVG60) cfg_max_io=$lval ;;
    esac
  done < "$conf"
}

io_full_avg60() {
  local path=${1:-/proc/pressure/io}
  [[ -r $path ]] || return 1
  awk '$1 == "full" { for (i = 2; i <= NF; i++) if ($i ~ /^avg60=/) { sub(/^avg60=/, "", $i); print $i; exit } }' "$path"
}

# Ghostty's idle io_uring waits count as I/O stalls, also in every slice above it. Print the highest
# full avg60 among the other cgroups. Fail unless Ghostty accounts for pressure at the limit in $1.
# Cgroup names can be private, so read errors stay silent.
io_workload_full_avg60() {
  local limit=$1 root=${2:-/sys/fs/cgroup} ghostty dir value verified=0 max=0.00
  local -a found procs
  found=("$root"/user.slice/user-*.slice/user@*.service/app.slice/app-com.mitchellh.ghostty.service)
  # More than one process can mean that commands from its shells share the cgroup.
  ghostty=${found[0]}
  [[ ${#found[@]} == 1 ]] || return 1
  { mapfile -t procs < "$ghostty/cgroup.procs"; } 2>/dev/null || return 1
  [[ ${#procs[@]} == 1 ]] || return 1
  while IFS= read -r -d '' dir; do
    [[ $ghostty != "$dir"/* ]] || continue
    value=$(io_full_avg60 "$dir/io.pressure" 2>/dev/null) || value=
    if [[ ! $value =~ ^[0-9]+[.][0-9]{2}$ ]]; then
      # Skip cgroups that just ended and nested v1 mounts, whose processes are also in the v2 tree.
      [[ -e $dir/cgroup.controllers ]] || continue
      return 1
    fi
    if [[ $dir == "$ghostty" ]]; then
      (( 10#${value%.*} >= 10#$limit )) || return 1
      verified=1
    elif (( 10#${value/./} > 10#${max/./} )); then
      max=$value
    fi
  done < <(find "$root" -ignore_readdir_race -mindepth 1 -type d -print0 2>/dev/null)
  wait "$!" || return 1
  # Ghostty can exit during the scan. Its share of the global value is then unknown.
  (( verified )) || return 1
  printf '%s\n' "$max"
}

# Only tests pass the pressure file and cgroup root. The launcher must read the real ones.
io_gate() {
  local limit=$1 pressure=${2:-/proc/pressure/io} root=${3:-/sys/fs/cgroup} full workload
  full=$(io_full_avg60 "$pressure") || reject "io gate: cannot read /proc/pressure/io"
  [[ $full =~ ^[0-9]+([.][0-9]+)?$ ]] || reject "io gate: cannot parse /proc/pressure/io"
  (( 10#${full%%.*} >= 10#$limit )) || return 0
  workload=$(io_workload_full_avg60 "$limit" "$root") ||
    reject "io gate: full avg60 ${full}% meets or exceeds ${limit}%"
  (( 10#${workload%%.*} < 10#$limit )) ||
    reject "io gate: workload cgroup full avg60 ${workload}% meets or exceeds ${limit}%"
  echo "io gate: excluded Ghostty's cgroup from full avg60 ${full}%, highest workload cgroup ${workload}%" >&2
}

ssh_run() { ssh -o BatchMode=yes -o ConnectTimeout=8 -- "$@"; }

choose_host() {
  local config=$HOME/.config/session-supervisor/hosts.conf
  local laptop=${LAPTOP_SSH:-} desktop=${DESKTOP_SSH:-} key value host
  local probe command result load cores free present host_min_free eff_min_free ratio
  local chosen= best= existing=
  if [[ -r $config && ( -z $laptop || -z $desktop ) ]]; then
    while IFS='=' read -r key value || [[ -n $key ]]; do
      value=${value%$'\r'}
      case $key in
        LAPTOP_SSH) laptop=${laptop:-$value} ;;
        DESKTOP_SSH) desktop=${desktop:-$value} ;;
      esac
    done < "$config"
  fi
  [[ -n $laptop || -n $desktop ]] || reject "auto host: configure LAPTOP_SSH or DESKTOP_SSH"
  probe=$(declare -f free_gb)
  probe+=$'\n''read -r load _ < /proc/loadavg
host_min=unset
conf=$HOME/.config/session-supervisor/run-limits.conf
if [[ -f $conf && ! -L $conf && -r $conf ]]; then
  while IFS= read -r line || [[ -n $line ]]; do
    line=${line%$'\''\r'\''}
    [[ $line == *=* ]] || continue
    k=${line%%=*}; v=${line#*=}
    k=${k#"${k%%[![:space:]]*}"}; k=${k%"${k##*[![:space:]]}"}
    v=${v#"${v%%[![:space:]]*}"}; v=${v%"${v##*[![:space:]]}"}
    if [[ $k == RUN_MIN_FREE_GB ]]; then host_min=set:$v; fi
  done < "$conf"
fi
printf "%s %s %s " "$load" "$(nproc)" "$(free_gb "$1")"
if [[ -d $1/$2/repo ]]; then printf "yes "; else printf "no "; fi
printf "%s\n" "$host_min"'
  printf -v command 'bash -s -- %q %q' "$root" "$name"
  for host in "$laptop" "$desktop"; do
    [[ -n $host ]] || continue
    [[ $host != -* && $host != *[[:space:]]* ]] || die "invalid SSH destination"
    if [[ $host == local ]]; then
      result=$(bash -s -- "$root" "$name" <<< "$probe") || continue
    else
      result=$(timeout 12 ssh -o BatchMode=yes -o ConnectTimeout=8 -- "$host" "$command" <<< "$probe") || continue
    fi
    read -r load cores free present host_min_free <<< "$result"
    if [[ $present == yes ]]; then
      [[ -z $existing || $existing == "$host" ]] || reject "auto host: checkout exists on both hosts"
      existing=$host
    fi
    [[ $load =~ ^[0-9]+([.][0-9]+)?$ && $cores =~ ^[1-9][0-9]*$ ]] || continue
    eff_min_free=$min_free
    if [[ ! -v RUN_MIN_FREE_GB && $host_min_free == set:* ]]; then
      host_min_free=${host_min_free#set:}
      whole_number "$host_min_free" || continue
      eff_min_free=$host_min_free
    fi
    whole_number "$free" && (( 10#$free >= 10#$eff_min_free )) || continue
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
  local source=$1 origin prefix
  local -A seen=()
  # Follow local clones back to the same upstream used by the branch ledger.
  while :; do
    case $source in
      file:///*) source=${source#file://} ;;
      *://*|*:*) printf '%s\n' "${source%/}"; return ;;
    esac
    source=$(realpath -m -- "$source") || return
    [[ ! -v seen[$source] ]] || die "cyclic local Git origins"
    seen[$source]=1
    if ! prefix=$(git -C "$source" rev-parse --show-prefix 2>/dev/null) || [[ -n $prefix ]] ||
       ! origin=$(git -C "$source" remote get-url origin 2>/dev/null); then
      printf '%s\n' "$source"
      return
    fi
    case $origin in
      /*|*://*|*:*) source=$origin ;;
      *) source=$source/$origin ;;
    esac
  done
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
    # Unlabelled values and multiline dumps can contain secrets. Emit only fixed labels.
    diagnostics = {
        "permission denied": "permission denied",
        "no space left on device": "out of disk space",
        "out of memory": "out of memory",
        "timed out": "timeout",
        "content filter": "content filter",
        "test failed": "test failure",
    }
    for line in deque(log, maxlen=40):
        line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", line)
        label = next((label for phrase, label in diagnostics.items() if phrase in line.lower()),
                     "redacted output")
        print(f"    [{label}]")
PY
}
