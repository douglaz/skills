#!/bin/sh
# usage: relay-pane.sh PANE BASE64_TEXT   (runs on the machine that owns the pane; relay.sh calls it)
# Exit 0 = seen, 1 = dialog, 2 = bad target or text, 3 = unsafe composer, 4 = delivery unconfirmed.
exec python3 -I - "$@" <<'PY'
import base64
import binascii
import re
import subprocess
import sys
import time
import unicodedata

pane, payload = sys.argv[1:]
sgr = re.compile(r"\x1b\[([0-9;:]*)m")
prompt = re.compile(r"^[ \t]*❯(?:[ \t\u00a0]|$)")
rule = re.compile(r"[─╌]{3,}")
dialog = re.compile(
    r"Esc to cancel|Enter to select|Enter to confirm|Do you want to (proceed|make|create|allow)"
)


def finish(code, message):
    print(f"{pane}: {message}")
    sys.exit(code)


def tmux(*args):
    return subprocess.run(
        ("tmux", *args), capture_output=True, encoding="utf-8", errors="replace"
    )


def capture():
    result = tmux("display-message", "-p", "-t", pane, "#{pane_current_command}:#{pane_height}",
                  ";", "capture-pane", "-p", "-e", "-t", pane, "-S", "-80")
    if result.returncode:
        finish(2, "cannot read target pane")
    metadata, _, screen = result.stdout.partition("\n")
    command, _, height = metadata.partition(":")
    if not height.isdecimal():
        finish(2, "cannot read target pane height")
    styled = screen.splitlines()
    plain = [sgr.sub("", line).rstrip() for line in styled]
    return command, styled, plain, max(0, len(plain) - int(height))


def composer_box(lines, viewport):
    rules = [index for index in range(viewport, len(lines)) if rule.fullmatch(lines[index])]
    if len(rules) < 2:
        return None
    top, bottom = rules[-2:]
    footer = [line for line in lines[bottom + 1:] if line]
    if (bottom <= top + 1 or lines[top] != lines[bottom] or len(footer) > 4 or
            any(prompt.match(line) for line in footer) or not prompt.match(lines[top + 1])):
        return None
    # An apparent composer inside another prompt can be part of a multiline draft.
    if any(lines[index] == lines[bottom] and prompt.match(lines[index + 1])
           for index in rules[:-2]):
        return None
    return top, bottom


def inspect():
    command, styled, plain, viewport = capture()
    box = composer_box(plain, viewport)
    context = plain[viewport:box[0]] + plain[box[1] + 1:] if box else plain[viewport:]
    # A prior user message can quote the dialog labels verbatim.
    context = [line for line in context if line and not prompt.match(line)]
    if any(dialog.search(line) for line in context[-15:]):
        finish(1, "dialog open, not submitting")
    if command != "claude" or box is None:
        finish(3, "cannot identify the active Claude Code composer")
    return styled, plain, box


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


def authorized_rows(lines, box, text):
    top, _ = box
    rows = input_rows(lines, box)
    prompt_width = columns(prompt.match(lines[top + 1])[0])
    width = columns(lines[top]) - prompt_width
    continuation = rows[1:]
    padding = " " * prompt_width
    # Some composers align every continuation with the text after the prompt.
    if all(row.startswith(padding) for row in continuation):
        rows[1:] = [row[prompt_width:] for row in continuation]
    remaining = text.rstrip()
    for index, row in enumerate(rows):
        if not row or not remaining.startswith(row):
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


try:
    text = base64.b64decode(payload, validate=True).decode("utf-8").replace("\n", " ")
except (binascii.Error, UnicodeDecodeError):
    finish(2, "invalid relay text")
if not text.strip() or re.search(r"[\x00-\x1f\x7f]", text):
    finish(2, "relay text is empty or contains control characters")

styled, plain, box = inspect()
top, bottom = box
rows = input_rows(plain, box)
if bottom != top + 2 or (rows[0].strip() and not dim_only(styled[top + 1].split("❯", 1)[1])):
    finish(3, "real draft in the box, not typing")
before = [line for line in plain[:top] if line]

if tmux("send-keys", "-t", pane, "-l", "--", text).returncode:
    finish(4, "could not type relay text")
time.sleep(0.5)
_, staged, box = inspect()
if not authorized_rows(staged, box, text):
    finish(3, "composer does not match the authorized text, not submitting")
if tmux("send-keys", "-t", pane, "Enter").returncode:
    finish(4, "could not submit relay text")

time.sleep(4)
command, _, after, viewport = capture()
box = composer_box(after, viewport)
if command != "claude" or box is None:
    finish(4, "submission not confirmed")
new = added_rows(before, [line for line in after[:box[0]] if line])
for index, line in enumerate(new):
    if prompt.match(line) and matching_rows([prompt.sub("", line, count=1), *new[index + 1:]], text):
        finish(0, "typed, seen in pane")
finish(4, "submission not confirmed")
PY
