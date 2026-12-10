#!/bin/sh
# usage: relay-pane.sh PANE BASE64_TEXT   (runs on the machine that owns the pane; relay.sh calls it)
# The watchdog also uses --watchdog-state PANE, --nudge PANE BASE64_TEXT and --escape-question PANE ID.
# Exit 0 = seen, 1 = dialog, 2 = bad target or text, 3 = unsafe composer, 4 = delivery unconfirmed.
exec python3 -I - "$@" <<'PY'
import base64
import binascii
import hashlib
import math
import os
import re
import subprocess
import sys
import time
import unicodedata

args = sys.argv[1:]
action = args.pop(0) if args and args[0].startswith("--") else "--relay"
if (action not in {"--relay", "--state", "--watchdog-state", "--nudge", "--escape-question"} or
        len(args) != (1 if action in {"--state", "--watchdog-state"} else 2)
        or not re.fullmatch(r"%[0-9]+", args[0])):
    sys.exit("invalid pane action or target")
pane = args[0]
socket = os.environ.get("SUPERVISOR_TMUX_SOCKET") if action != "--relay" else None
tmux_command = ("tmux", "-S", socket) if socket else ("tmux",)
sgr = re.compile(r"\x1b\[([0-9;:]*)m")
prompt = re.compile(r"^[ \t]*❯(?:[ \t\u00a0]|$)")
rule = re.compile(r"[─╌]{3,}")
labelled_rule = re.compile(r"[─╌]+ (\S(?:.*\S)?) [─╌]+")
dialog = re.compile(r"Esc to cancel|Enter to select|Enter to confirm")
spinner = re.compile(r"…[ \t]*\([0-9]+[hms]|esc to interrupt")
question_tabs = re.compile(r"←(?:[☐☒][^☐☒✔←→]+)+✔Submit→")
question_help = re.compile(
    r"Entertoselect·(?:↑/↓tonavigate|Tab/Arrowkeystonavigate)"
    r"(?:·ntoaddnotes)?(?:·Tabtoswitchquestions)?·Esctocancel"
)
chat_option = re.compile(r"❯?(?:[1-9][0-9]*\.)?Chataboutthis")
question_overflow = re.compile(r"↑[1-9][0-9]*morelines?")
numbered_option = re.compile(r"^(?:  |❯ )[1-9][0-9]*\.")
selected_option = re.compile(r"^ *❯ +(?:[1-9][0-9]*\.|Next$|Submit$)")
mode_status = re.compile(
    r"⏵⏵ auto mode on(?: \(shift\+tab to cycle\))?(?: · PR #[0-9]+)?(?: · ← for agents)?"
)
mode_start = re.compile(r"^ *⏵⏵(?: |$)")
free_text_option = re.compile(r"❯?[1-9][0-9]*\.(?:\[[xX]?\])?Typesomething\.?(?:❯?(?:Next|Submit))?")


def pane_label(label):
    # Terminal rows can break inside words as well as between them.
    return r"\s+".join(r"(?:\n[ \t]*)?".join(map(re.escape, word)) for word in label.split())


permission = re.compile("|".join(pane_label(label) for label in (
    "Do you want to proceed",
    "Do you want to make",
    "Do you want to create",
    "Do you want to allow",
    "Tab to amend",
)))


def finish(code, message):
    print(f"{pane}: {message}")
    sys.exit(code)


def tmux(*args):
    return subprocess.run(
        (*tmux_command, *args), capture_output=True, encoding="utf-8", errors="replace"
    )


def capture():
    result = tmux("display-message", "-p", "-t", pane,
                  "#{pane_current_command}:#{pane_height}:#{pid}:#{pane_pid}:#{pane_in_mode}:#{pane_width}",
                  ";", "capture-pane", "-p", "-e", "-t", pane, "-S", "-80")
    if result.returncode:
        return None
    metadata, _, screen = result.stdout.partition("\n")
    fields = metadata.split(":")
    if len(fields) != 6 or not all(field.isdecimal() for field in fields[1:]):
        return None
    command, height, server_pid, pane_pid, mode, width = fields
    styled = screen.splitlines()
    plain = [sgr.sub("", line).rstrip() for line in styled]
    viewport = max(0, len(plain) - int(height))
    return command, styled, plain, viewport, (server_pid, pane_pid), int(mode), (int(width), int(height))


