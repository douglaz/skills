#!/usr/bin/env python3
"""Track detached fastlane units and GitHub Actions runs across restarts."""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from uuid import uuid4


REGISTER = "register.jsonl"
CI_RUN_ID = re.compile(r"[1-9][0-9]*")
HOLD_OUTCOMES = ("failed", "unknown")
UNIT_RUNNING = {"active", "activating", "deactivating", "reloading", "refreshing"}
CI_RUNNING = {"in_progress", "pending", "queued", "requested", "waiting"}
CI_FAILURES = {"action_required", "cancelled", "failure", "neutral", "skipped",
               "stale", "startup_failure", "timed_out"}
PROBE_ERRORS = (OSError, ValueError, subprocess.TimeoutExpired)


def single_line(value):
    return isinstance(value, str) and value.strip() and value.isprintable()


def valid_repo(value):
    return single_line(value) and value == value.strip()


@dataclass
class Record:
    id: str
    kind: str
    run: str
    attempt: int | None
    repo: str
    head: str
    pr: str | None
    merge: str | None
    job: str | None
    run_link: str | None
    outcome: str | None
    detail: str | None
    released_at: str | None
    release_reason: str | None

    def __post_init__(self):
        if not re.fullmatch(r"[0-9a-f]{32}", self.id):
            raise ValueError("invalid record ID")
        if self.kind == "unit":
            valid_run = (isinstance(self.run, str) and Path(self.run).is_absolute()
                         and self.attempt is None)
        elif self.kind == "ci":
            valid_run = (isinstance(self.run, str) and CI_RUN_ID.fullmatch(self.run)
                         and (valid_attempt(self.attempt) or
                              (self.attempt is None and self.outcome == "unknown")))
        else:
            valid_run = False
        if not (valid_run and single_line(self.run) and valid_repo(self.repo) and single_line(self.head)):
            raise ValueError(f"invalid run, repository or head for {self.id}")
        for value in (self.pr, self.merge, self.job, self.run_link, self.detail,
                      self.released_at, self.release_reason):
            if value is not None and not single_line(value):
                raise ValueError(f"invalid metadata for {self.id}")
        if (self.outcome not in (None, "success", *HOLD_OUTCOMES)
                or (self.outcome is None) != (self.detail is None)):
            raise ValueError(f"invalid outcome for {self.id}")
        if ((self.released_at is None) != (self.release_reason is None)
                or (self.released_at is not None and self.outcome not in HOLD_OUTCOMES)):
            raise ValueError(f"invalid release for {self.id}")

    @property
    def held(self):
        return self.outcome in HOLD_OUTCOMES and self.released_at is None

    @property
    def identity(self):
        return self.repo.casefold(), self.kind, self.run, self.attempt


def load(state, *, first_registration=False):
    path = state / REGISTER
    try:
        with path.open(encoding="utf-8") as stream:
            records = [Record(**json.loads(line)) for line in stream]
    except FileNotFoundError:
        if first_registration and not ((state / "holds").exists() or path.is_symlink()):
            return []
        raise
    if len({record.id for record in records}) != len(records):
        raise ValueError(f"duplicate record ID in {path}")
    return records


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            temp.replace(path)
            sync_directory(path.parent)
        finally:
            temp.unlink(missing_ok=True)


def save(state, records):
    atomic_write(state / REGISTER, "".join(json.dumps(asdict(record)) + "\n" for record in records))


def unit_name(directory):
    try:
        name = (directory / "unit").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    if not re.fullmatch(r"[A-Za-z0-9_.@:\\-]+", name):
        raise ValueError(f"invalid unit name in {directory / 'unit'}")
    return name


