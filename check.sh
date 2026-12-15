#!/usr/bin/env python3
"""Run the full gate, or select and run the checks affected by a change."""

from argparse import ArgumentParser, SUPPRESS
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import suppress
from pathlib import Path, PurePosixPath
import os
import signal
import subprocess
import sys
import time


# Keep the full suite independent of the selection map. This order starts slower tests early.
ROOT_TESTS = ("install.test", "check-fast.test", "check-tracker.test")
TEST_PRIORITY = (
    "skills/session-supervisor/scripts/session-supervisor-relay.test",
    "skills/session-supervisor/scripts/session-supervisor-relay-wrap.test",
    "skills/session-supervisor/scripts/session-supervisor-relay-chunks.test",
    "skills/cfastlane/scripts/cfastlane.test",
    "skills/fastlane/scripts/fastlane.test",
    "skills/cfastlane/scripts/closeout.test",
    "skills/pr-with-codex-bot-review/scripts/bot-gate.test",
    "skills/pr-with-codex-bot-review/scripts/pr-watch.test",
    "skills/pdf-to-kindle-epub/scripts/pdf2epub.test",
)
SKILL_TEST = "skills/*/scripts/*.test"
UNIT_DIR = "scripts/units/"
TEST_PATTERNS = (SKILL_TEST, UNIT_DIR + "*.test")
SKILL_FILE = "skills/*/SKILL.md"
MAP = "check-map.tsv"
FULL_GATE_PATHS = {
    "check.sh": "gate changed",
    MAP: "gate map changed",
    "check-fast.test": "gate test changed",
    "install.sh": "installer changed",
    "install.test": "installer test changed",
}
DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none")
BUDGET_SECONDS = 120
OVER_BUDGET = 124
# Reserve time for process termination and the outer command's startup and reporting.
KILL_GRACE_SECONDS = 0.25
STARTUP_MARGIN_SECONDS = 0.25


def test_inventory(paths):
    tests = {path for path in paths if any(path_matches(path, pattern) for pattern in TEST_PATTERNS)}
    priority = [test for test in TEST_PRIORITY if test in tests]
    return (*priority, *ROOT_TESTS, *sorted(tests.difference(priority)))


def git_output(*args):
    return subprocess.check_output(("git", "--no-optional-locks", *args))


def git_paths(*args):
    return [os.fsdecode(path) for path in git_output(*args).split(b"\0") if path]


def working_skill_paths():
    entries = git_paths("ls-files", "-t", "--cached", "--others", "--exclude-standard", "-z",
                        "--", "skills/", UNIT_DIR)
    # Git marks a path left out by a sparse checkout with S. Keep it in the gate.
    return [entry[2:] for entry in entries if entry.startswith("S ") or os.path.lexists(entry[2:])]


def tree_skill_paths(ref):
    return git_paths("ls-tree", "-r", "--name-only", "-z", ref, "--", "skills/", UNIT_DIR)


def full_skill_paths():
    if Path(".git").exists():
        return working_skill_paths()
    # The detached full gate can run from an archive of the candidate with no Git metadata.
    return [path.as_posix() for pattern in TEST_PATTERNS
            for path in Path().glob(pattern) if not path.is_dir()]


