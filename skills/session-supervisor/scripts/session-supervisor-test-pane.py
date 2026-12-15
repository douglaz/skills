import os
import select
import subprocess
import sys
import textwrap
import tty
import unicodedata

state, trace, expected = sys.argv[1:]
tty.setraw(0)
size = os.get_terminal_size(0)
height = size.lines
burst = state.startswith("burst-")
labelled = state.startswith("labelled-")
if labelled:
    state = state.removeprefix("labelled-")
compact = state in {
    "hard-wrap", "aligned-wrap", "mixed-wrap", "split-token", "manual-break",
}
rule = "─" * (40 if compact else size.columns)
top = rule[:-12] + " plivno 雪 ─" if labelled else rule
aligned = state in {"aligned-wrap", "mixed-wrap"}
mark = "  ❯\u00a0" if aligned else "❯\u00a0"
wrap_width = len(rule) - len(mark) - 2
footer = "Enter to select · Esc to cancel"
wrapped = "x" * 176 + "nsec1abcdefghijklmnopqrstuvwxyz88"
hard_key = "QVZ" * 19 + "Q"
adjacent_key = "AZQ" * 19 + "Z"
noisy_key = "GYH" * 19 + "N"
transcript = []
if state in {"old-echo", "moving-echo"}:
    transcript.append(mark + expected)
if state == "moving-echo":
    transcript.extend(f"Earlier row {index}" for index in range(height - 5))
if state == "board-quoted-list":
    transcript.extend(["> 1. Compare timings", "  Use the same inputs", "> 2. Record the result"])


def frame(rows):
    rows = rows[-height:]
    screen = "\x1b[H" + "\r\n".join("\x1b[2K" + row for row in rows) + "\x1b[J"
    os.write(1, screen.encode())


def wrapped_rows(text):
    rows = []
    while text:
        used = 0
        for end, char in enumerate(text):
            if unicodedata.category(char) in {"Mn", "Me", "Cf"}:
                continue
            used += 2 if unicodedata.east_asian_width(char) in "WF" else 1
            if used > wrap_width:
                break
        else:
            rows.append(text.rstrip(" "))
            break

        space = text.rfind(" ", 0, end + 1)
        if space > 0:
            end = space
        rows.append(text[:end].rstrip(" "))
        text = text[end:].lstrip(" ")
    return rows or [""]


def composer(rows, extra_footer=False, pad=True):
    first, *continuation = rows
    if pad:
        continuation = [" " * len(mark) + row for row in continuation]
    if state == "mixed-wrap" and continuation:
        continuation[-1] = continuation[-1][1:]
    footers = ["fixture footer", "auto mode on"] if extra_footer else ["fixture footer"]
    frame([*transcript, top, mark + first, *continuation, rule, *footers])


def question_rows(kind):
    # Dialog chrome and wrap points from private captures. The content is sample text.
    tabs = "←  ☐ Color  ☐ Size  ☐ Shape  ☐ Speed  ✔ Submit  →"
    if kind == "last":
        return [rule, tabs, "", "Review your answers", "", "⚠ Some questions are unanswered", "",
                "❯ 1. Submit answers", "  2. Cancel"]
    clipped = kind.endswith("-clipped")
    kind = kind.removesuffix("-clipped")
    heading = " ☐ Color" if kind == "single" else tabs
    sample = kind.removeprefix("tab-") if kind.startswith("tab-") else "1"
    rows = [rule, *textwrap.wrap(heading, size.columns), "", f"Which sample for tab {sample}?", ""]
    chat = "  4. Chat about this"
    help_text = "Enter to select · Tab/Arrow keys to navigate · Esc to cancel"
    if kind == "single":
        help_text = "Enter to select · ↑/↓ to navigate · Esc to cancel"
    if kind == "preview":
        rows += ["❯ 1. Sample A                 ┌──────────────────┐",
                 "  2. Sample B                 │ Sample preview   │",
                 "                              ├─── ✂ ─── 6 lines",
                 "                              hidden ┤",
                 "                              └──────────────────┘",
                 "", "                              Notes: press n to add",
                 "                                     notes", ""]
        chat = "  Chat about this"
        help_text = ("Enter to select · ↑/↓ to navigate · n to add notes · "
                     "Tab to switch questions · Esc to cancel")
    elif kind in {"multi", "multi-submit"}:
        rows += ["❯ 1. [ ] Sample A", "         First sample", "  2. [ ] Sample B",
                 "         Second sample", "  3. [ ] Sample C", "         Third sample",
                 "  4. [ ] Type something", "     Submit" if kind == "multi-submit" else "     Next"]
        chat = "  5. Chat about this"
    elif kind in {"long", "long-highlight"}:
        # At 54x28 the live capture put the selected option on the first row.
        description_rows = (5, 5, 4, 4) if kind == "long-highlight" else (7, 7, 7, 7)
        for number, length in enumerate(description_rows, 1):
            rows += [f"{'❯' if number == 1 else ' '} {number}. Sample {number}"]
            rows += ["     This sentence describes the sample."] * length
        rows += ["  5. Type something."]
        chat = "  6. Chat about this"
    else:
        rows += ["❯ 1. Sample A", "     First sample", "  2. Sample B",
                 "     Second sample", "  3. Type something."]
    overflow = {"long": " ↑ 22 more lines", "long-highlight": " ↑ 16 more lines"}
    rows += [rule, chat, overflow.get(kind, " ↑ 2 more lines" if clipped else "")]
    if kind == "split":
        return rows + textwrap.wrap(help_text.removesuffix("Esc to cancel"), size.columns) + ["Esc to can", "cel"]
    return rows + textwrap.wrap(help_text, size.columns)


