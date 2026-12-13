#!/usr/bin/env python3
"""Measure review-alongside timing from saved packet records and local Git."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys


PAIR = ("opus", "sol")
FINDING = re.compile(r"^\[(P[0-3])\]")
CANDIDATE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, tz=timezone.utc)


def mtime(path):
    try:
        return utc(path.stat().st_mtime)
    except FileNotFoundError:
        return None


def git_commit_time(checkout, candidate):
    # Ignore user configuration and forbid fetching a missing object in a partial clone.
    env = {
        "PATH": os.pathsep.join(os.get_exec_path()),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_NO_LAZY_FETCH": "1",
    }
    found = subprocess.run(
        ["git", "--no-optional-locks", "--no-replace-objects", "-C", checkout,
         "show", "--no-notes", "--no-show-signature", "-s", "--format=%ct", f"{candidate}^{{commit}}", "--"],
        env=env, capture_output=True, text=True,
    )
    return utc(int(found.stdout.strip())) if found.returncode == 0 else None


def commit_time(packet, repo, main):
    candidate = read_text(packet / "candidate").strip()
    config = json.loads(read_text(packet / "config.json") or "{}")
    if not CANDIDATE.fullmatch(candidate):
        return None

    worktree = config.get("worktree")
    if worktree:
        checkout = packet / worktree
        if (checkout / ".git").exists():
            return git_commit_time(checkout, candidate)

    closeout_repo = packet / main if isinstance(main, str) and main else None
    for fallback in (repo, closeout_repo):
        if fallback is not None:
            timestamp = git_commit_time(fallback, candidate)
            if timestamp is not None:
                return timestamp
    return None


def ready_times(packet, repo):
    closeout = json.loads(read_text(packet / "closeout.json") or "{}")
    gate = closeout.get("gate_dir")
    watch = closeout.get("watch_dir")
    watch_end = None
    if watch:
        directory = packet / watch
        verdicts = [line for line in read_text(directory / "out").splitlines()
                    if line.startswith("verdict: ")]
        if verdicts and verdicts[-1] == "verdict: NO_PENDING_EVIDENCE":
            watch_end = mtime(directory / "exit")
    return {
        "commit": commit_time(packet, repo, closeout.get("main")),
        "gate": mtime(packet / gate / "exit") if gate else None,
        "watch": watch_end,
        "live": mtime(packet / "live/result.md"),
    }


def reject_json_constant(constant):
    raise ValueError(f"invalid JSON constant: {constant}")


def pilot_ready(packet, last_launch):
    try:
        record = json.loads((packet / "pilot-ready.json").read_text(encoding="utf-8"),
                            parse_constant=reject_json_constant)
    except FileNotFoundError:
        return None
    if not isinstance(record, dict):
        raise ValueError("pilot-ready must be a JSON object")

    candidate = record.get("candidate")
    timestamp = record.get("ready_at")
    sources = record.get("sources")
    if not isinstance(candidate, str) or not CANDIDATE.fullmatch(candidate) or not isinstance(timestamp, str):
        raise ValueError("pilot-ready needs a candidate and ready timestamp")
    if (not isinstance(sources, list) or not sources
            or any(not isinstance(source, str) or not source for source in sources)):
        raise ValueError("pilot-ready needs a non-empty list of source names")
    ready_at = datetime.fromisoformat(timestamp)
    if ready_at.tzinfo is None:
        raise ValueError("pilot-ready timestamp needs a UTC offset")

    if last_launch is None:
        raise ValueError("pilot-ready needs a review snapshot")
    snapshot = json.loads((packet / last_launch["out"] / "snapshot.json").read_text(encoding="utf-8"))
    if not isinstance(snapshot, dict) or candidate != snapshot.get("commit"):
        raise ValueError("pilot-ready candidate does not match the last snapshot")
    return ready_at.astimezone(timezone.utc), sources


def read_seat(packet, out, seat):
    directory = packet / out / seat
    ended = mtime(directory / "exit")
    if ended is None:
        return None
    findings = []
    for line in read_text(directory / "answer.md").splitlines():
        match = FINDING.match(line)
        if match:
            finding_id = sha256("\0".join((out, seat, line)).encode("utf-8")).hexdigest()[:12]
            findings.append({"id": finding_id, "severity": match[1], "text": line})
    return {"end": ended, "exit": read_text(directory / "exit").strip(), "findings": findings}


def packet_timeline(packet, labels, repo=None):
    launches = []
    for line in read_text(packet / "review-launches.jsonl").splitlines():
        launch = json.loads(line)
        seats = {seat: read_seat(packet, launch["out"], seat) for seat in launch["seats"]}
        launches.append({"utc": launch["utc"], "out": launch["out"], "seats": seats})

    times = ready_times(packet, repo)
    computed_ready_at = max((time for time in times.values() if time is not None), default=None)
    ready_at = computed_ready_at
    missing = [name for name, time in times.items() if time is None]
    last_launch = launches[-1] if launches else None
    try:
        record = pilot_ready(packet, last_launch)
    except (OSError, ValueError, OverflowError, RecursionError):
        record = None
        missing.append("pilot-ready")
    if record is not None:
        ready_at, sources = record

    last_seats = last_launch["seats"] if last_launch else {}
    missing_pair = [seat for seat in PAIR if last_seats.get(seat) is None]
    missing.extend(missing_pair)
    pair_end = None if missing_pair else max(last_seats[seat]["end"] for seat in PAIR)

    late = []
    if ready_at is not None:
        for launch in launches:
            for seat, result in launch["seats"].items():
                if result is None or result["end"] <= ready_at:
                    continue
                for finding in result["findings"]:
                    if finding["severity"] in ("P0", "P1"):
                        late.append(dict(finding, seat=seat, kept=labels.get(finding["id"], "unknown")))

    exposure = ready_at is not None and pair_end is not None and pair_end > ready_at
    timeline = {
        "launches": launches, "ready_at": ready_at, "missing": missing,
        "pair_end": pair_end, "exposure": exposure,
        "gain_s": min(300, (pair_end - ready_at).total_seconds()) if exposure else 0,
        "late": late,
    }
    if record is not None:
        timeline.update(ready_source="pilot-ready", ready_sources=sources,
                        computed_ready_at=computed_ready_at, ready_times=times)
    return timeline


def summarize(packets, labels, repo=None):
    gains = []
    late_kept = unknowns = 0
    for packet in packets:
        timeline = packet_timeline(packet, labels, repo)
        if timeline["exposure"]:
            gains.append(timeline["gain_s"])
        late_kept += any(finding["kept"] == "kept" for finding in timeline["late"])
        unknowns += bool(timeline["missing"]) or any(
            finding["kept"] == "unknown" for finding in timeline["late"]
        )
    mean = sum(gains) / len(gains) if gains else 0
    counts = {
        "packets": len(packets), "exposures": len(gains), "late_kept": late_kept,
        "unknowns": unknowns, "mean_gain_s": mean,
    }
    if late_kept:
        verdict = "STOP"
    elif len(gains) >= 30 and unknowns == 0 and mean >= 90:
        verdict = "PASS"
    else:
        verdict = "INSUFFICIENT"
    return counts, verdict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    packet = subparsers.add_parser("packet", help="print one packet timeline")
    packet.add_argument("packet", type=Path)
    summary = subparsers.add_parser("summary", help="print counts and the board verdict")
    summary.add_argument("packets", nargs="+", type=Path)
    for subparser in (packet, summary):
        subparser.add_argument("--labels", type=Path, metavar="FILE", help="JSON finding dispositions")
        subparser.add_argument("--repo", type=Path, metavar="PATH", help="repository to use after worktree removal")

    args = parser.parse_args()
    try:
        labels = json.loads(args.labels.read_text(encoding="utf-8")) if args.labels else {}
        if not isinstance(labels, dict) or any(value not in ("kept", "rejected") for value in labels.values()):
            raise ValueError("labels must be a JSON object mapping finding IDs to kept or rejected")
        if args.command == "packet":
            print(json.dumps(packet_timeline(args.packet, labels, args.repo), default=datetime.isoformat))
        else:
            packets = list(dict.fromkeys(path.resolve() for path in args.packets))
            counts, verdict = summarize(packets, labels, args.repo)
            print(json.dumps(counts))
            print(verdict)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    sys.exit(main())