def composer_box(lines, viewport):
    rules = [index for index in range(viewport, len(lines)) if rule.fullmatch(lines[index])]
    if not rules:
        return None, False
    bottom = rules[-1]
    footer = [line for line in lines[bottom + 1:] if line]
    if len(footer) > 4 or any(prompt.match(line) for line in footer):
        return None, False

    bottom_rule = lines[bottom]
    width = columns(bottom_rule)
    openings = []
    for index in range(viewport, bottom - 1):
        if not prompt.match(lines[index + 1]):
            continue
        line = lines[index]
        label = labelled_rule.fullmatch(line)
        if line == bottom_rule or (label and label[1].isprintable() and columns(line) == width):
            openings.append(index)
    if not openings:
        return None, False
    top = openings[0]
    # A second opening or divider can be part of a draft. Its text cannot authorize Escape.
    if len(openings) > 1 or (len(rules) > 1 and rules[-2] > top):
        return None, True
    return (top, bottom), False


def compact(rows):
    # The renderer can break either between or inside words as the width changes.
    return "".join("".join(rows).split())


def rendered_text(rows):
    return " ".join(row.strip() for row in rows if row.strip())


def question_header(rows):
    if "" not in rows:
        return "", []
    blank = rows.index("")
    return " ".join(rendered_text(rows[:blank]).split()), rows[blank + 1:]


def question_view(lines, width, rule_line):
    while lines and not lines[-1]:
        lines.pop()
    for index in range(len(lines) - 1, -1, -1):
        row = lines[index]
        if row == rule_line or not row or prompt.match(row) or numbered_option.match(row):
            break
        if mode_start.match(row):
            status = lines[index:]
            # Only consume continuations that could have wrapped at the pane edge.
            if mode_status.fullmatch(rendered_text(status)) and all(
                columns(before) + 1 + columns(after.split()[0]) > width
                for before, after in zip(status, status[1:])
            ):
                del lines[index:]
            break
    return lines


def has_composer_opening(lines, limit, width, rule_line):
    # A partial redraw can leave an opening without a matching bottom rule.
    return any(prompt.match(row) and (above == rule_line or (
        labelled_rule.fullmatch(above) and columns(above) == width
    )) for above, row in zip(lines[:limit], lines[1:limit]))


def question_body(lines, width):
    # A question must occupy the bottom of the viewport. A quoted block above
    # another UI cannot borrow that UI's controls, even with the same help text.
    rule_line = "─" * width
    lines = question_view(lines, width, rule_line)
    borders = [index for index, line in enumerate(lines) if line == rule_line]
    if not borders:
        return None
    divider = borders[-1]
    header, rows = question_header(lines[divider + 1:])
    heading, summary = question_header(rows)
    if question_tabs.fullmatch(compact([header])) and heading == "Review your answers":
        # The review tab has no lower divider or help line. Require its menu
        # as well as its heading and the question tab strip above both.
        if (not has_composer_opening(lines, divider, width, rule_line) and
                re.search(r"(?:❯1\.Submitanswers2\.Cancel|1\.Submitanswers❯2\.Cancel)$", compact(summary))):
            return (header, heading, rendered_text(summary)), [], False
        return None

    tail = compact(lines[divider + 1:])
    chat = chat_option.match(tail)
    if chat is None:
        return None
    help_text = tail[chat.end():]
    overflow = question_overflow.match(help_text)
    if overflow:
        help_text = help_text[overflow.end():]
    if not question_help.fullmatch(help_text):
        return None

    clipped = len(borders) == 1
    if not clipped:
        opening = borders[-2]
        if has_composer_opening(lines, opening, width, rule_line):
            return None
        header, body = question_header(lines[opening + 1:divider])
        tab_strip = compact([header])
        if not (question_tabs.fullmatch(tab_strip) or re.fullmatch(r"[☐☒][^☐☒✔←→]+", tab_strip)):
            return None
        if not chat[0].startswith("❯") and not any(selected_option.match(row) for row in body):
            return None
    elif overflow and not has_composer_opening(lines, divider, width, rule_line):
        # The lower divider, chat action, scroll notice and numbered menu are
        # still visible when a tall question's heading has scrolled out.
        header = ""
        body = lines[:divider]
    else:
        return None

    if not any(numbered_option.match(row) for row in body):
        return None
    body = question_menu(body)
    starts = [index for index, row in enumerate(body) if numbered_option.match(row)]
    first = body[:starts[0]]
    if not clipped and all(not row or re.match(r"^ *│ ", row) for row in first):
        first = [re.sub(r"^ *│ ", "", row) for row in first]
    options = [rendered_text(body[i:j]) for i, j in zip(starts, (*starts[1:], len(body)))]
    # Built-in actions alone cannot establish continuity across a resize.
    choices = [option for option in options if not free_text_option.fullmatch(compact([option]))]
    return (header, rendered_text(first), *options, chat[0]), choices, clipped