def register(args):
    run = args.run
    attempt = args.attempt
    job = args.job
    link = args.run_link
    if args.kind == "unit":
        directory = Path(run).resolve()
        run = str(directory)
        job = job or unit_name(directory) or directory.name
        link = link or directory.as_uri()
    elif not CI_RUN_ID.fullmatch(run):
        raise ValueError("expected a positive CI run ID")
    state = args.state
    state.mkdir(parents=True, exist_ok=True)
    records = load(state, first_registration=True)
    outcome = detail = None
    if args.kind == "ci" and attempt is None:
        try:
            attempt = current_attempt(args.gh, run, args.repo)
        except PROBE_ERRORS as error:
            outcome, detail = "unknown", f"could not identify current CI attempt: {explain(error)}"
    record = Record(uuid4().hex, args.kind, run, attempt, args.repo, args.head, args.pr,
                    args.merge, job, link, outcome, detail, None, None)
    for prior in records:
        if prior.identity != record.identity:
            continue
        # A released hold with no attempt number cannot identify a later rerun.
        if outcome == "unknown" and prior.released_at is not None:
            continue
        if prior.head != record.head:
            raise ValueError(f"run already registered as {prior.id} for head {prior.head}")
        print(prior.id)
        return
    save(state, [*records, record])
    if path := ensure_hold(state, record, len(records) + 1):
        print(f"{record.repo} {record.id}: {record.outcome}: {record.detail}; hold {path}", file=sys.stderr)
    print(record.id)


def command_output(*command):
    result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, timeout=15)
    if result.returncode:
        raise ValueError(f"{Path(command[0]).name} exited {result.returncode}")
    return result.stdout


def explain(error):
    return " ".join(str(error).split()) or type(error).__name__


def valid_attempt(value):
    return type(value) is int and value > 0


def current_attempt(gh, run, repo):
    data = json.loads(command_output(gh, "run", "view", run, "--json", "attempt", "--repo", repo))
    attempt = data.get("attempt") if isinstance(data, dict) else None
    if not valid_attempt(attempt):
        raise ValueError("invalid CI attempt number")
    return attempt


def exit_outcome(path):
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    if not text:
        return None
    fields = text.split()
    if fields == ["success", "exited", "0"]:
        return "success", "success exited 0"
    if fields[0] != "success" and len(fields) in (1, 3) and all(x.isprintable() for x in fields):
        return "failed", " ".join(fields)
    return "unknown", "invalid unit exit status"


def unit_outcome(record):
    directory = Path(record.run)
    path = directory / "exit"
    if result := exit_outcome(path):
        return result
    name = unit_name(directory)
    if not name:
        return "unknown", "no exit file or recorded unit name"
    try:
        active = command_output("systemctl", "--user", "show", "--property=ActiveState",
                                "--value", "--", name).strip()
    except PROBE_ERRORS:
        # ExecStopPost can write the outcome just before systemd collects the unit.
        if result := exit_outcome(path):
            return result
        raise
    if result := exit_outcome(path):
        return result
    if active in UNIT_RUNNING:
        return None, None
    state = active if re.fullmatch(r"[a-z-]+", active) else "unavailable"
    return "unknown", f"no exit status and unit state is {state}"


def ci_outcome(record, gh):
    data = json.loads(command_output(gh, "run", "view", record.run,
                                     "--json", "status,conclusion,attempt", "--repo", record.repo))
    if isinstance(data, dict) and {"status", "conclusion"} <= data.keys():
        attempt = data.get("attempt")
        if not valid_attempt(attempt):
            return "unknown", "CI response lacks a valid attempt number"
        if attempt != record.attempt:
            return "unknown", f"CI attempt changed from {record.attempt} to {attempt}"
        status, conclusion = data["status"], data["conclusion"]
        if status == "completed":
            if conclusion == "success":
                return "success", conclusion
            if isinstance(conclusion, str) and conclusion in CI_FAILURES:
                return "failed", conclusion
        elif isinstance(status, str) and status in CI_RUNNING and conclusion in ("", None):
            return None, None
    return "unknown", "unrecognized CI status or conclusion"


def hold_path(state, record):
    return state / "holds" / f"{record.id}.md"


def write_hold(path, record, line):
    path.parent.mkdir(exist_ok=True)
    attempt = f"Attempt: {record.attempt or 'unknown'}\n" if record.kind == "ci" else ""
    atomic_write(path, (
        f"## P1 [late-blocking-failure] Repair detached run {record.id}\n"
        f"Location: {REGISTER}:{line}\n\n"
        f"Repository: {record.repo}\n"
        f"Run: {record.kind} {record.run}\n"
        f"{attempt}"
        f"Job: {record.job or 'unknown'}\n"
        f"Run link: {record.run_link or 'unknown'}\n"
        f"PR: {record.pr or 'unknown'}\n"
        f"Head: {record.head}\n"
        f"Merge commit: {record.merge or 'unknown'}\n"
        f"Outcome: {record.outcome} ({record.detail})\n\n"
        "Reopen the affected work and repair the blocking failure. "
        f"Pass `--repairs {record.id}` to `closeout.py land` for the repair PR.\n"
    ))


