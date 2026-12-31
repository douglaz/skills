"""Show milestone progress without reading log or transcript contents."""

import errno
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from contextlib import contextmanager


@contextmanager
def directory(name, parent=None):
    fd = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def marker(parent, name, pattern):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    except FileNotFoundError:
        return "-"
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENXIO):
            return "?"
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return "?"
        with os.fdopen(fd, "rb") as source:
            fd = None
            value = source.read(128).strip().decode("ascii", "replace")
            return value if re.fullmatch(pattern, value) else "?"
    finally:
        if fd is not None:
            os.close(fd)


def original_base(path):
    # Earlier launches recorded the initial revision only in the first state line.
    try:
        with (Path.home() / ".local/state" / path.name / "state.txt").open() as source:
            match = re.search(r", base ([0-9a-f]{7,64}) on ", source.readline(1024))
            return match[1] if match else "-"
    except OSError:
        return "-"


def commits(folder, base):
    if base in ("-", "?"):
        return "?"
    try:
        with directory("repo", folder) as repo:
            result = subprocess.run(["git", "rev-list", "--count", f"{base}..HEAD"],
                                    cwd=f"/proc/self/fd/{repo}", pass_fds=(repo,),
                                    capture_output=True, timeout=5)
            count = result.stdout.strip()
            if result.returncode == 0 and count.isdigit():
                return count.decode()
    except (FileNotFoundError, NotADirectoryError, subprocess.TimeoutExpired):
        pass
    return "?"


def report(folder, path, seen):
    with directory("runs", folder) as runs:
        log = os.stat("log.md", dir_fd=runs, follow_symlinks=False)
        key = log.st_dev, log.st_ino
        if not stat.S_ISREG(log.st_mode) or key in seen:
            return
        seen.add(key)
        minutes = max(0, int((time.time() - log.st_mtime) / 60))
        done = marker(runs, "DONE", "[0-9a-f]{7,64}")
        base = marker(runs, "base", "[0-9a-f]{7,64}")
    if base == "-":
        base = original_base(path)
    steps = []
    for name in sorted(os.listdir(folder)):
        if not re.fullmatch(r"unit-[\w.-]+", name):
            continue
        try:
            with directory(name, folder) as step:
                result = marker(step, "exit", r"[\w -]+")
                steps.append(f"{name[5:]}=[{result}]")
        except (FileNotFoundError, NotADirectoryError):
            continue
    print(f"  RUN {json.dumps(str(path))} DONE={done} quiet={minutes}m commits={commits(folder, base)}", *steps)


def main(root):
    seen = set()
    failed = False
    for branch in ("compressed", "fast", "."):
        base = Path(root) / branch
        try:
            with directory(root) as parent, directory(branch, parent) as fd, os.scandir(fd) as folders:
                for entry in folders:
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                        with directory(entry.name, fd) as folder:
                            if os.fstat(folder).st_uid == os.getuid():
                                report(folder, base / entry.name, seen)
                    except (FileNotFoundError, NotADirectoryError):
                        continue
                    except PermissionError as error:
                        if entry.stat(follow_symlinks=False).st_uid != os.getuid():
                            continue
                        print(f"Cannot inspect {json.dumps(entry.name)}: {error.strerror}", file=sys.stderr)
                        failed = True
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            print(f"Cannot scan {json.dumps(str(base))}: {error.strerror}", file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