def question_menu(rows):
    # The preview panel is laid out alongside the options. Its frame and how
    # much of the preview fits can change without a new selection.
    for index, row in enumerate(rows):
        if numbered_option.match(row) and (box := re.search(r"(?<= )┌─+┐$", row)):
            preview = columns(row[:box.start()])
            return rows[:index] + [before_column(option, preview) for option in rows[index:]]
    return rows


def before_column(row, column):
    for index, char in enumerate(row):
        column -= columns(char)
        if column < 0:
            return row[:index]
    return row


def digest(parts):
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def inspect():
    screen = capture()
    if screen is None:
        return "gone", "", None, None, None, None
    command, styled, plain, viewport, identity, mode, (width, height) = screen
    if mode:
        return "unknown", "", None, None, None, identity
    box, ambiguous = composer_box(plain, viewport)
    context = plain[viewport:box[0]] + plain[box[1] + 1:] if box else plain[viewport:]
    # A prior user message can quote the dialog labels verbatim.
    context = [line for line in context if line and not prompt.match(line)]
    recent = "\n".join(context[-15:])
    bottom = "\n".join(context[-8:])
    question_id = ""
    question = (question_body(plain[viewport:], width)
                if command == "claude" and box is None and not ambiguous else None)
    if question:
        state = "question"
        content, choices, clipped = question
        question_id = digest((*identity, *content))
        if action == "--watchdog-state":
            # The watchdog compares complete choices only when the viewport changes
            # and the same menu is partially visible. The final guard uses the digest.
            scope = digest((*identity, content[-1]))
            menu = "".join(f"{digest([choice])}," for choice in choices)
            question_id = f"{question_id}.{width}x{height}.{scope}.{int(clipped)}.{menu}"
    elif permission.search(recent):
        state = "permission"
    elif dialog.search(recent):
        state = "dialog"
    elif command == "claude" and spinner.search(bottom):
        state = "busy"
    elif command != "claude" or box is None:
        state = "unknown"
    elif empty_box(styled, plain, box):
        state = "idle-empty"
    else:
        state = "idle-draft"
    return state, question_id, styled, plain, box, identity


def relay_composer(typed=False):
    state, _, styled, plain, box, identity = inspect()
    remainder = "; relay text may be left in the composer" if typed else ""
    if state == "gone":
        finish(2, "cannot read target pane" + remainder)
    if state in {"question", "permission", "dialog"}:
        finish(1, "dialog open, not submitting" + remainder)
    if state == "unknown" or box is None or (action == "--nudge" and state == "busy"):
        finish(3, "cannot identify an available Claude Code composer" + remainder)
    top, bottom = box
    indent = plain[top + 1].partition("❯")[0]
    signature = (identity, state == "busy", plain[top], plain[bottom], indent)
    return styled, plain, box, signature


def input_rows(lines, box):
    top, bottom = box
    first = prompt.sub("", lines[top + 1], count=1)
    return [first, *lines[top + 2:bottom]]


def dim_only(draft):
    plain, *styles = sgr.split(draft)
    if plain.strip():
        return False
    visible = [(style, segment.rstrip()) for style, segment in zip(styles[::2], styles[1::2])
               if segment.strip()]
    # Claude can draw the first cell of its startup suggestion as an inverse cursor.
    if visible and visible[0] == ("7", "T"):
        if not re.fullmatch(r'Try "[^"]+"', "".join(segment for _, segment in visible)):
            return False
        visible = visible[1:]
    return bool(visible) and all(style in {"2", "0;2"} for style, _ in visible)


def empty_box(styled, plain, box):
    top, bottom = box
    return bottom == top + 2 and (
        not input_rows(plain, box)[0].strip() or dim_only(styled[top + 1].split("❯", 1)[1])
    )


def matching_rows(rows, text):
    # A hard wrap can split a word or place its separating space at the row boundary.
    remaining = text.strip()
    for count, row in enumerate(rows, start=1):
        row = row.strip()
        if not row or not remaining.startswith(row):
            break
        remaining = remaining[len(row):].lstrip(" ")
        if not remaining:
            return count
    return None


def columns(text):
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1
               for char in text if not unicodedata.combining(char) and unicodedata.category(char) != "Cf")


def authorized_rows(lines, box, text, reserve_cols):
    top, bottom = box
    rows = input_rows(lines, box)
    prompt_width = columns(prompt.match(lines[top + 1])[0])
    width = columns(lines[bottom]) - prompt_width - reserve_cols
    continuation = rows[1:]
    padding = " " * prompt_width
    # Some composers align every continuation with the text after the prompt.
    if all(row.startswith(padding) for row in continuation):
        rows[1:] = [row[prompt_width:] for row in continuation]
    remaining = text.rstrip()
    for index, row in enumerate(rows):
        if not row or columns(row) > width or not remaining.startswith(row):
            return False
        remaining = remaining[len(row):]
        if not remaining:
            return index == len(rows) - 1
        # A rendered break within a token can also be a newline in the input.
        next_word = re.match(r" +[^ ]+", remaining)
        if next_word is None or columns(row + next_word[0]) <= width:
            return False
        remaining = remaining.lstrip(" ")
    return False


