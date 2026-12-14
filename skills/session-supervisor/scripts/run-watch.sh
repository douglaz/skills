#!/usr/bin/env bash
# run-watch.sh NAME STEP [QUIET_MIN]   RUN_HOST defaults to local.
set -eu
[[ $# -ge 2 && $# -le 3 && $1 =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ &&
   $2 =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ && ${3:-15} =~ ^[1-9][0-9]*$ ]] ||
  { echo "usage: $0 NAME STEP [QUIET_MIN]" >&2; exit 2; }
name=$1 step=$2 quiet=${3:-15} host=${RUN_HOST:-local}
here=$(cd -P "$(dirname "$0")/../../../scripts/units" && pwd -P)
sample() {
  if [[ $host == local ]]; then
    bash -s -- "$name" "$step" "$here"
  else
    ssh -o BatchMode=yes -o ConnectTimeout=20 -- "$host" \
      "bash -s -- $name $step ~/.local/share/douglaz-skills/scripts/units"
  fi
}
end=$((SECONDS + 1740))
fails=0 said=0
while (( SECONDS < end )); do
  if ! out=$(sample <<'EOF'
dir=${RUN_ROOT:-/var/tmp/compressed}/$1
state=$HOME/.local/state/$1
unit=$dir/unit-$2
[[ -d $unit ]] || exit 1
if [[ ! -s $state/thread && -s $unit/out ]]; then
  thread=$(head -c 400 "$unit/out" | grep -oE '"thread_id":[[:space:]]*"[a-zA-Z0-9_-]+"' | head -1 | cut -d'"' -f4)
  if [[ -n $thread ]]; then
    echo "$thread" > "$state/thread.tmp.$$" && mv "$state/thread.tmp.$$" "$state/thread"
  fi
fi
done_id=$(head -c 64 "$dir/runs/DONE" 2>/dev/null)
result=$(cat "$unit/exit" 2>/dev/null)
log=$dir/runs/log.md
if [[ -n $done_id ]]; then
  echo "DONE [$done_id] exit=[$result]"
elif [[ -n $result ]]; then
  meter=$(python3 -I "$3/codex-quota.py" 2>/dev/null)
  echo "EXIT [$result] without DONE, meter ${meter:-unknown}, last log: $(tail -1 "$log" | cut -c1-160)"
else
  now=$(date +%s)
  last=$(stat -c %Y "$log" 2>/dev/null || stat -c %Y "$unit/err" 2>/dev/null || echo "$now")
  n=0
  for p in /proc/[0-9]*; do
    case $(readlink "$p/cwd" 2>/dev/null) in "$dir"|"$dir"/*) ((++n)) ;; esac
  done
  echo "$(( (now - last) / 60 )) $n processes in the run folder, last log: $(tail -1 "$log" | cut -c1-160)"
fi
EOF
  ); then
    ((++fails))
    if (( fails >= 5 )); then echo "$name $step: $host unreachable 5 times"; exit 1; fi
  else
    fails=0
    case $out in
      DONE*|EXIT*) echo "$name $step: $out $(date -u +%T)Z"; exit 0 ;;
    esac
    age=${out%% *}
    if (( age / quiet > said )); then
      echo "$name $step: quiet ${age}m, ${out#* } $(date -u +%T)Z"
    fi
    said=$((age / quiet))
  fi
  sleep 60
done
echo "$name $step: watch expiry (re-arm) $(date -u +%T)Z"
