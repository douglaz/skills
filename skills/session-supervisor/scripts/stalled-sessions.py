"""Report routing metadata for stalled headless sessions and subagents."""

import argparse
import datetime as dt
import json
import math
import os
import re
import stat
import time
from contextlib import contextmanager, suppress


# Match the fleet's key shapes. In routing metadata a split key can have any
# nonalphanumeric separator between its ASCII letters and digits.
EMAIL = re.compile(r"[\w.%+-]+@[\w.-]+")
KEY_SEPARATOR = r"[^0-9a-z]*"
NOSTR_PAYLOAD = rf"(?:{KEY_SEPARATOR}[023456789acdefghjklmnpqrstuvwxyz]){{58}}"
PUBLIC_PREFIX = KEY_SEPARATOR.join("npub")
SECRET_PREFIX = KEY_SEPARATOR.join("nsec")
NOSTR = re.compile(r"(?=((?:(?P<npub>npub)|nsec)1[0-9a-z]{20,}))", re.I | re.ASCII)
WRAPPED_NOSTR = re.compile(
    rf"(?=((?:(?P<npub>{PUBLIC_PREFIX})|{SECRET_PREFIX}){KEY_SEPARATOR}1{NOSTR_PAYLOAD}))",
    re.I | re.ASCII,
)


def nonnegative_number(value):
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise argparse.ArgumentTypeError("expected a non-negative number")
    return number


@contextmanager
def directory(name, parent=None):
    flags = os.O_RDONLY | os.O_DIRECTORY
    if parent is not None:
        flags |= os.O_NOFOLLOW
    fd = os.open(name, flags, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def timestamp(record, fallback):
    value = record.get("timestamp")
    if isinstance(value, str):
        with suppress(ValueError, OverflowError, OSError):
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            return (parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)).timestamp()
    return fallback


def age(now, since):
    return f"{max(0, (now - since) / 60):.1f}m"


def quoted(value):
    # Mask standalone routing fields before quoting them as one output line.
    spans = sorted((match.start(1), match.end(1), "<npub>" if match["npub"] else "<nsec>")
                   for pattern in (NOSTR, WRAPPED_NOSTR) for match in pattern.finditer(value))
    chunks = []
    end = 0
    for start, stop, label in spans:
        if start >= end:
            chunks.extend((value[end:start], label))
        elif label == "<nsec>":
            chunks[-1] = label
        end = max(end, stop)
    chunks.append(value[end:])
    masked = EMAIL.sub("<email>", "".join(chunks))
    return json.dumps(masked, ensure_ascii=False).encode("utf-8", "backslashreplace").decode()


def tool_blocks(message, kind):
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get("type") == kind]


def report(folder, name, project, now, minutes, hours, parent=None):
    # Open relative to the directory descriptors so symlinks cannot escape the projects tree.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    with os.fdopen(fd, encoding="utf-8", errors="replace") as transcript:
        info = os.fstat(fd)
        quiet = now - info.st_mtime
        if not stat.S_ISREG(info.st_mode) or quiet > hours * 3600:
            return

        entrypoint, cwd, last = "", project, ""
        retry_since, retry_wait = None, None
        assistant_id = None
        calls, results = set(), set()
        user_pending = False
        for line in transcript:
            try:
                record = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(record, dict):
                continue

            entry = record.get("entrypoint")
            if isinstance(entry, str) and entry:
                entrypoint = entry
            location = record.get("cwd")
            if isinstance(location, str) and location:
                cwd = location

            kind = record.get("type")
            if kind == "system" and record.get("subtype") == "api_error":
                kind = "system/api_error"
                is_retry = True
            elif kind == "assistant":
                is_retry = record.get("isApiErrorMessage") is True
                message = record.get("message")
                message_id = message.get("id") if isinstance(message, dict) else None
                # Separate records for one assistant message share its tool calls.
                if not isinstance(message_id, str) or not message_id or message_id != assistant_id:
                    calls.clear()
                    results.clear()
                assistant_id = message_id
                for block in tool_blocks(message, "tool_use"):
                    if isinstance(tool_id := block.get("id"), str) and tool_id:
                        calls.add(tool_id)
            elif kind == "user":
                is_retry = False
                blocks = tool_blocks(record.get("message"), "tool_result")
                for block in blocks:
                    if isinstance(tool_id := block.get("tool_use_id"), str) and tool_id:
                        results.add(tool_id)
                user_pending = not blocks or calls <= results
            elif kind == "cost-state":
                is_retry = False
                assistant_id = None
                calls.clear()
                results.clear()
            else:
                continue
            last = kind
            if is_retry:
                if retry_since is None:
                    retry_since = timestamp(record, info.st_mtime)
                retry_wait = record.get("retryInMs")
            else:
                retry_since = None

    if parent is None and entrypoint != "sdk-cli":
        return
    if retry_since is not None:
        status = f"[limit retry] age={age(now, retry_since)}"
        if type(retry_wait) in (int, float):
            with suppress(OverflowError):
                if math.isfinite(retry_wait) and retry_wait >= 0:
                    status += f" retry_in={retry_wait / 60000:.1f}m"
    elif last == "user" and user_pending and quiet >= minutes * 60:
        status = f"[request pending] age={age(now, info.st_mtime)}"
    else:
        return

    session = name.removesuffix(".jsonl")
    route = f"session={quoted(session)}"
    if parent is not None:
        parent_id, parent_age = parent
        route = f"agent={quoted(session.removeprefix('agent-'))} parent={quoted(parent_id)} parent_age={parent_age}"
    print(f"  {status} cwd={quoted(cwd)} {route} last={last}")


def scan_agents(project_fd, session_id, project, now, minutes, hours):
    with directory(session_id, project_fd) as session_fd, directory("subagents", session_fd) as agents_fd:
        parent_age = "unknown"
        with suppress(OSError):
            info = os.stat(session_id + ".jsonl", dir_fd=project_fd, follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                parent_age = age(now, info.st_mtime)
        with os.scandir(agents_fd) as agents:
            for agent in agents:
                with suppress(OSError):
                    if (agent.name.startswith("agent-") and agent.name.endswith(".jsonl")
                            and agent.is_file(follow_symlinks=False)):
                        report(agents_fd, agent.name, project, now, minutes, hours, (session_id, parent_age))


def scan_project(root_fd, name, now, minutes, hours):
    with directory(name, root_fd) as project_fd, os.scandir(project_fd) as entries:
        for entry in entries:
            with suppress(OSError):
                if entry.name.endswith(".jsonl") and entry.is_file(follow_symlinks=False):
                    report(project_fd, entry.name, name, now, minutes, hours)
                elif entry.is_dir(follow_symlinks=False):
                    scan_agents(project_fd, entry.name, name, now, minutes, hours)


def main():
    parser = argparse.ArgumentParser(usage="%(prog)s PROJECTS_DIR [MINUTES] [HOURS]")
    parser.add_argument("projects")
    parser.add_argument("minutes", nargs="?", type=nonnegative_number, default=20)
    parser.add_argument("hours", nargs="?", type=nonnegative_number, default=12)
    args = parser.parse_args()
    now = time.time()
    try:
        with directory(args.projects) as root_fd, os.scandir(root_fd) as projects:
            for project in projects:
                with suppress(OSError):
                    if project.is_dir(follow_symlinks=False):
                        scan_project(root_fd, project.name, now, args.minutes, args.hours)
    except (OSError, ValueError):
        parser.exit(2, "cannot read PROJECTS_DIR\n")


if __name__ == "__main__":
    main()