def added_rows(before, after):
    if not before:
        return after
    # Captures can slide as history scrolls. Require an overlap before calling
    # any later row new, so a previously visible identical message cannot count.
    for overlap in range(min(len(before), len(after)), 0, -1):
        if before[-overlap:] == after[:overlap]:
            return after[overlap:]
    return []


if action in {"--state", "--watchdog-state", "--escape-question"}:
    state, question_id, *_ = inspect()
    if action in {"--state", "--watchdog-state"}:
        print(f"question {question_id}" if question_id else state)
        sys.exit(0)
    if state != "question" or question_id != args[1].partition(".")[0]:
        finish(1, "question dialog changed, not sending Escape")
    if tmux("send-keys", "-t", pane, "Escape").returncode:
        finish(4, "could not send Escape")
    finish(0, "sent Escape")

try:
    text = base64.b64decode(args[1], validate=True).decode("utf-8").replace("\n", " ")
except (binascii.Error, UnicodeDecodeError):
    finish(2, "invalid relay text")
if not text.strip() or re.search(r"[\x00-\x1f\x7f]", text):
    finish(2, "relay text is empty or contains control characters")
if re.search(r"\[Pasted text #[0-9]+\]", text):
    finish(2, "relay text contains a paste placeholder that cannot be verified")

try:
    chunk_chars = int(os.environ.get("SUPERVISOR_RELAY_CHUNK_CHARS", "200"))
    pause = float(os.environ.get("SUPERVISOR_RELAY_PAUSE_SEC", "1"))
    max_chars = int(os.environ.get("SUPERVISOR_RELAY_MAX_CHARS", "3000"))
    reserve_cols = int(os.environ.get("SUPERVISOR_RELAY_WRAP_RESERVE_COLS", "2"))
    if chunk_chars <= 0 or not math.isfinite(pause) or pause <= 0 or max_chars <= 0 or reserve_cols < 0:
        raise ValueError
except ValueError:
    finish(2, "invalid relay chunk size, pause, message limit or wrap reserve")
if len(text) > max_chars:
    finish(2, f"relay text exceeds the {max_chars}-character limit")

styled, plain, box, signature = relay_composer()
if not empty_box(styled, plain, box):
    finish(3, "real draft in the box, not typing")
before = [line for line in plain[:box[0]] if line]
previous_rows = styled[box[0] + 1:box[1]]

for start in range(0, len(text), chunk_chars):
    end = min(start + chunk_chars, len(text))
    piece = text[start:end]
    # tmux parses an argument's trailing semicolon before send-keys sees it.
    if piece.endswith(";"):
        piece = piece[:-1] + r"\;"
    if tmux("send-keys", "-t", pane, "-l", "--", piece).returncode:
        finish(4, "could not type relay text; relay text may be left in the composer")
    settle = pause if end < len(text) else 0.5
    for attempt, delay in enumerate((settle, pause)):
        time.sleep(delay)
        styled, staged, box, current_signature = relay_composer(typed=True)
        if current_signature != signature:
            finish(3, "composer changed, not submitting; relay text may be left in the composer")
        current_rows = styled[box[0] + 1:box[1]]
        empty = empty_box(styled, staged, box)
        if not empty and authorized_rows(staged, box, text[:end], reserve_cols):
            break
        # An unchanged composer can still be waiting to redraw this piece.
        if attempt or current_rows != previous_rows:
            remainder = "" if empty else "; text left in the composer"
            finish(3, "composer does not match the authorized text, not submitting" + remainder)
    previous_rows = current_rows

if tmux("send-keys", "-t", pane, "Enter").returncode:
    finish(4, "could not submit relay text")

time.sleep(4)
screen = capture()
if screen is None:
    finish(4, "submission not confirmed")
command, _, after, viewport, _, _, _ = screen
box, _ = composer_box(after, viewport)
if command != "claude" or box is None:
    finish(4, "submission not confirmed")
new = added_rows(before, [line for line in after[:box[0]] if line])
for index, line in enumerate(new):
    if prompt.match(line) and matching_rows([prompt.sub("", line, count=1), *new[index + 1:]], text):
        finish(0, "typed, seen in pane")
finish(4, "submission not confirmed")
PY