if state.startswith("question-"):
    kind = state.removeprefix("question-")
    if kind == "permission":
        frame([*question_rows("tabbed"), "Do you want to", "proce", "ed?", "  1. Yes", "❯ 2. No"])
    elif kind == "trust":
        frame([*question_rows("tabbed"), "Trust this folder?", "❯ 1. Yes", "  2. No", "Enter to confirm"])
    elif kind == "login":
        frame([*question_rows("tabbed"), "Choose a sign-in method", "❯ 1. Continue", "  2. Cancel"])
    elif kind == "confirm":
        frame([rule, "Confirm the selection", "", "Review your answers", "", "⚠ Review the selection",
               "", "❯ 1. Submit answers", "  2. Cancel"])
    elif kind == "status-confirm":
        frame([*question_rows("tabbed"), "  ⏵⏵ auto mode on (shift+tab to cycle) · ← for agents",
               "Press Enter to confirm"])
    elif kind == "composer":
        composer(["Draft with a quoted dialog", *question_rows("tabbed")], pad=False)
    elif kind == "partial-composer":
        frame([rule, "❯ Draft with a quoted dialog", *question_rows("tabbed")])
    elif kind == "partial-composer-review":
        frame([rule, "❯ Draft with a quoted dialog", *question_rows("last")])
    elif kind == "partial-composer-chat":
        rows = question_rows("tabbed")
        rows[rows.index("  4. Chat about this")] = "❯ 4. Chat about this"
        frame([rule, "❯ Draft with a quoted dialog", *rows])
    elif kind == "partial-composer-long-highlight":
        rows = question_rows("long-highlight")
        first = rows.index("❯ 1. Sample 1")
        # Make space for the opening and status. The longer footer forces
        # question recognition to check the opening independently.
        frame([rule[:-12] + " Draft " + "─" * 5, "❯ 1. Draft with a quoted dialog",
               *rows[first + 3:], "  ⏵⏵ auto mode on"])
    elif kind in {"partial-composer-clipped", "partial-composer-prompt", "partial-composer-numbered",
                  "partial-composer-numbered-suffix"}:
        rows = question_rows("multi-clipped")
        if kind == "partial-composer-numbered-suffix":
            rows = rows[rows.index("  2. [ ] Sample B"):]
            draft = "1. Draft with a quoted dialog"
        else:
            rows = rows[rows.index("❯ 1. [ ] Sample A"):]
            rows[0] = "  1. [ ] Sample A"
            rows[rows.index("  5. Chat about this")] = "❯ 5. Chat about this"
            draft = "1. Draft with a quoted dialog" if kind == "partial-composer-numbered" else "Draft with a quoted dialog"
        frame([rule[:-12] + " Draft " + "─" * 5, "❯ " + draft, *rows])
    elif kind == "partial-composer-split":
        frame([rule, "❯ Draft with a quote", *question_rows("split")])
    elif kind == "quote":
        frame(["Here is the question UI:", *[f"  {row[:size.columns - 2]}" for row in question_rows("single")]])
    elif kind in {"multi-description-clipped", "multi-duplicate", "multi-two-highlights"}:
        rows = question_rows("multi-clipped")
        if kind == "multi-description-clipped":
            rows[rows.index("         First sample")] = "         ❯ Next"
        elif kind == "multi-duplicate":
            rows[rows.index("  3. [ ] Sample C")] = "  2. [ ] Sample C"
        else:
            rows[rows.index("  5. Chat about this")] = "❯ 5. Chat about this"
        frame(rows)
    elif kind in {"multi-next-selected", "multi-next-and-chat", "multi-next-repeated"}:
        rows = question_rows("multi-clipped")
        rows[rows.index("❯ 1. [ ] Sample A")] = "  1. [ ] Sample A"
        rows[rows.index("     Next")] = "❯ Next"
        if kind == "multi-next-and-chat":
            rows[rows.index("  5. Chat about this")] = "❯ 5. Chat about this"
        elif kind == "multi-next-repeated":
            rows[rows.index("         Second sample")] = "❯ Next"
        frame(rows)
    else:
        frame(question_rows(kind))
