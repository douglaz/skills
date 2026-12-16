#!/usr/bin/env bash
# RUN_HOST defaults to local. Paths and commands belong to the execution machine.
set -euo pipefail
die() { echo "$*" >&2; exit 2; }
[[ $# == 5 || $# == 7 ]] || die "usage: $0 NAME STEP MODEL BRIEF {SRC_REPO BASE BRANCH | fresh | resume}"
if [[ ${RUN_HOST:-local} != local ]]; then
  printf -v args ' %q' "$@"
  exec ssh -o BatchMode=yes -o ConnectTimeout=20 -- "$RUN_HOST" \
    "RUN_HOST=local ~/.local/share/douglaz-skills/skills/session-supervisor/scripts/run-start.sh$args"
fi

name=$1 step=$2 model=$3 brief=$4
shift 4
for part in "$name" "$step"; do
  [[ $part =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]*$ ]] || die "invalid run name or step"
done
case $model in
  sol) runner=codex; mid=gpt-6.2-sol ;;
  astra) runner=codex; mid=gpt-6.3-astra ;;
  opus) runner=claude; mid=claude-opus-5-5 ;;
  *) die "expected sol, astra or opus" ;;
esac
exe=$(PATH="$PATH:$HOME/.npm-global/bin" command -v "$runner") && [[ -x $exe ]] || die "missing executable"
dir=${RUN_ROOT:-/var/tmp/compressed}/$name
state=$HOME/.local/state/$name
units=$(cd -P "$(dirname "$0")/../../../scripts/units" && pwd -P)
[[ -s $brief ]] || die "missing brief"
[[ ! -e $dir/unit-$step ]] || die "step exists"
mkdir -p "$state"
resume=()
if (( $# == 3 )); then
  [[ ! -e $dir/repo ]] || die "checkout exists"
  mkdir -p "$dir/runs"
  git clone -q --no-checkout -- "$1" "$dir/repo"
  git -C "$dir/repo" checkout -q -b "$3" "$2"
  git -C "$dir/repo" rev-parse HEAD > "$dir/runs/base"
else
  [[ -d $dir/repo && -d $dir/runs ]] || die "missing checkout or run records"
  case $1 in
    fresh) ;;
    resume)
      [[ $runner == codex ]] || die "resume requires a codex model; use fresh for $model"
      [[ -s $state/thread ]] || die "no saved thread"
      resume=(resume "$(<"$state/thread")") ;;
    *) die "expected fresh or resume" ;;
  esac
fi
status=$(git -C "$dir/repo" status --porcelain)
[[ -z $status ]] || die "checkout not clean"
base=$(git -C "$dir/repo" rev-parse HEAD)
branch=$(git -C "$dir/repo" branch --show-current)
mkdir -p "$dir/target"
[[ $brief -ef $state/brief-$step.md ]] || cp -- "$brief" "$state/brief-$step.md"
script=$state/run-$step.sh
{
  echo '#!/usr/bin/env bash'
  printf 'cd %q || exit 1\nexport CARGO_TARGET_DIR=%q\n' "$dir/repo" "$dir/target"
  if [[ $runner == codex ]]; then
    printf 'exec %q exec ' "$exe"
    if (( ${#resume[@]} )); then printf '%q ' "${resume[@]}"; fi
    printf '%q ' --json --dangerously-bypass-approvals-and-sandbox -m "$mid" -c model_reasoning_effort=high -o "$dir/runs/report-$step.md"
  else
    printf 'exec %q -p --model %q --effort high --dangerously-skip-permissions --output-format stream-json --verbose ' "$exe" "$mid"
  fi
  printf '"$(cat %q)"\n' "$state/brief-$step.md"
} > "$script"
chmod 700 "$script"
load=$(cut -d' ' -f1 /proc/loadavg)
now=$(date -u +%FT%TZ)
for marker in DONE GATE notes.md; do
  if [[ -f $dir/runs/$marker ]]; then
    mv -- "$dir/runs/$marker" "$dir/runs/$marker-before-$step"
  fi
done
if (( ! ${#resume[@]} )) && [[ -s $state/thread ]]; then
  mv -- "$state/thread" "$state/thread-before-$step"
fi
touch "$dir/runs/log.md"
"$units/launch-unit.sh" --kind other "$name-$step" "$dir/unit-$step" -- "$script"
if [[ $runner == codex ]]; then
  pct=$(python3 -I "$units/codex-quota.py" 2>/dev/null || echo unknown)
  echo "$now $name $step: unit $name-$step, $model, base $base on $branch, quota $pct, load $load; resume: run-start.sh $name NEXTSTEP MODEL BRIEF resume" >> "$state/state.txt"
else
  echo "$now $name $step: unit $name-$step, $model, base $base on $branch, load $load; fresh: run-start.sh $name NEXTSTEP $model BRIEF fresh" >> "$state/state.txt"
fi
tail -1 "$state/state.txt"
