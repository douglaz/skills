#!/usr/bin/env python3
"""Launch the shared reader seats on an owner question and tally their ballots."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


SCRIPTS = Path(__file__).resolve().parent
# The panel's core seats. astra joins only when FASTLANE_SEATS names it; the tally names any core seat
# a launch left out, and without astra the vote rule needs opus in a unanimous vote.
CORE = ("opus", "astra", "sol", "grok")
SEATS = (*CORE, "fable")  # what a launch seated before the seats file listed its seats
WAITED = (*CORE, "neon")  # neon, once seated, is waited on like grok
FIELDS = ("PICK", "RANKING", "CAN LIVE WITH", "ARGUMENT")
BALLOT_WINDOW = 10  # non-empty lines counted from the start of the answer
NOTICE_MAX_LINES = 3
NOTICE_MAX_CHARS = 400
FIRST_ROUND = "first round"
EVIDENCE_ROUND = "evidence round"
EVIDENCE_LAUNCHED = "evidence-launched\n"
EVIDENCE_SECTION = "\n\n## Evidence\n\n"
TALLY_SECTION = "\n\n## Tally\n\n"
BALLOT_SECTION = "\n\n## Ballot\n\n"


def option_ids(path):
    options = path.read_text().split()
    if (len(options) < 2 or len(set(options)) != len(options)
            or any(not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", option) for option in options)):
        raise ValueError(f"{path}: expected at least two distinct option IDs (letters, digits, _ or -)")
    return options


def panel_seats(fable, neon=False):
    """The seats to launch: review.sh's default seats (opus sol grok neon), or the FASTLANE_SEATS
    list, which must hold opus, sol and grok and may add astra; --neon and --fable add those seats."""
    # review.sh owns the default and the switch's checks, and prints the accepted list.
    listed = subprocess.run(
        [SCRIPTS / "review.sh", "--seats"], stdout=subprocess.PIPE, text=True,
    )
    if listed.returncode:
        raise ValueError("FASTLANE_SEATS refused; see the message above")
    names = listed.stdout.split()
    core = tuple(seat for seat in CORE if seat in names)
    if core not in (CORE, ("opus", "sol", "grok")):
        raise ValueError("FASTLANE_SEATS: a decision panel seats opus, sol and grok,"
                         f" with astra optional, plus optional neon and fable: {' '.join(names)}")
    optional = (("neon",) if neon or "neon" in names else ()) + (("fable",) if fable or "fable" in names else ())
    return (*core, *optional)


def seated(out):
    """The seats a launch started; an output directory from before the seats file had them all."""
    try:
        return (out / "seats").read_text().split()
    except FileNotFoundError:
        return list(SEATS)


def launch(args):
    return launch_panel(args.worktree, args.brief, args.out, args.tag, panel_seats(args.fable, args.neon))


def launch_snapshot(out):
    try:
        return json.loads((out / "launch.json").read_text())
    except FileNotFoundError:
        return {}  # Older launches can still be collected.


def launch_evidence(args):
    first = args.first.resolve()
    snapshot = launch_snapshot(first)
    if snapshot.get("round") == EVIDENCE_ROUND:
        raise ValueError(f"{first}: an evidence round cannot be followed by another round")
    launch_complete = first / "launch-complete"
    synthesis = first / "synthesis.md"
    if not launch_complete.is_file() or not synthesis.is_file():
        raise ValueError(f"{first}: first round has not finished collecting")
    summary, _, result = synthesis.read_text().rpartition(TALLY_SECTION)
    if not result.endswith(verdict_line("EVIDENCE_ROUND", FIRST_ROUND)):
        raise ValueError(f"{first}: first-round verdict does not call for an evidence round")
    seats = seated(first)
    question = None
    if snapshot:
        if args.tag == snapshot["tag"]:
            raise ValueError("use a fresh tag for the evidence round")
        worktree = Path(snapshot["worktree"])
    else:
        worktree, question = older_launch_inputs(first, args, seats)

    evidence = summary.partition(EVIDENCE_SECTION)[2]
    # Keep the flag in the existing launch record so a nested panel cannot occupy its path.
    if launch_complete.read_text() == EVIDENCE_LAUNCHED:
        raise ValueError(f"{first}: an evidence round has already launched")
    return launch_panel(worktree, first, args.out, args.tag, seats, question=question,
                        evidence=evidence, source_record=launch_complete)


def older_launch_inputs(first, args, seats):
    if args.worktree is None:
        raise ValueError(f"{first}: pass --worktree with the original worktree for this older launch")
    question, separator, _ = (first / "brief.md").read_text().rpartition(BALLOT_SECTION)
    if not separator or not question.strip():
        raise ValueError(f"{first}: could not recover the question from the saved brief")
    for seat in (*seats, "grok-probe", "neon-probe"):
        unit = first / seat / "unit"
        if unit.is_file() and unit.read_text().strip() == f"fastlane-{args.tag}-{seat}":
            raise ValueError("use a fresh tag for the evidence round")
    return args.worktree, question


def launch_panel(worktree, inputs, out, tag, seats, *, question=None, evidence=None, source_record=None):
    worktree = worktree.resolve()
    if not worktree.is_dir():
        raise ValueError(f"no worktree at {worktree}")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", tag):
        raise ValueError("tag must start with a letter or digit and use only letters, digits, _ or -")
    if question is None:
        question = (inputs / "question.md").read_text().strip()
    if not question:
        raise ValueError("question.md is empty")
    options = option_ids(inputs / "options")
    lenses = {}
    for seat in seats:
        path = inputs / f"{seat}.lens.md"
        if path.is_file():
            lenses[seat] = path.read_text()

    round_name = FIRST_ROUND if evidence is None else EVIDENCE_ROUND
    out = out.resolve()
    out.mkdir(parents=True)
    (out / "launch.json").write_text(json.dumps({
        "worktree": str(worktree), "tag": tag, "round": round_name,
    }) + "\n")
    (out / "question.md").write_text(question + "\n")
    (out / "options").write_text("\n".join(options) + "\n")
    (out / "seats").write_text(" ".join(seats) + "\n")
    for seat, lens in lenses.items():
        (out / f"{seat}.lens.md").write_text(lens)
    brief = out / "brief.md"
    if evidence is not None:
        question += ("\n\n## First-round evidence\n\n"
                     + (evidence or "No evidence lines were submitted.")
                     + "\n\nUse this evidence and cast a fresh ballot. "
                     "Do not open earlier round outputs or quote earlier ballots.")
    brief.write_text(f"""{question}{BALLOT_SECTION}Use only these option IDs: {', '.join(options)}.