def commit(ref):
    return git_output("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode().strip()


def changed_paths(base, tip, worktree):
    # With rename detection off Git reports a deletion and an addition, so both sides count.
    paths = set(git_paths(*DIFF, "--no-renames", "--name-only", "-z", base, tip, "--"))
    untracked = []
    if worktree:
        # Inspect the index and worktree separately so a later edit cannot hide an earlier one.
        paths.update(git_paths(*DIFF, "--no-renames", "--cached", "--name-only", "-z", tip, "--"))
        paths.update(git_paths(*DIFF, "--no-renames", "--name-only", "-z", "--"))
        untracked = git_paths("ls-files", "--others", "--exclude-standard", "-z")
        paths.update(untracked)
    return sorted(paths), untracked


def read_map(inventory):
    rules = []
    for number, line in enumerate(Path(MAP).read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        fields = line.split("\t")
        if len(fields) != 3 or not all(field.strip() for field in fields):
            raise ValueError(f"invalid row in {MAP} at line {number}")
        pattern, targets, reason = fields
        tests = []
        if targets != "-":
            for target in targets.split():
                matches = [test for test in inventory if test == target or (
                    target.endswith("/") and test.startswith(target)
                )]
                if not matches:
                    raise ValueError(f"unknown test or test prefix {target!r} in {MAP}:{number}")
                tests.extend(matches)
        rules.append((pattern, tests, reason))
    return rules


def path_matches(path, pattern):
    if pattern.endswith("/"):
        return path.startswith(pattern)
    return PurePosixPath("/" + path).match("/" + pattern)


def select_tests(paths, known_skills, inventory):
    fallbacks = [f"{FULL_GATE_PATHS[path]}: {path!r}" for path in paths if path in FULL_GATE_PATHS]
    if fallbacks:
        return {}, fallbacks

    try:
        rules = read_map(inventory)
    except (OSError, ValueError) as error:
        return {}, [f"cannot read gate map: {error}"]

    selected = {}
    for path in paths:
        parts = path.split("/", 2)
        known = len(parts) == 3 and parts[0] == "skills" and parts[1] in known_skills
        if known or path.startswith(UNIT_DIR):
            prefix = f"skills/{parts[1]}/" if known else UNIT_DIR
            reason = "own skill changed" if known else "unit scripts changed"
            for test in inventory:
                if test.startswith(prefix):
                    selected.setdefault(test, []).append(f"{reason}: {path!r}")
        for pattern, tests, reason in rules:
            if path_matches(path, pattern):
                known = True
                for test in tests:
                    selected.setdefault(test, []).append(f"{reason}: {path!r}")
        if not known:
            fallbacks.append(f"unmapped path: {path!r}")

    if not fallbacks and not selected:
        if paths:
            fallbacks.append("no tests matched: " + ", ".join(map(repr, paths)))
        else:
            fallbacks.append("no changed paths and no tests selected")
    return selected, fallbacks


def display_path(path):
    return path if path.isprintable() else repr(path)


def print_selection(selected, fallbacks, inventory):
    for reason in fallbacks:
        print(f"Fallback to full gate: {reason}", flush=True)
    tests = [test for test in inventory if fallbacks or test in selected]
    for test in tests:
        reason = "full gate fallback" if fallbacks else ", ".join(selected[test])
        print(f"Selected: {display_path(test)}\t{reason}", flush=True)
    return tests


def check_whitespace(base, tip, untracked):
    checks = [(*DIFF, "--check", base, tip, "--"),
              (*DIFF, "--cached", "--check", tip, "--"),
              (*DIFF, "--check", "--")]
    print("Checking whitespace with git diff --check", flush=True)
    passed = True
    for args in checks:
        if subprocess.run(("git", *args)).returncode:
            passed = False
    for path in untracked:
        # A clean --no-index diff of a new file may exit 1 because the inputs differ.
        result = subprocess.run(("git", "diff", "--no-index", "--no-ext-diff", "--no-textconv",
                                 "--check", "--", "/dev/null", path),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode not in (0, 1) or result.stdout:
            sys.stdout.write(result.stdout.decode(errors="replace"))
            passed = False
    return passed


def run_test(test):
    try:
        result = subprocess.run((f"./{test}",), stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    except OSError as error:
        return 1, str(error)
    return result.returncode, result.stdout.decode(errors="replace")


def run_tests(tests):
    passed = True
    with ThreadPoolExecutor(max_workers=min(len(tests), 8)) as pool:
        jobs = {pool.submit(run_test, test): test for test in tests}
        for job in as_completed(jobs):
            status, output = job.result()
            print(f"\n--- {display_path(jobs[job])} (exit {status}) ---")
            if output:
                print(output.rstrip("\n"))
            sys.stdout.flush()
            passed &= status == 0
    return passed


def run_selection(base_ref, tip_ref, execute):
    base = commit(base_ref)
    tip = commit(tip_ref if tip_ref is not None else "HEAD")
    paths, untracked = changed_paths(base, tip, tip_ref is None)
    tip_paths = tree_skill_paths(tip)
    skill_paths = working_skill_paths() if tip_ref is None else tip_paths
    known_skills = {path.split("/", 2)[1]
                    for path in (*tree_skill_paths(base), *tip_paths, *skill_paths)
                    if path_matches(path, SKILL_FILE) or path_matches(path, SKILL_TEST)}
    inventory = test_inventory(skill_paths)
    selected, fallbacks = select_tests(paths, known_skills, inventory)
    tests = print_selection(selected, fallbacks, inventory)
    if not execute:
        return 0

    whitespace_passed = check_whitespace(base, tip, untracked)
    tests_passed = run_tests(tests)
    if not whitespace_passed:
        print("Whitespace check failed.", file=sys.stderr)
    if not tests_passed:
        print("Selected tests failed.", file=sys.stderr)
    return 0 if whitespace_passed and tests_passed else 1


def run_fast(base, started):
    budget = float(os.environ.get("CHECK_FAST_BUDGET_SECONDS", BUDGET_SECONDS))
    if not 0 <= budget <= BUDGET_SECONDS:
        raise ValueError(f"CHECK_FAST_BUDGET_SECONDS must be between 0 and {BUDGET_SECONDS}")

    worker_deadline = started + budget - KILL_GRACE_SECONDS - STARTUP_MARGIN_SECONDS
    remaining = worker_deadline - time.monotonic()
    if remaining <= 0:
        status = OVER_BUDGET
    else:
        # Bound Git selection, whitespace checks and all test processes with one deadline.
        command = ("timeout", f"--kill-after={KILL_GRACE_SECONDS}s", f"{remaining:.9f}s",
                   sys.executable, __file__, f"--fast-worker={base}")
        with subprocess.Popen(command, start_new_session=True) as worker:
            try:
                status = worker.wait()
            except KeyboardInterrupt:
                with suppress(ProcessLookupError):
                    os.killpg(worker.pid, signal.SIGTERM)
                return 130

    finished = time.monotonic()
    elapsed = finished - started
    print(f"Total wall time: {elapsed:.3f} seconds")
    # GNU timeout can itself be killed while ending a process group after the grace period.
    if status in (-signal.SIGKILL, 128 + signal.SIGKILL) and finished >= worker_deadline:
        status = OVER_BUDGET
    if status == OVER_BUDGET or elapsed > budget:
        print(f"Over budget: the fast gate reached its {budget:g}-second limit.", file=sys.stderr)
        return OVER_BUDGET
    return status if status >= 0 else 128 - status


def main():
    started = time.monotonic()
    os.chdir(Path(__file__).resolve().parent)
    parser = ArgumentParser(description=__doc__, usage="%(prog)s [--fast BASE | --select BASE [TIP]]")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fast", metavar="BASE", help="run selected tests and check whitespace")
    mode.add_argument("--select", metavar="REF", nargs="+", help="show the selection without running checks")
    mode.add_argument("--fast-worker", metavar="BASE", help=SUPPRESS)
    args = parser.parse_args()
    if args.select and len(args.select) > 2:
        parser.error("--select expects BASE and an optional TIP")

    try:
        if args.fast is not None:
            return run_fast(args.fast, started)
        if args.fast_worker is not None:
            return run_selection(args.fast_worker, None, execute=True)
        if args.select:
            base_ref, *tip_ref = args.select
            return run_selection(base_ref, tip_ref[0] if tip_ref else None, execute=False)
        return 0 if run_tests(test_inventory(full_skill_paths())) else 1
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        print(f"check.sh: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
