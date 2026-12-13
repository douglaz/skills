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
OPTIONAL_SEATS = ("grok", "neon", "fable")
FINDING = re.compile(r"^\[(P[0-3])\]\s*\S")
LIST_MARKER = re.compile(r"^(?:[-*+] |\d+\. )")
CANDIDATE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
SUCCESS = "success exited 0"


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


def git_commit(checkouts, candidate):
    if not isinstance(candidate, str) or not CANDIDATE.fullmatch(candidate):
        return None
    # Ignore user configuration and forbid fetching a missing object in a partial clone.
    env = {
        "PATH": os.pathsep.join(os.get_exec_path()),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_NO_LAZY_FETCH": "1",
    }
    for checkout in checkouts:
        found = subprocess.run(
            ["git", "--no-optional-locks", "--no-replace-objects", "-C", checkout,
             "show", "--no-notes", "--no-show-signature", "-s", "--format=%ct %T", f"{candidate}^{{commit}}", "--"],
            env=env, capture_output=True, text=True,
        )
        if found.returncode == 0:
            timestamp, tree = found.stdout.split()
            return utc(int(timestamp)), tree
    return None


def commit_checkouts(packet, repo, main):
    config = json.loads(read_text(packet / "config.json") or "{}")
    worktree = config.get("worktree")
    if worktree:
        checkout = packet / worktree
        if (checkout / ".git").exists():
            yield checkout

    if repo is not None:
        yield repo
    if isinstance(main, str) and main:
        yield packet / main


def successful_exit_time(directory):
    exit_file = directory / "exit"
    return mtime(exit_file) if read_text(exit_file).strip() == SUCCESS else None


def ready_times(packet, closeout, commit):
    gate = closeout.get("gate_dir")
    watch = closeout.get("watch_dir")
    watch_end = None
    if watch:
        directory = packet / watch
        verdicts = [line for line in read_text(directory / "out").splitlines()
                    if line.startswith("verdict: ")]
        if verdicts and verdicts[-1] == "verdict: NO_PENDING_EVIDENCE":
            watch_end = successful_exit_time(directory)
    return {
        "commit": commit[0] if commit else None,
        "gate": successful_exit_time(packet / gate) if gate else None,
        "watch": watch_end,
        "live": mtime(packet / "live/result.md"),
    }


def reject_json_constant(constant):
    raise ValueError(f"invalid JSON constant: {constant}")


def snapshot_commit(packet, last_launch):
    if last_launch is None:
        return None
    snapshot = json.loads((packet / last_launch["out"] / "snapshot.json").read_text(encoding="utf-8"))
    return snapshot.get("commit") if isinstance(snapshot, dict) else None


def candidate_reviewed(packet, last_launch, checkouts, candidate):
    if candidate is None:
        return False
    try:
        commit = snapshot_commit(packet, last_launch)
    except (OSError, ValueError, RecursionError):
        return False
    reviewed = git_commit(checkouts, commit)
    return reviewed is not None and candidate[1] == reviewed[1]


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
            or any(not isinstance(source, str) or not source.strip() for source in sources)):
        raise ValueError("pilot-ready needs a non-empty list of source names")
    ready_at = datetime.fromisoformat(timestamp)
    if ready_at.tzinfo is None:
        raise ValueError("pilot-ready timestamp needs a UTC offset")

    if last_launch is None:
        raise ValueError("pilot-ready needs a review snapshot")
    if candidate != snapshot_commit(packet, last_launch):
        raise ValueError("pilot-ready candidate does not match the last snapshot")
    return ready_at.astimezone(timezone.utc), sources


def normalize_answer_line(line):
    line = LIST_MARKER.sub("", line.strip(), count=1).strip()
    while True:
        for wrapper in ("**", "__", "*", "_", "`"):
            width = len(wrapper)
            if len(line) >= 2 * width and line.startswith(wrapper) and line.endswith(wrapper):
                line = line[width:-width].strip()
                break
        else:
            return line


def read_seat(packet, out, seat):
    directory = packet / out / seat
    exited_at = mtime(directory / "exit")
    if (seat in OPTIONAL_SEATS or exited_at is None) and not (directory / "unit").is_file():
        return None
    status = read_text(directory / "exit").strip()
    answer = read_text(directory / "answer.md").splitlines()
    findings = []
    no_findings = False
    for line in answer:
        normalized = normalize_answer_line(line)
        if normalized == "No findings.":
            no_findings = True
        match = FINDING.match(normalized)
        if match:
            finding_id = sha256("\0".join((out, seat, line)).encode("utf-8")).hexdigest()[:12]
            findings.append({"id": finding_id, "severity": match[1], "text": line})
    ended = exited_at if status == SUCCESS and (findings or no_findings) else None
    result = {"end": ended, "exit": status, "findings": findings}
    if exited_at is None:
        result["unfinished"] = True
    return result


def packet_timeline(packet, labels, repo=None):
    launch_groups = []
    last_digest = None
    for line in read_text(packet / "review-launches.jsonl").splitlines():
        launch = json.loads(line)
        seats = {seat: read_seat(packet, launch["out"], seat) for seat in launch["seats"]}
        digest = launch.get("sha256")
        if not digest or digest != last_digest:
            launch_groups.append([])
        launch_groups[-1].append({"utc": launch["utc"], "out": launch["out"], "seats": seats})
        last_digest = digest
    launches = [launch for group in launch_groups for launch in group]

    closeout = json.loads(read_text(packet / "closeout.json") or "{}")
    checkouts = tuple(commit_checkouts(packet, repo, closeout.get("main")))
    candidate = git_commit(checkouts, read_text(packet / "candidate").strip())
    times = ready_times(packet, closeout, candidate)
    computed_ready_at = max((time for time in times.values() if time is not None), default=None)
    ready_at = computed_ready_at
    comparison_missing = [name for name, time in times.items() if time is None]
    missing = []
    last_launch = launches[-1] if launches else None
    try:
        record = pilot_ready(packet, last_launch)
    except (OSError, ValueError, OverflowError, RecursionError):
        record = None
        missing.append("pilot-ready")
    else:
        if record is None and not candidate_reviewed(packet, last_launch, checkouts, candidate):
            missing.append("candidate")
    if record is not None:
        ready_at, sources = record
    else:
        missing = comparison_missing + missing

    incomplete = []
    seat_ends = {}
    for group in launch_groups:
        # A skipped optional seat does not replace its latest started attempt.
        latest_seats = {
            seat: result for launch in group for seat, result in launch["seats"].items()
            if result is not None or seat not in OPTIONAL_SEATS
        }
        seat_ends = {seat: result["end"] for seat, result in latest_seats.items()
                     if result is not None and result["end"] is not None}
        # Only a retry in the same group can resolve an exited attempt with no findings.
        incomplete.extend(seat for launch in group for seat, result in launch["seats"].items()
                          if result is not None and result["end"] is None
                          and (seat not in seat_ends or result.get("unfinished") or result["findings"]))
    # Pair timing uses the last group's required seats.
    missing_pair = [seat for seat in PAIR if seat not in seat_ends]
    missing.extend(dict.fromkeys(missing_pair + incomplete))
    pair_end = None if missing_pair else max(seat_ends[seat] for seat in PAIR)

    late = []
    if ready_at is not None:
        for launch in launches:
            for seat, result in launch["seats"].items():
                if result is None or result["end"] is None or result["end"] <= ready_at:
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
                        computed_ready_at=computed_ready_at, ready_times=times,
                        comparison_missing=comparison_missing)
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