Never copy or quote ballot lines from the question, another reader or an earlier round, your own included: the tally can take the first such lines in your answer as your vote.
Return exactly five plain-text lines, with these labels and no other text or code fences.
Keep EVIDENCE anonymous. Give facts and file:line citations without saying which option you pick, rank first or prefer.

PICK: <one option ID>
RANKING: <all option IDs, best first, separated by spaces>
CAN LIVE WITH: <acceptable option IDs separated by spaces, or - if none>
ARGUMENT: <your strongest argument for the pick, on one line>
EVIDENCE: <the facts and file:line citations your reasoning rests on, on one line>
""")
    # Reserve the source before starting readers so a write failure cannot start an unrecorded round.
    if source_record is not None:
        source_record.write_text(EVIDENCE_LAUNCHED)
    status = None
    try:
        status = subprocess.run([
            SCRIPTS / "review.sh", "--decision", worktree, brief, out, tag, *seats,
        ]).returncode
    finally:
        if source_record is not None and status != 0:
            source_record.write_text("")
    if status == 0:
        (out / "launch-complete").touch()
    return status


def ballot(directory, options):
    """Return the vote, whether a ballot was expected, and evidence from the completed answer."""
    try:
        if (directory / "exit").read_text().strip() != "success exited 0":
            return None, False, []
        text = (directory / "answer.md").read_bytes().decode(errors="surrogateescape")
    except (FileNotFoundError, UnicodeDecodeError):
        return None, False, []

    # Remove the report footer without joining ballot fields separated inside the answer.
    answer_lines = text.rstrip().splitlines(keepends=True)
    if answer_lines and answer_lines[-1].startswith("PROBLEM:"):
        while answer_lines and answer_lines[-1].startswith("PROBLEM:"):
            answer_lines.pop()
        text = "".join(answer_lines)
    lines = text.splitlines()
    parts = [line.split(":", 1) for line in lines]
    labels = tuple(part[0] if len(part) == 2 else "" for part in parts)
    evidence = []
    for label, part in zip(labels, parts):
        if label != "EVIDENCE":
            continue
        value = part[1].strip()
        try:
            value.encode()
        except UnicodeEncodeError:
            continue  # Evidence is optional and cannot make a valid vote unwritable.
        if value:
            evidence.append(value)
    non_empty = [i for i, line in enumerate(lines) if line.strip()]
    if not any(label in FIELDS or label == "EVIDENCE" for label in labels):
        needs_ballot = bool(non_empty) and (len(non_empty) > NOTICE_MAX_LINES or len(text) > NOTICE_MAX_CHARS)
        return None, needs_ballot, evidence

    for start in non_empty[:BALLOT_WINDOW]:
        end = start + len(FIELDS)
        if labels[start:end] == FIELDS:
            values = [part[1].strip() for part in parts[start:end]]
            answer = ballot_values(values, options)
            break
    else:
        return None, True, evidence
    if answer is None:
        return None, True, evidence

    pick, _ = answer
    for label, part in zip(labels, parts):
        if label == "PICK" and part[1].strip() != pick:
            return None, True, evidence
    return answer, True, evidence


def ballot_values(values, options):
    if not all(values):
        return None
    pick, ranking, acceptable, argument = values
    try:
        argument.encode()  # the synthesis must be writable as text
    except UnicodeEncodeError:
        return None
    rank = ranking.split()
    if rank[0] != pick or Counter(rank) != Counter(options):
        return None
    if acceptable != "-":
        choices = acceptable.split()
        if len(set(choices)) != len(choices) or not set(choices).issubset(options):
            return None
    return pick, argument


def verdict_line(verdict, round_name):
    return f"VERDICT: {verdict} ({round_name})\n"


def tally(out, options):
    # An unseated seat is not a missing or failed one: it is left out of the panel entirely.
    seats = seated(out)
    round_name = launch_snapshot(out).get("round", FIRST_ROUND)
    answers = {}
    unparsed = []
    evidence = []
    for seat in seats:
        answer, needs_ballot, lines = ballot(out / seat, options)
        evidence.extend(lines)
        if answer is not None:
            answers[seat] = answer
        elif needs_ballot:
            unparsed.append(seat)

    counts = Counter(pick for pick, _ in answers.values())
    total = len(answers)
    unseated = [seat for seat in CORE if seat not in seats]
    verdict = "OWNER_DECISION" if round_name == EVIDENCE_ROUND else "EVIDENCE_ROUND"
    if total and not unparsed:
        pick, votes = counts.most_common(1)[0]
        opus_agrees = "opus" in answers and answers["opus"][0] == pick
        # Without astra, a unanimous vote needs opus in it and at least two answers.
        if ((votes == total and (not unseated or (opus_agrees and total >= 2)))
                or (opus_agrees and (votes, total) in {(2, 3), (3, 4), (4, 5)})):
            verdict = f"{pick} accepted under the owner's 2026-11-05 panel rule"

    counts_line = " ".join(f"{option}={counts[option]}" for option in options)
    result = f"Not seated: {' '.join(unseated)}\n" if unseated else ""
    unparsed_line = f", {len(unparsed)} unparsed: {' '.join(unparsed)}" if unparsed else ""
    result += f"Counts ({total} answering{unparsed_line}): {counts_line}\n" + verdict_line(verdict, round_name)
    synthesis = [f"# Decision panel ({round_name})", ""]
    for seat in (*CORE, *(("neon",) if "neon" in seats else ()), "fable"):
        if seat in answers:
            pick, argument = answers[seat]
            synthesis.append(f"- {seat} picked {pick}. {argument}")
        elif seat in unparsed:
            synthesis.append(f"- {seat} had an answer that did not parse as a ballot.")
        elif seat in unseated:
            synthesis.append(f"- {seat} was not seated.")
        else:
            synthesis.append(f"- {seat} had no valid completed ballot.")
    # Publish the evidence with the tally so both reflect the same completed answers.
    return ("\n".join(synthesis) + EVIDENCE_SECTION
            + "\n".join(f"- {line}" for line in sorted(evidence)) + TALLY_SECTION + result)


def wait_for_readers(out, deadline_seconds):
    end = time.monotonic() + min(deadline_seconds, 3300)
    # Wait on each seated core seat, and neon, so a gone unit cannot end the wait for the others.
    seats = seated(out)
    for seat in (seat for seat in WAITED if seat in seats):
        directory = out / seat
        # A launch error can be reported after systemd has already started the unit.
        if not (directory / "unit").is_file():
            continue
        remaining = max(0, round(end - time.monotonic()))
        status = subprocess.run(
            [SCRIPTS / "wait.sh", str(remaining), directory], stdout=sys.stderr,
        ).returncode
        if status == 2:
            # wait.sh cannot distinguish a gone unit from a failed systemd query.
            unit = (directory / "unit").read_text().strip()
            state = subprocess.run(
                ["systemctl", "--user", "show", "--property=ActiveState", "--value", "--", unit],
                stdout=subprocess.PIPE, text=True,
            )
            if state.returncode or state.stdout.strip() not in ("inactive", "failed"):
                print(f"cannot confirm {unit} stopped; retry collection", file=sys.stderr)
                return 2
        elif status not in (0, 1):
            return status
    return 0


def collect(args):
    if args.deadline_seconds < 0:
        raise ValueError("deadline must be a non-negative number of seconds")
    out = args.out.resolve()
    if not (out / "launch-complete").is_file():
        raise ValueError(f"{out}: launch did not complete; use a fresh output directory and tag to retry")
    synthesis = out / "synthesis.md"
    if not synthesis.is_file():
        options = option_ids(out / "options")
        status = wait_for_readers(out, args.deadline_seconds)
        if status:
            return status
        # Publish a complete file once, even if another collector finishes at the same time.
        with tempfile.NamedTemporaryFile(mode="w", dir=out) as pending:
            pending.write(tally(out, options))
            pending.flush()
            try:
                os.link(pending.name, synthesis)
            except FileExistsError:
                pass
    print(synthesis.read_text().rsplit(TALLY_SECTION, 1)[1], end="")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("launch", help="launch readers and return")
    start.add_argument("worktree", type=Path)
    start.add_argument("brief", type=Path, help="directory containing question.md and options")
    start.add_argument("out", type=Path, help="fresh output directory")
    start.add_argument("tag", help="fresh unit name suffix")
    start.add_argument("--fable", action="store_true", help="include fable, seated only when named")
    start.add_argument("--neon", action="store_true",
                       help="include neon (agy) when FASTLANE_SEATS leaves it out; waited on like grok")
    start.set_defaults(run=launch)
    evidence = commands.add_parser("evidence-round", help="launch a second round after a first round accepts nothing")
    evidence.add_argument("first", type=Path, help="collected first-round output directory")
    evidence.add_argument("out", type=Path, help="fresh output directory")
    evidence.add_argument("tag", help="fresh unit name suffix")
    evidence.add_argument("--worktree", type=Path, help="original worktree for a first round launched by an older version")
    evidence.set_defaults(run=launch_evidence)
    finish = commands.add_parser("collect", help="wait for the seated core seats and neon, then write synthesis.md")
    finish.add_argument("deadline_seconds", type=int, help="wait in seconds, capped at 3300")
    finish.add_argument("out", type=Path)
    finish.set_defaults(run=collect)
    args = parser.parse_args()
    try:
        return args.run(args)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