elif state == "board-dialog":
    frame(expected.splitlines())
elif state == "board-plain":
    if expected:
        transcript.extend([rule, mark + expected, rule])
    frame([*transcript, "fixture footer", "› "])
elif state == "dialog":
    frame(["Fixture question for reader@example.invalid?",
           "Waiting on your decision about npub1abcdefghijklmnopqrstuvwxyz02.",
           wrapped, "Explicitly wrapped key ns", "ec1" + hard_key[:13], hard_key[13:],
           "nsec1" + "q" * 54, "nsec1" + adjacent_key,
           "Overlapping pane key NSEC1" + noisy_key[:13], noisy_key[13:], "SEC1 extra text",
           footer, mark])
elif state == "inactive":
    frame(["Old output with a prompt follows", mark, "No active composer"])
elif state == "clip-key":
    clip_key = "KMQZ" * 14 + "KM"
    frame(["x" * 174 + " nsec1" + clip_key[:10], clip_key[10:], "clipping fixture"])
elif state in {"limit-retry", "retry-scrollback", "retry-split-rows"}:
    retry_line = "Usage LIMIT Reached · RETRYING IN 3 hours"
    if state == "retry-scrollback":
        os.write(1, ("\r\n".join([retry_line] + ["Previous output"] * (height + 5)) + "\r\n").encode())
        composer([""])
    elif state == "retry-split-rows":
        frame(["Usage LIMIT Reached", "RETRYING IN 3 hours", "retry fixture ready"])
    else:
        frame([retry_line, "retry fixture ready"])
else:
    if state == "open-dialog":
        transcript.append(footer)
    composer({
        "dim": ['\x1b[7mT\x1b[0m\x1b[2mry "suggested text"\x1b[0m'],
        "draft": ["Owner draft"],
        "mixed": ["Owner draft \x1b[2mSuggested suffix\x1b[0m"],
        "multiline": ["", "Owner draft continues below the first row"],
        "ambiguous": ["Owner draft above an inner divider", rule, mark],
        "ambiguous-label": ["Owner draft above an inner divider", top, mark],
    }.get(state, [""]), state == "extra-footer", pad=False)

def read_keys():
    keys = os.read(0, 4096)
    # Group bytes separated by less than 50 ms, regardless of the read boundaries.
    while burst and keys and select.select([0], [], [], 0.05)[0]:
        more = os.read(0, 4096)
        if not more:
            break
        keys += more
    return keys


with open(trace, "ab", buffering=0) as received:
    line = bytearray()
    pasted = False
    extra_footer = state == "extra-footer"
    while keys := read_keys():
        received.write(keys)
        if state == "burst-delayed" and not line:
            redraw = os.path.join(os.environ["TMUX_TMPDIR"], "delayed-redraw")
            while not os.path.exists(redraw):
                select.select([], [], [], 0.01)
        if burst and len(keys.decode(errors="replace").rstrip("\r")) > 800:
            pasted = True
        for key in keys:
            if key == 13:
                if state in {"staged-after-enter", "unrecognized-after-enter"}:
                    extra_footer = True
                    continue
                if state not in {"late-dialog", "old-echo"}:
                    first, *rest = wrapped_rows(line.decode(errors="replace"))
                    transcript.extend([mark + first, *rest])
                line.clear()
            else:
                line.append(key)
        if state in {"late-dialog", "burst-dialog"}:
            frame([*transcript, footer])
        elif state == "board-inline-approval":
            frame(["Continue? (y/n) " + line.decode(errors="replace")])
        elif state == "board-split-approval":
            frame([mark + line.decode(errors="replace"), "Do you want to", "proce", "ed?"])
        elif state == "board-late-menu":
            # The terminal wraps between the option number and its period.
            frame([" " * (size.columns - 2) + "11. Check", top,
                   mark + line.decode(errors="replace"), rule, "fixture footer"])
        elif state == "board-plain":
            frame([*transcript, "fixture footer", "› " + line.decode(errors="replace")])
        elif state == "board-hidden-echo":
            frame(["fixture redrawn without echo"])
        else:
            text = line.decode(errors="replace")
            if pasted or (state == "burst-placeholder" and len(text) == len(expected)):
                text = "[Pasted text #1]"
            if state == "burst-border":
                top = rule[:-12] + " new mode ──"
            if state == "edited":
                text += " owner edit"
            if state == "leading-edit":
                text = " " + text
            if state == "unrecognized-after-enter" and extra_footer:
                frame([rule, mark + text, "composer bottom missing"])
            elif state == "manual-break":
                first, _, rest = text.partition(" ")
                composer([first, rest], extra_footer)
            else:
                composer(wrapped_rows(text), extra_footer)
            if state == "burst-copy-mode":
                subprocess.run(["tmux", "copy-mode", "-t", os.environ["TMUX_PANE"]], check=True)
