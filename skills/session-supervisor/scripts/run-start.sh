#!/usr/bin/env bash
# Paths and commands belong to the execution machine.
set -euo pipefail
umask 077
die() { echo "$*" >&2; exit 2; }
reject() { echo "$*" >&2; exit 3; }
here=$(cd -P "$(dirname "$0")" && pwd -P)
. "$here/run-guards.sh"
ledger=$HOME/.local/state/run-ledger
if [[ ${1:-} == --record-filter-stop ]]; then
  shift
  record_filter_stop "$@"
  exit
fi

[[ $# == 5 || $# == 7 ]] || die "usage: $0 NAME STEP MODEL BRIEF {SRC_REPO BASE BRANCH | fresh | resume}"
name=$1 step=$2 model=$3 brief=$4
for part in "$name" "$step"; do
  [[ $part =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || die "invalid run name or step"
done
case $model in sol|astra|opus|claude) ;; *) die "expected sol, astra or opus" ;; esac
[[ $name != run-ledger ]] || die "reserved run name"
root=${RUN_ROOT:-/var/tmp/compressed}
dir=$root/$name
state=$HOME/.local/state/$name
min_free=${RUN_MIN_FREE_GB-100}
whole_number "$min_free" || die "RUN_MIN_FREE_GB must be a nonnegative integer"
mode=clone
if [[ $# == 5 ]]; then
  mode=$5
  [[ $mode == fresh || $mode == resume ]] || die "expected fresh or resume"
fi
host=${RUN_HOST:-local}
if [[ $host == auto ]]; then
  host=$(choose_host)
  echo "auto host: selected $host" >&2
fi
if [[ $host != local ]]; then
  remote_env=()
  for setting in RUN_ROOT RUN_MAX_LOAD RUN_MAX_UNITS RUN_MIN_FREE_GB RUN_MAX_IO_FULL_AVG60 \
    RUN_SKIP_ADMISSION RUN_SKIP_AUTH_CHECK RUN_MAX_BRANCH_RUNS RUN_MAX_FIX_ROUNDS \
    RUN_MAX_MAINT_ROUNDS RUN_MAX_REVIEW_ROUNDS RUN_OVERRIDE_CHURN RUN_P0_REVIEW_EXCEPTION \
    RUN_MAX_NAME_STEPS RUN_DEDUP_SEC RUN_IGNORE_FILTER_CACHE RUN_PROJECT; do
    [[ ! -v $setting ]] || remote_env+=("$setting=${!setting}")
  done
  printf -v remote_args ' %q' "$@"
  remote_settings=
  if (( ${#remote_env[@]} )); then printf -v remote_settings ' %q' "${remote_env[@]}"; fi
  ssh_run "$host" "env RUN_HOST=local$remote_settings ~/.local/share/douglaz-skills/skills/session-supervisor/scripts/run-start.sh$remote_args"
  exit
fi

shift 4
[[ -s $brief ]] || die "missing brief"
units=$(cd -P "$here/../../../scripts/units" && pwd -P)
machine=$(hostname -s)
if [[ $machine == *desktop* ]]; then
  cfg_max_load=30 cfg_max_units=6
else
  cfg_max_load=18 cfg_max_units=4
fi
cfg_min_free=$min_free cfg_max_io=off
read_run_limits "$HOME/.config/session-supervisor/run-limits.conf"
max_load=${RUN_MAX_LOAD-$cfg_max_load}
max_units=${RUN_MAX_UNITS-$cfg_max_units}
min_free=${RUN_MIN_FREE_GB-$cfg_min_free}
max_io=${RUN_MAX_IO_FULL_AVG60-$cfg_max_io}
max_runs=${RUN_MAX_BRANCH_RUNS:-4} max_fix=${RUN_MAX_FIX_ROUNDS:-2}
max_maint=${RUN_MAX_MAINT_ROUNDS:-1} max_review=${RUN_MAX_REVIEW_ROUNDS:-2} max_steps=${RUN_MAX_NAME_STEPS:-6}
dedup=${RUN_DEDUP_SEC:-120}
[[ $max_load == off ]] || whole_number "$max_load" || die "RUN_MAX_LOAD must be a nonnegative integer or off"
[[ $max_io == off ]] || { whole_number "$max_io" && (( 10#$max_io <= 100 )); } || die "RUN_MAX_IO_FULL_AVG60 must be 0..100 or off"
for limit in "$max_units" "$min_free" "$max_runs" "$max_fix" "$max_maint" "$max_review" "$max_steps" "$dedup"; do
  whole_number "$limit" || die "run limits must be nonnegative integers"
done
(( 10#$max_review <= 2 )) || max_review=2

mkdir -p "$state" "$ledger"
exec 8>>"$state/launch.lock"
flock -n 8 || reject "launch lock: another launch for $name is in progress"
exec 9>>"$ledger/launch.lock"
flock -n 9 || reject "launch lock: another launch on this host is in progress"
now=$(date -u +%s)

steps=0
if [[ -f $state/state.txt ]]; then
  steps=$(awk -v name="$name" '$2 == name && $3 ~ /:$/ { n++ } END { print n+0 }' "$state/state.txt")
fi
(( steps < max_steps )) || reject "name step cap: $name has $steps recorded steps (limit $max_steps)"
if (( steps && dedup )); then
  if awk -v name="$name" -v step="$step:" '$2 == name && $3 == step {hit=1} END {exit !hit}' "$state/state.txt"; then
    reject "launch dedup: $name $step was already launched"
  fi
  last=$(awk -v name="$name" '$2 == name && $3 ~ /:$/ {last=$1} END {print last}' "$state/state.txt")
  last_epoch=$(date -u -d "$last" +%s) || die "invalid launch timestamp"
  (( now - last_epoch >= dedup )) || reject "launch dedup: wait $dedup seconds between launches of $name"
fi
[[ ! -e $dir/unit-$step ]] || die "step exists"
for prior_dir in "$dir"/unit-*; do
  [[ ! -d $prior_dir || -s $prior_dir/exit ]] || reject "prior step exit is unknown: ${prior_dir##*/}"
done

if [[ $mode == clone ]]; then
  [[ ! -e $dir/repo && ! -e $dir/runs/branch ]] || die "checkout or recorded branch exists"
  src=$1 branch=$3
  [[ $(git check-ref-format --branch "$branch") == "$branch" ]] || die "invalid branch"
else
  [[ -d $dir/repo && -d $dir/runs ]] || die "missing checkout or run records"
  branch=$(git -C "$dir/repo" branch --show-current)
  [[ -n $branch ]] || die "checkout is detached"
  src=$(git -C "$dir/repo" remote get-url origin 2>/dev/null || printf '%s\n' "$dir/repo")
  if [[ $src != /* && $src != *:* ]]; then src=$dir/repo/$src; fi
fi
pinned_branch=$branch
if [[ -e $dir/runs/branch ]]; then
  pinned_branch=$(<"$dir/runs/branch")
elif (( steps )); then
  pinned_branch=$(awk -v name="$name" -v current="$branch" '
    $2 == name && $7 == "base" && $9 == "on" { pinned=$10; sub(/,$/, "", pinned); exit }
    END { print pinned != "" ? pinned : current }
  ' "$state/state.txt")
fi
[[ $pinned_branch == "$branch" ]] || reject "branch gate: $name is pinned to $pinned_branch"
identity=$(repo_identity "$src")
repo_key=$(key_for "$identity")
if [[ -f $state/repo-key ]]; then
  repo_key_saved=$(<"$state/repo-key")
  [[ $repo_key_saved =~ ^[0-9a-f]{64}$ ]] || die "invalid repository key"
  if [[ $mode == clone && $repo_key != "$repo_key_saved" ]]; then die "name has a different source repository"; fi
  repo_key=$repo_key_saved
fi
branch_key=$(key_for "$branch")
journal=$ledger/$repo_key/$branch_key.log
total=0 fixes=0 maintenance=0 reviews=0 churn=0 review_churn=0
if [[ -f $journal ]]; then
  read -r total fixes maintenance reviews < <(awk -F '\t' '
    $3 ~ /^(fix|reopen)/ { fixes++ }
    $3 ~ /^maint/ { maintenance++ }
    $3 ~ /^review/ { reviews++ }
    END { print NR, fixes+0, maintenance+0, reviews+0 }
  ' "$journal")
fi
case $step in
  fix*|reopen*) rounds=$((fixes + 1)) max_rounds=$max_fix ;;
  maint*) rounds=$((maintenance + 1)) max_rounds=$max_maint ;;
  review*) rounds=$((reviews + 1)) max_rounds=$max_review ;;
  *) rounds=0 max_rounds=0 ;;
esac
if [[ $step =~ ^(fix|reopen|maint|review)0*([1-9][0-9]*) ]]; then
  step_round=${BASH_REMATCH[2]}
  if ! whole_number "$step_round" || (( 10#$step_round > 10#$max_rounds )); then
    if [[ $step == review* ]]; then review_churn=1; else churn=1; fi
  fi
fi
if (( 10#$rounds > 10#$max_rounds )); then
  if [[ $step == review* ]]; then review_churn=1; else churn=1; fi
fi
if (( review_churn )); then
  [[ ${RUN_P0_REVIEW_EXCEPTION:-0} == 1 && -f $dir/runs/P0_REVIEW_EXCEPTION.md && ! -L $dir/runs/P0_REVIEW_EXCEPTION.md && -s $dir/runs/P0_REVIEW_EXCEPTION.md ]] ||
    reject "review cap: $step exceeds the review limit for $branch (limit $max_review). Only a P0 regression may exceed two passes; set RUN_P0_REVIEW_EXCEPTION=1 and write a non-empty regular file runs/P0_REVIEW_EXCEPTION.md."
fi
if (( 10#$total >= 10#$max_runs || churn )); then
  [[ ${RUN_OVERRIDE_CHURN:-0} == 1 && -s $dir/runs/ROOT_CAUSE_PAUSE.md ]] ||
    reject "branch churn: $step exceeds a limit for $branch (runs $max_runs, fix/reopen $max_fix, maintenance $max_maint, review $max_review). Set RUN_OVERRIDE_CHURN=1 and write a non-empty runs/ROOT_CAUSE_PAUSE.md."
fi

if [[ $model == sol || $model == astra ]] && filter_hit; then
  echo "filter cache: recent stop for $branch, routing $model to opus" >&2
  model=opus
  if [[ $mode == resume ]]; then mode=fresh; fi
fi
case $model in
  sol) runner=codex; mid=gpt-6.2-sol ;;
  astra) runner=codex; mid=gpt-6.3-astra ;;
  opus|claude) runner=claude; mid=claude-opus-5-6 ;;
esac
exe=$(PATH="$PATH:$HOME/.npm-global/bin" command -v "$runner") && [[ -x $exe ]] || die "missing executable"
resume=()
if [[ $mode == resume ]]; then
  [[ $runner == codex ]] || die "resume requires a codex model; use fresh for $model"
  [[ -s $state/thread ]] || die "no saved thread"
  resume=(resume "$(<"$state/thread")")
fi

read -r load _ < /proc/loadavg
if [[ ${RUN_SKIP_ADMISSION:-0} != 1 ]]; then
  if [[ $max_load != off ]]; then
    [[ $load =~ ^[0-9]+([.][0-9]+)?$ ]] || reject "load gate: cannot read one-minute load"
    (( 10#${load%%.*} < 10#$max_load )) || reject "load gate: $load meets or exceeds $max_load"
  fi
  if [[ $max_io != off ]]; then
    io_full60=$(io_full_avg60) || reject "io gate: cannot read /proc/pressure/io"
    [[ $io_full60 =~ ^[0-9]+([.][0-9]+)?$ ]] || reject "io gate: cannot parse /proc/pressure/io"
    if (( 10#${io_full60%%.*} >= 10#$max_io )); then
      io_workload60=$(io_workload_full_avg60 "$max_io") ||
        reject "io gate: full avg60 ${io_full60}% meets or exceeds ${max_io}%"
      (( 10#${io_workload60%%.*} < 10#$max_io )) ||
        reject "io gate: workload cgroup full avg60 ${io_workload60}% meets or exceeds ${max_io}%"
      echo "io gate: excluded Ghostty's cgroup from full avg60 ${io_full60}%, highest workload cgroup ${io_workload60}%" >&2
    fi
  fi
  running=$(systemctl --user list-units --type=service --state=running --no-legend \
    '*-build*' '*-maint*' '*-fix*' '*-reopen*' '*-review*') || reject "concurrency gate: cannot list running units"
  active=$(awk 'NF { n++ } END {print n+0}' <<< "$running")
  (( 10#$active < 10#$max_units )) || reject "concurrency gate: $active running units, limit $max_units"
  free=$(free_gb "$root") && whole_number "$free" || reject "disk gate: cannot measure free space"
  (( 10#$free >= 10#$min_free )) || reject "disk gate: ${free} GiB free, need ${min_free} GiB"
fi
if [[ $runner == claude && ${RUN_SKIP_AUTH_CHECK:-0} != 1 ]]; then
  timeout 10 "$exe" auth status >/dev/null 2>&1 || { echo "auth preflight: sign-in required" >&2; exit 4; }
fi
inferred_project=${src%/}
inferred_project=${inferred_project##*/}
inferred_project=${inferred_project##*:}
project=${RUN_PROJECT:-${inferred_project%.git}}
[[ $project =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || {
  [[ -z ${RUN_PROJECT:-} ]] || die "invalid RUN_PROJECT"
  project=$repo_key
}

if [[ $mode == clone ]]; then
  mkdir -p "$dir/runs"
  git clone -q --no-checkout -- "$src" "$dir/repo"
  git -C "$dir/repo" checkout -q -b "$branch" "$2"
  git -C "$dir/repo" rev-parse HEAD > "$dir/runs/base"
fi
status=$(git -C "$dir/repo" status --porcelain)
[[ -z $status ]] || die "checkout not clean"
base=$(git -C "$dir/repo" rev-parse HEAD)
printf '%s\n' "$branch" > "$dir/runs/branch"
printf '%s\n' "$repo_key" > "$state/repo-key"
mkdir -p "$dir/target" "$(dirname -- "$journal")"
step_brief=$state/brief-$step.md
[[ $brief -ef $step_brief ]] || cp -- "$brief" "$step_brief"
if [[ $mode == fresh && $runner == claude && ( $step == fix* || $step == reopen* ) ]]; then
  prior=unknown prior_model=unknown
  if [[ -f $state/state.txt ]]; then
    read -r prior prior_model < <(awk -v name="$name" '
      $2 == name && $3 ~ /:$/ { step=$3; model=$6 }
      END { sub(/:$/, "", step); sub(/,$/, "", model); print step, model }
    ' "$state/state.txt") || die "cannot read prior step"
  fi
  [[ $prior =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || prior=unknown
  case $prior_model in sol|astra|opus|claude) ;; *) prior_model=unknown ;; esac
  prior_log=$dir/unit-$prior/err
  [[ -s $prior_log && ! -L $prior_log ]] || prior_log=$dir/runs/log.md
  handoff=$(mktemp "$dir/runs/.prior-attempts.XXXXXXXX")
  {
    printf '# Prior attempts\n\nPrevious step: %s (%s)\n\n## Changes since the run base\n\n' "$prior" "$prior_model"
    if [[ -s $dir/runs/base ]]; then
      git -C "$dir/repo" diff --shortstat "$(<"$dir/runs/base")"..HEAD --
    fi
    printf '\n## Previous output (last 40 lines)\n\n'
    if [[ -s $prior_log && ! -L $prior_log ]]; then handoff_log "$prior_log"; fi
  } > "$handoff"
  mv -T -- "$handoff" "$dir/runs/PRIOR_ATTEMPTS.md"
  pointer='Review ../runs/PRIOR_ATTEMPTS.md before starting this step.'
  if ! grep -Fxq -- "$pointer" "$step_brief"; then printf '\n%s\n' "$pointer" >> "$step_brief"; fi
fi

script=$state/run-$step.sh
{
  echo '#!/usr/bin/env bash'
  printf 'cd %q || exit 1\nexport CARGO_TARGET_DIR=%q RUN_PROJECT=%q\n' "$dir/repo" "$dir/target" "$project"
  if [[ $runner == codex ]]; then
    printf 'exec %q exec ' "$exe"
    if (( ${#resume[@]} )); then printf '%q ' "${resume[@]}"; fi
    printf '%q ' --json --dangerously-bypass-approvals-and-sandbox -m "$mid" -c model_reasoning_effort=high -o "$dir/runs/report-$step.md"
  else
    printf 'exec %q -p --model %q --effort high --dangerously-skip-permissions --output-format stream-json --verbose ' "$exe" "$mid"
  fi
  printf '"$(cat %q)"\n' "$step_brief"
} > "$script"
chmod 700 "$script"
markers=()
for marker in DONE GATE notes.md; do
  if [[ -f $dir/runs/$marker ]]; then
    mv -- "$dir/runs/$marker" "$dir/runs/$marker-before-$step"
    markers+=("$marker")
  fi
done
archived_thread=0
if (( ! ${#resume[@]} )) && [[ -s $state/thread ]]; then
  mv -- "$state/thread" "$state/thread-before-$step"
  archived_thread=1
fi
touch "$dir/runs/log.md"
launch_status=0
"$units/launch-unit.sh" --kind other "$name-$step" "$dir/unit-$step" -- "$script" 8>&- 9>&- || launch_status=$?
if (( launch_status )) && [[ ! -e $dir/unit-$step/unit && ! -e $dir/unit-$step/exit ]]; then
  for marker in "${markers[@]}"; do mv -- "$dir/runs/$marker-before-$step" "$dir/runs/$marker"; done
  if (( archived_thread )); then mv -- "$state/thread-before-$step" "$state/thread"; fi
  if [[ -d $dir/unit-$step ]]; then rmdir -- "$dir/unit-$step" 2>/dev/null || true; fi
  exit "$launch_status"
fi
now=$(date -u +%s)
printf '%s\t%s\t%s\t%s\t%s\n' "$now" "$name" "$step" "$model" "$machine" >> "$journal"
if [[ $runner == codex ]]; then
  pct=$(python3 -I "$units/codex-quota.py" 2>/dev/null || echo unknown)
  next="resume: run-start.sh $name NEXTSTEP MODEL BRIEF resume"
  details="quota $pct, "
else
  next="fresh: run-start.sh $name NEXTSTEP $model BRIEF fresh"
  details=
fi
record="$(date -u -d "@$now" +%FT%TZ) $name $step: unit $name-$step, $model, base $base on $branch, project $project, ${details}load $load; $next"
printf '%s\n' "$record" >> "$state/state.txt"
printf '%s\n' "$record"
exit "$launch_status"
