import json, os, sys, glob
# usage: last-message.py PROJECTS_DIR TRANSCRIPT_ID_PREFIX
# Prints the timestamp and full text of the session's last assistant message: the whole question or report, when
# idle-questions.py shows only a line of it. The id prefix is the one idle-questions.py prints in parentheses.
# Prints no tool output and no user prompts.
root, sid = sys.argv[1], sys.argv[2]
files = sorted(glob.glob(os.path.join(root, "*", sid + "*.jsonl")), key=os.path.getmtime)
if not files:
    sys.exit(f"no transcript matching {sid} under {root}")
last = None
for line in open(files[-1], errors="replace"):
    try:
        r = json.loads(line)
    except Exception:
        continue
    c = (r.get("message") or {}).get("content")
    if r.get("type") == "assistant" and isinstance(c, list):
        t = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text").strip()
        if t:
            last = (r.get("timestamp", ""), t)
if last:
    print(last[0])
    print(last[1])
