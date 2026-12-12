"""Read plan registry rows from stdin and report plan status for the machine."""

import argparse
import datetime as dt
import json
import os
import re
import stat
import sys
from collections import Counter
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from runpy import run_path


STATUSES = ("done", "in progress", "not started", "blocked")
HEADINGS = ("## About", "## Big goal", "## Current task", "## Next task")
HEADING = re.compile(r"^ {0,3}#{1,6}(?:\s|$)")
DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
OWNER_HOLD = re.compile(rf"Owner hold: ({DATE})")
UNSET = r"none(?: set(?: yet)?| yet)?|not (?:yet )?(?:set|decided)(?: yet)?|pending|to be decided|tbd"
PLACEHOLDER_END = r"(?=(?:\s*\([^()]*\))?(?:$|\s*[:;!?–—]|\s*(?:[.-]+|,)(?:\s|$)))"
MILESTONE_PLACEHOLDER = re.compile(rf"(?:{UNSET}){PLACEHOLDER_END}", re.IGNORECASE)
NEXT_PLACEHOLDER = re.compile(rf"(?:{UNSET}|(?:the )?owner (?:picks|decides|to decide)){PLACEHOLDER_END}", re.IGNORECASE)
TEMP = Path("/var/tmp")
DETAIL_WIDTH = 120


@dataclass
class Plan:
    updated: dt.date
    target: tuple[dt.date, str] | None
    current: str
    stages: dict[str, tuple[str, bool]]
    opening: tuple[list[str], ...]
    held_since: dt.date | None


def registry(lines):
    projects = set()
    for number, line in enumerate(lines, 1):
        line = line.removesuffix("\n").removesuffix("\r")
        if not line.strip() or line.startswith("#"):
            continue
        fields = line.split("\t")
        if (len(fields) != 4 or any(not field.strip() or not field.isprintable() for field in fields)
                or not Path(fields[2]).is_absolute() or fields[0] in projects):
            raise ValueError(f"invalid plan registry row {number}")
        projects.add(fields[0])
        yield fields


def rows(lines):
    for line in lines:
        if not line.startswith("|") or not line.endswith("|"):
            raise ValueError
        cells = [cell.strip() for cell in line[1:-1].split("|")]
        if len(cells) != 4 or any(cell and not cell.isprintable() for cell in cells):
            raise ValueError
        yield cells


def parse_table(lines):
    table = list(rows(lines))
    if (len(table) < 2 or [cell.lower() for cell in table[0]] != ["stage", "status", "blocked on", "needs owner"]
            or not all(re.fullmatch(r":?-{3,}:?", cell) for cell in table[1])):
        raise ValueError
    stages = {}
    for name, status, _, owner in table[2:]:
        if not name or name == "none" or name in stages or status not in STATUSES:
            raise ValueError
        stages[name] = (status, owner.lower() not in ("", "none", "-", "—"))
    return stages


def parse(text, today):
    # Only read the title, Updated and the four opening sections. The next heading ends Next task.
    sections = [[]]
    for raw in text.split("\n"):
        line = raw.strip()
        if HEADING.match(raw):
            if len(sections) == 1 and not sections[0] and line.startswith("# ") and line.isprintable():
                sections[0].append(line)
                continue
            if len(sections) > len(HEADINGS):
                break
            if line != HEADINGS[len(sections) - 1]:
                raise ValueError
            sections.append([])
        elif line and not line.isprintable():
            raise ValueError
        elif line or sections[-1]:
            sections[-1].append(raw)

    if len(sections) != 5 or not all(sections):
        raise ValueError
    header, about, goal, current, next_task = ([line.strip() for line in section] for section in sections)
    header = [line for line in header if line]
    if (len(header) != 2 or not header[0].startswith("# ")
            or not (updated_line := re.fullmatch(rf"Updated: ({DATE})", header[1]))):
        raise ValueError
    updated = dt.date.fromisoformat(updated_line[1])
    if updated > today:
        raise ValueError

    goal_text, target_line, table = split_field(goal, "Target:")
    if target_line == "Target: none":
        target = None
    elif match := re.fullmatch(rf"Target: ({DATE}) (target|commitment)", target_line):
        target = (dt.date.fromisoformat(match[1]), match[2])
    else:
        raise ValueError
    stages = parse_table(trim_blank_lines(table))

    current_text, stage_line, current_end = split_field(current, "Stage:")
    if not stage_line.startswith("Stage: "):
        raise ValueError
    stage = stage_line.removeprefix("Stage: ")
    current_text = trim_blank_lines(current_text + current_end)
    if not current_text or (stage != "none" and stage not in stages) or not any(goal_text):
        raise ValueError
    held_since = None
    if match := OWNER_HOLD.fullmatch(sections[3][0].rstrip()):
        with suppress(ValueError):
            date = dt.date.fromisoformat(match[1])
            if date <= today:
                held_since = date
    return Plan(updated, target, stage, stages, (about, goal_text, current_text, next_task), held_since)


def trim_blank_lines(lines):
    return "\n".join(lines).strip("\n").split("\n") if any(lines) else []


def split_field(lines, label):
    fields = [index for index, line in enumerate(lines) if line.startswith(label)]
    if len(fields) != 1:
        raise ValueError
    index = fields[0]
    return lines[:index], lines[index], lines[index + 1:]