def ensure_hold(state, record, line):
    # Restore an entry even if publication stopped just after saving the hold.
    if record.held and not (path := hold_path(state, record)).is_file():
        write_hold(path, record, line)
        return path
    return None


def reconcile(state, gh, interval):
    while True:
        records = load(state)
        for line, record in enumerate(records, 1):
            if record.outcome is None:
                try:
                    result = unit_outcome(record) if record.kind == "unit" else ci_outcome(record, gh)
                except PROBE_ERRORS as error:
                    result = "unknown", explain(error)
                record.outcome, record.detail = result
                if record.outcome is not None:
                    save(state, records)
            if path := ensure_hold(state, record, line):
                print(f"{record.repo} {record.id}: {record.outcome}: {record.detail}; hold {path}",
                      flush=True)
        if not interval or all(record.outcome is not None for record in records):
            return 0
        time.sleep(interval)


def holds(state, repo, *, ids_only=False):
    if not valid_repo(repo):
        raise ValueError("invalid repository")
    records = load(state)
    held = {record.id for record in records if record.held}
    for path in (state / "holds").glob("*.md"):
        if path.stem not in held:
            raise ValueError(f"hold file {path} has no matching open register entry")
    blocked = False
    for record in records:
        if record.held and record.repo.casefold() == repo.casefold():
            blocked = True
            if ids_only:
                print(record.id)
                continue
            path = hold_path(state, record)
            print(f"{record.id}: {record.kind} {record.run} ({record.outcome}: {record.detail})")
            if path.is_file():
                print(f"  {path}")
            else:
                print(f"  Missing {path}; run reconcile to restore the entry")
    return 3 if blocked else 0


def release(state, record_id, reason):
    if not single_line(reason):
        raise ValueError("release reason must be a nonempty line of text")
    records = load(state)
    for record in records:
        if record.id == record_id and record.held:
            path = hold_path(state, record)
            if path.exists():
                path.unlink()
                sync_directory(path.parent)
            record.release_reason = reason
            record.released_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            save(state, records)
            print(f"Released {record_id}")
            return 0
    raise ValueError(f"no open hold for {record_id}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", required=True, type=Path, help="project's lasting state directory")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("register", help="record a detached run")
    add.add_argument("kind", choices=("unit", "ci"))
    add.add_argument("run", help="unit output directory or GitHub Actions run ID")
    add.add_argument("--repo", required=True)
    add.add_argument("--head", required=True)
    add.add_argument("--pr")
    add.add_argument("--merge")
    add.add_argument("--attempt", type=int, help="CI run attempt to track (defaults to the current attempt)")
    add.add_argument("--gh", default="gh", help="path to the GitHub CLI executable")
    add.add_argument("--job")
    add.add_argument("--run-link")
    read = commands.add_parser("reconcile", help="check open runs and write holds")
    read.add_argument("--gh", default="gh", help="path to the GitHub CLI executable")
    read.add_argument("--interval", type=int, help="seconds between checks until all runs finish")
    held = commands.add_parser("holds", help="list open holds for a repository")
    held.add_argument("--repo", required=True)
    held.add_argument("--ids", action="store_true", help="print only the hold IDs")
    clear = commands.add_parser("release", help="close a hold after repair")
    clear.add_argument("id")
    clear.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        if args.command == "register":
            register(args)
            return 0
        if args.command == "reconcile":
            if args.interval is not None and args.interval < 1:
                parser.error("--interval must be positive")
            return reconcile(args.state, args.gh, args.interval)
        if args.command == "holds":
            return holds(args.state, args.repo, ids_only=args.ids)
        return release(args.state, args.id, args.reason)
    except (OSError, TypeError, ValueError) as error:
        print(f"detached {args.command}: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
