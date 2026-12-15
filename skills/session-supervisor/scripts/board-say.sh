#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C.UTF-8

fail() {
  printf 'board-say: %s\n' "$2" >&2
  exit "$1"
}

looks_like_dialog() {
  local text=${1,,}
  local numbered='[0-9]+[.)]'
  local approval='wouldyouliketorun|doyouapprove|allowexecutionof|doyouwantto(proceed|make|create|allow)|tabtoamend|esctocancel|enterto(select|confirm)|(approval|permission)required'
  local question='(approve|allow|grant|confirm)[[:blank:]][^?[:cntrl:]]*\?'
  local menu_hint='(press|enter)[^[:cntrl:]]*number|select[^[:cntrl:]]*option|use[^[:cntrl:]]*arrow'
  local compact=${text//[[:space:]]/}
  # Approval phrases can span display rows. Numbered items are matched as-is.
  [[ $text =~ $numbered || $compact == *'(y/n)'* || $compact =~ $approval ||
     $text =~ $question || $text =~ $menu_hint ]]
}

[[ $# == 3 ]] || fail 2 'usage: board-say.sh FROM TO MESSAGE'
from=$1 to=$2 message=$3
[[ -n $message && ${#message} -le 600 && ! $message =~ [[:cntrl:]] &&
   $message != *$'\u2028'* && $message != *$'\u2029'* ]] ||
  fail 2 'send one non-empty line of at most 600 characters; put it in a file and send its path'
if looks_like_dialog "$message"; then
  fail 2 'message resembles a dialog; rephrase it or put the content in a file and send its path'
fi

valid_name() { [[ $1 =~ ^[[:alnum:]_.-]+$ ]]; }

[[ -n ${BOARD_MEMBERS:-} && $BOARD_MEMBERS != *$'\n'* && -n ${BOARD_CHAIR:-} &&
   -n ${BOARD_TMUX_SESSION:-} && ${BOARD_TMUX_SOCKET:-} == /* &&
   -n ${BOARD_LOG:-} && -n ${BOARD_LOCK:-} ]] ||
  fail 2 'set BOARD_MEMBERS, BOARD_CHAIR, BOARD_TMUX_SESSION, BOARD_TMUX_SOCKET, BOARD_LOG and BOARD_LOCK'
valid_name "$BOARD_CHAIR" && valid_name "$BOARD_TMUX_SESSION" || fail 2 'invalid chair or tmux session name'
IFS=$' \t' read -r -a members <<< "$BOARD_MEMBERS"
for member in "${members[@]}"; do
  valid_name "$member" && [[ $member != "$BOARD_CHAIR" ]] || fail 2 'invalid board member name'
done

is_member() {
  local member
  for member in "${members[@]}"; do
    [[ $1 != "$member" ]] || return 0
  done
  return 1
}

[[ $from == "$BOARD_CHAIR" ]] || is_member "$from" || fail 2 'sender must be a board member or the chair'
is_member "$to" || fail 2 'target must be a board member'
[[ $from != "$to" ]] || fail 2 'sender and target must differ'

umask 077
exec 9>> "$BOARD_LOCK" || fail 2 'could not open the board lock'
if flock -E 3 -w 30 9; then
  :
else
  [[ $? != 3 ]] || fail 3 'board lock busy; try again later'
  fail 2 'could not lock the board'
fi

tmux_cmd=(tmux -S "$BOARD_TMUX_SOCKET")

target() {
  # Check the listed session's name too, since tmux can resolve a prefix.
  "${tmux_cmd[@]}" list-panes -s -t "=$BOARD_TMUX_SESSION" \
    -f "#{&&:#{==:#{session_name},$BOARD_TMUX_SESSION},#{==:#{window_name},$to}}" \
    -F '#{pane_id} #{pid} #{pane_pid} #{window_linked} #{pane_dead} #{pane_in_mode} #{pane_current_command} #{b:default-shell}'
}

address=$(target) || fail 2 'could not find the board session'
[[ $address =~ ^(%[0-9]+)\ [0-9]+\ [0-9]+\ 0\ 0\ ([01])\ ([^[:space:]]+)\ ([^[:space:]]+)$ ]] ||
  fail 2 'target needs one live pane in an unlinked window'
pane=${BASH_REMATCH[1]}
[[ ${BASH_REMATCH[2]} == 0 ]] || fail 3 'target pane is in a tmux mode; try again later'
case ${BASH_REMATCH[3]} in
  "${BASH_REMATCH[4]}"|ash|bash|csh|dash|fish|ksh|ksh93|mksh|nu|posh|sh|tcsh|yash|zsh)
    fail 2 'target pane is running a shell' ;;
esac

log_line() {
  local stamp
  stamp=$(date -u +'%Y-%m-%dT%H:%M:%SZ') || return 1
  printf '%s %s\n' "$stamp" "$1" >&8
}

refuse_dialog() {
  if [[ ${1:-} == typed ]]; then
    log_line "[typed, not sent] $from -> $to" || printf 'board-say: could not write the board log\n' >&2
    fail 3 'typed, not sent; could not verify a clear target pane'
  fi
  fail 3 'target pane may show a dialog; try again later'
}

capture() { "${tmux_cmd[@]}" capture-pane -p -J -t "$pane" "$@"; }

find_echo() {
  BOARD_STAGED_LINE="$1" BOARD_SENDER_PREFIX="$from:" awk -v mode="$3" -v cursor="${4:-}" '
    function in_input(first, last, before) {
      if (before !~ /^[[:blank:]]*([❯›>][[:blank:] ]+)?$/) return 0
      # A framed composer can park the terminal cursor in its footer.
      # Only the rows from its prompt to the closing rule are input.
      if (opening && divider > opening)
        return first == opening && last == divider - 1 && prompt < divider
      return first >= prompt && last == cursor
    }

    # Match the whole staged message across display rows, allowing padding and
    # spaces dropped at wraps. Keep the text before and after the matched span.
    function strip_echo(first, column,    row, i, remaining, piece, before) {
      remaining = staged
      before = substr(rows[first], 1, column - 1)
      for (row = first; row <= NR; row++) {
        piece = row == first ? substr(rows[row], column) : rows[row]
        sub(/^[[:space:]]+/, "", piece)
        sub(/[[:space:]]+$/, "", piece)
        if (!length(piece)) return 0
        if (index(piece, remaining) == 1) {
          if (mode != "duplicate" && (piece != remaining || !in_input(first, row, before))) return 0
          for (i = first; i < row; i++) rows[i] = ""
          rows[row] = substr(piece, length(remaining) + 1)
          rows[first] = before rows[first]
          return 1
        }
        if (index(remaining, piece) != 1) return 0
        remaining = substr(remaining, length(piece) + 1)
        sub(/^[[:space:]]+/, "", remaining)
      }
      return 0
    }

    {
      rows[NR] = $0
      if ($0 ~ /^[─╌]{3,}$/) divider = NR
      if ($0 ~ /^[[:blank:]]*[❯›>]([[:blank:] ]|$)/) {
        prompt = NR
        if (rows[NR-1] ~ /^[─╌]+( .+ [─╌]+)?$/) opening = NR
      }
    }
    END {
      staged = ENVIRON["BOARD_STAGED_LINE"]
      sub(/[[:space:]]+$/, "", staged)
      prefix = ENVIRON["BOARD_SENDER_PREFIX"]
      for (i = NR; i > 0; i--) {
        column = index(rows[i], prefix)
        while (column) {
          if (strip_echo(i, column)) {
            if (mode == "duplicate") print "found"
            else for (row = 1; row <= NR; row++) print rows[row]
            exit
          }
          # Scan later prefixes only when checking for a duplicate before typing.
          if (mode != "duplicate") break
          offset = index(substr(rows[i], column + 1), prefix)
          column = offset ? column + offset : 0
        }
      }
      if (mode != "duplicate") exit 1
    }
  ' <<< "$2"
}

before=$(capture) || fail 2 'could not read the target pane'
text="$from: $message"
duplicate=$(find_echo "$text" "$before" duplicate) || fail 2 'could not check the target pane for an identical message'
if [[ -z $duplicate ]] && looks_like_dialog "$before"; then refuse_dialog; fi
exec 8>> "$BOARD_LOG" || fail 2 'could not open the board log'
if [[ -n $duplicate ]]; then
  log_line "[identical message on screen, nothing typed] $from -> $to" || printf 'board-say: could not write the board log\n' >&2
  fail 3 'identical message on screen, nothing typed'
fi
[[ $(target) == "$address" ]] || fail 2 'target pane changed before typing'
literal=$text
# tmux parses a trailing semicolon in an argv item before send-keys sees it.
if [[ $literal == *';' ]]; then literal=${literal%;}'\;'; fi
"${tmux_cmd[@]}" send-keys -t "$pane" -l -- "$literal" || fail 2 'could not type the message'
sleep 1
# Count joined lines through the cursor. Keep soft wraps joined in the full
# capture too, so a wrap cannot split a dialog marker. Separate the two
# captures with a control character that cannot appear in displayed text.
frame=$(capture -E '#{cursor_y}' \; \
  display-message -p -t "$pane" $'\037' \; capture-pane -p -J -t "$pane") || refuse_dialog typed
cursor=$(printf %s "${frame%%$'\037'*}" | wc -l)
after=${frame#*$'\037\n'}
if [[ $after == "$frame" || $after == "$before" ]] ||
   ! remaining=$(find_echo "$text" "$after" remainder "$cursor") ||
   looks_like_dialog "$remaining"; then
  refuse_dialog typed
fi
[[ $(target) == "$address" ]] || refuse_dialog typed
"${tmux_cmd[@]}" send-keys -t "$pane" Enter || fail 2 'could not send Enter'
log_line "$from -> $to: $message" || fail 2 'could not write the board log'