def mark_temporary(path, flags):
    if "TMP" not in flags and path.is_relative_to(TEMP):
        flags.append("TMP")


def read_plan(path, today, flags):
    mark_temporary(path, flags)
    try:
        # A registry path that names a pipe or device must not stall the round.
        with open(path, encoding="utf-8", opener=nonblocking_open) as file:
            fd = file.fileno()
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError
            # Check the object we opened, even if a registry symlink moved in the meantime.
            mark_temporary(Path(os.readlink(f"/proc/self/fd/{fd}")), flags)
            return parse(file.read(), today)
    except OSError:
        with suppress(OSError, RuntimeError):
            mark_temporary(path.resolve(), flags)
        flags.append("MISSING")
    except ValueError:
        flags.append("UNREADABLE")
    return None


def nonblocking_open(path, flags):
    return os.open(path, flags | os.O_NONBLOCK)


def report(project, path, today, args, mask):
    flags = []
    plan = read_plan(path, today, flags)
    target, days_left, age, owner_items = "unknown", "-", "-", "-"
    counts = ["-"] * len(STATUSES)
    if plan is not None:
        target = "none"
        age_days = (today - plan.updated).days
        age = f"{age_days}d"
        _, goal, _, next_task = plan.opening
        if plan.held_since is not None:
            flags.append(f"HELD={(today - plan.held_since).days}d")
        elif age_days > args.stale_days:
            flags.append("STALE")
        status_counts = Counter(status for status, _ in plan.stages.values())
        counts = [status_counts[status] for status in STATUSES]
        owner_items = sum(owner for _, owner in plan.stages.values())
        if plan.target:
            date, kind = plan.target
            target = f"{date} {kind}"
            days_left = (date - today).days
            if days_left <= args.date_days and len(plan.stages) > status_counts["done"]:
                flags.append("DATE")
        goal_opening = goal[:2]
        prefixes = ("Vision: ", "Next milestone: ")
        valid_opening = len(goal_opening) == len(prefixes) and all(
            line.startswith(prefix) and len(prefix) < len(line) <= DETAIL_WIDTH
            for line, prefix in zip(goal_opening, prefixes)
        )
        if not valid_opening or MILESTONE_PLACEHOLDER.match(goal_opening[1].removeprefix(prefixes[1]).lstrip()):
            flags.append("NOMILESTONE")
        if NEXT_PLACEHOLDER.match(next_task[0]):
            flags.append("NONEXT")
    name = json.dumps(mask(project), ensure_ascii=False)
    stages = " ".join(f"{status.replace(' ', '_')}={count}" for status, count in zip(STATUSES, counts))
    print(f"  {name} target={target} days_left={days_left} updated_age={age} "
          f"{stages} owner_items={owner_items} {' '.join(flags) or 'OK'}")
    if args.overview and plan is not None:
        overview(plan, mask)


def overview(plan, mask):
    for label, opening in zip(("About", "Big goal", "Current", "Next"), plan.opening):
        # Mask before clipping, including keys wrapped across the last displayed line.
        lines = mask("\n".join(opening), preserve_rows=True).split("\n")[:2]
        text = " / ".join(line[:DETAIL_WIDTH] for line in lines if line)
        stage = f" (stage: {mask(plan.current)[:DETAIL_WIDTH]})" if label == "Current" else ""
        print(f"    {label}: {text}{stage}")
    for name, (status, _) in plan.stages.items():
        print(f"      {mask(name)[:DETAIL_WIDTH]}: {status}")


def nonnegative_days(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("expected a non-negative number of days")
    return number


def main(mask, as_of=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--select", metavar="MACHINE", help="validate the registry and emit only this machine's rows")
    parser.add_argument("--check-fleet", action="store_true", help="emit a registry snapshot and report unknown machines")
    parser.add_argument("--overview", action="store_true", help="include short masked section text and stage names")
    parser.add_argument("--stale-days", type=nonnegative_days, default=3)
    parser.add_argument("--date-days", type=nonnegative_days, default=7)
    parser.add_argument("machines", nargs="*", help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        projects = list(registry(sys.stdin))
    except UnicodeError:
        parser.exit(2, "invalid plan registry encoding\n")
    except ValueError as error:
        parser.exit(2, f"{error}\n")
    unknown = []
    if args.check_fleet:
        if not projects:
            parser.exit(2, "plan registry is empty; remove it when no projects are registered\n")
        machines = set(args.machines)
        unknown = [project for project, machine, _, _ in projects if machine not in machines]
        for project in unknown:
            print(f"plan registry project {json.dumps(mask(project), ensure_ascii=False)} has no fleet machine",
                  file=sys.stderr)
    if args.check_fleet or args.select is not None:
        for fields in projects:
            if args.check_fleet or fields[1] == args.select:
                print("\t".join(fields))
        if unknown:
            parser.exit(2)
        return

    today = dt.date.fromisoformat(as_of) if as_of is not None else dt.datetime.now(dt.timezone.utc).date()
    for project, _, path, _ in projects:
        report(project, Path(path), today, args, mask)


if __name__ == "__main__":
    main(run_path(str(Path(__file__).with_name("idle-questions.py")))["mask"])
