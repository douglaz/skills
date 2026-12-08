import json, os, sys, glob, re, time, datetime as dt
# usage: idle-questions.py PROJECTS_DIR [HOURS]
# For every interactive Claude Code session (entrypoint "cli") whose last assistant message is within HOURS
# (default 72), print its name, how long ago that message was, the transcript id (for last-message.py), and the
# lines of that final message that ask the owner something.
#
# Why this exists: a pane tail misses questions. On 2026-12-06 two sessions waited ~22 h because one question sat
# above a 15-row table and the other was a "❓ Q56" heading with no "?" at the line end, and Remote Control notices
# then pushed both out of the visible tail. The transcript's last message has the whole question.
#
# Reads only the final assistant text of each transcript; prints no tool output and no user prompts.
ASK = re.compile(r"(\?\**\s*$|❓|➡️|\bmay I\b|\bshall I\b|\bshould I\b|\byour (pick|call|decision|yes|go-ahead|answer)\b|"
                 r"\bwhile you decide\b|\bwaiting on you\b|\bsay the word\b|\bneeds your\b|\bfor the owner\b|\"yes\" means)", re.I)
NAME = [re.compile(r'"customTitle":"([^"]{1,60})"'),
        re.compile(r'/remote-control\s+(?!(?:is|to|and|or|on|for|the|as)\b)([A-Za-z0-9._-]{2,40})'),
        re.compile(r'Remote Control is on for this session as ([A-Za-z0-9._-]{2,40})')]
EMAIL = re.compile(r'[\w.%+-]+@[\w.-]+')
ROW_BREAK = r'(?:[ \t]*\n[ \t]*)?'
NOSTR_PAYLOAD = rf'(?:{ROW_BREAK}[023456789acdefghjklmnpqrstuvwxyz]){{58}}'
PUBLIC_PREFIX = ROW_BREAK.join('npub')
SECRET_PREFIX = ROW_BREAK.join('nsec')
NOSTR = re.compile(r'(?=((?:(?P<npub>npub)|nsec)1[0-9a-z]{20,}))', re.I | re.ASCII)
WRAPPED_NOSTR = re.compile(
    rf'(?=((?:(?P<npub>{PUBLIC_PREFIX})|{SECRET_PREFIX}){ROW_BREAK}1{NOSTR_PAYLOAD}))',
    re.I | re.ASCII,
)


def mask(text, preserve_rows=False):
    # Examine overlapping matches without inserting a delimiter into a real key.
    spans = sorted((match.start(1), match.end(1), '<npub>' if match['npub'] else '<nsec>')
                   for pattern in (NOSTR, WRAPPED_NOSTR) for match in pattern.finditer(text))
    chunks = []
    end = 0
    for start, stop, label in spans:
        if start >= end:
            chunks.extend((text[end:start], label + row_breaks(text[start:stop], preserve_rows)))
        else:
            if label == '<nsec>':
                chunks[-1] = label + row_breaks(chunks[-1], preserve_rows)
            chunks[-1] += row_breaks(text[end:stop], preserve_rows)
        end = max(end, stop)
    chunks.append(text[end:])
    return EMAIL.sub('<email>', ''.join(chunks))


def row_breaks(text, preserve):
    return '\n' * text.count('\n') if preserve else ''


def main():
    if sys.argv[1:] == ['--mask']:
        sys.stdout.write(mask(sys.stdin.read()))
        sys.exit(0)

    root = sys.argv[1]
    hours = float(sys.argv[2]) if len(sys.argv) > 2 else 72
    now = time.time()
    rows = []
    for f in glob.glob(os.path.join(root, "*", "*.jsonl")):
        try:
            if now - os.path.getmtime(f) > hours * 3600:
                continue
        except OSError:
            continue
        name, entry, last_ts, last_text, last_any = "", "", None, "", None
        for line in open(f, errors="replace"):
            for rx in NAME:
                m = rx.search(line)
                if m:
                    name = m.group(1)
            try:
                r = json.loads(line)
            except Exception:
                continue
            if r.get("type") != "assistant":
                continue
            entry = r.get("entrypoint") or entry
            last_any = r.get("timestamp") or last_any
            c = (r.get("message") or {}).get("content")
            if isinstance(c, list):
                t = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text").strip()
                if t:
                    last_ts, last_text = r.get("timestamp"), t
        if entry != "cli" or not last_ts:
            continue
        try:
            age = (now - dt.datetime.fromisoformat(last_ts.replace("Z", "+00:00")).timestamp()) / 3600
        except Exception:
            continue
        if age > hours:
            continue
        lines = [l.strip() for l in mask(last_text).splitlines() if l.strip()]
        asks = [line for line in lines if ASK.search(line)]
        # Quiet = since the last assistant record of any kind (text or tool call). File mtime is no good: Remote Control
        # and account-switch notices keep touching transcripts of sessions that have done nothing for a day.
        try:
            quiet = (now - dt.datetime.fromisoformat((last_any or last_ts).replace("Z", "+00:00")).timestamp()) / 3600
        except Exception:
            quiet = age
        rows.append((age, quiet, name or "(unnamed)", os.path.basename(f)[:8], asks, lines[-1] if lines else ""))
    # STOPPED: no question, and the transcript itself has not moved for an hour (no tool calls either), so the session
    # is not working. It still needs a bucket: waiting on a named job, the owner's own action, on hold, or nudge/ask.
    # On 2026-12-06 a session sat 3 h after its last packet because a plain "idle" row read as quiet.
    for age, quiet, name, sid, asks, tail in sorted(rows, key=lambda x: -x[1]):
        flag = "ASKS" if asks else ("STOPPED" if quiet >= 1 else "idle")
        print(f"  [{flag}] {mask(name):22s} last msg {age:5.1f} h ago, quiet {quiet:5.1f} h  ({sid})")
        for a in asks[-3:]:
            print(f"        > {a[:200]}")
        if flag == "STOPPED":
            print(f"        ends: {tail[:200]}")


if __name__ == "__main__":
    main()
