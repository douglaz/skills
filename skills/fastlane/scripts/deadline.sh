# Source this when submitting a unit whose agent prompt shows its GNU timeout deadline.
# An empty deadline leaves untimed runs alone and lets timeout reject invalid arguments itself.
prompt_deadline() {
  start=$(date -u +%s.%N) || return
  scale=1
  # Parse with the external GNU printf, whose floating-point conversion accepts the same
  # decimal and hexadecimal forms as timeout. A final d can also be a hexadecimal digit.
  if ! amount=$(LC_ALL=C env printf '%.17g' "$1" 2>/dev/null); then
    case $1 in
      *s) scale=1 ;; *m) scale=60 ;; *h) scale=3600 ;; *d) scale=86400 ;; *) return 0 ;;
    esac
    amount=$(LC_ALL=C env printf '%.17g' "${1%?}" 2>/dev/null) || return 0
  fi
  end=$(LC_ALL=C awk -v start="$start" -v amount="$amount" -v scale="$scale" 'BEGIN {
    seconds = amount * scale
    if (amount ~ /^[0-9.]/ && seconds > 0)
      printf "%.6f", start + seconds
  }') || return
  [ -n "$end" ] || return 0
  date -u -d "@$end" +%FT%TZ
}

work_turn_deadline() {
  deadline=$(prompt_deadline "$1") || return
  [ -n "$deadline" ] || return 0
  case $1 in *[smhd]) duration=$1 ;; *) duration="$1 seconds" ;; esac
  printf ' This turn is stopped at %s, %s after it started (`date -u` gives the time). The limit is a backstop sized for the whole task: use the time you need. If you will not finish, write the partial handoff before then; a time-limit stop is resumed.' "$deadline" "$duration"
}

# Replace only the prompt argument. Calculate after launch-unit.sh has passed its guards and acquired
# the lane's lock, just before calling systemd-run. The submitted command then has the deadline.
run_with_prompt_deadline() {
  case ${FASTLANE_PROMPT_DEADLINE:-} in
    turn:*) suffix=$(work_turn_deadline "${FASTLANE_PROMPT_DEADLINE#turn:}") || return ;;
    reader:*)
      deadline=$(prompt_deadline "${FASTLANE_PROMPT_DEADLINE#reader:}") || return
      suffix=" You have until $deadline." ;;
    *) "$@"; return ;;
  esac
  for arg in "$@"; do
    shift
    if [ "$arg" = "$FASTLANE_TIMED_PROMPT" ]; then arg="$arg$suffix"; fi
    set -- "$@" "$arg"
  done
  "$@"
}
