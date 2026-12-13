"""List recent manager brief sizes for a round, using file metadata only."""

import json
import os
import stat
import sys
import time
from contextlib import contextmanager
from fnmatch import fnmatchcase


@contextmanager
def directory(name, parent=None, access=os.O_RDONLY):
    fd = os.open(name, access | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def report_brief(folder_fd, folder_path, name, cutoff, seen):
    path = os.path.join(folder_path, name)
    try:
        info = os.stat(name, dir_fd=folder_fd, follow_symlinks=False)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as error:
        print(f'Cannot inspect {json.dumps(path)}: {error.strerror}', file=sys.stderr)
        return True
    if not stat.S_ISREG(info.st_mode) or info.st_mtime < cutoff:
        return False
    identity = (info.st_dev, info.st_ino)
    if identity in seen:
        return False
    seen.add(identity)
    flag = ' BRIEF_LARGE' if info.st_size > 32768 else ''
    print(f'  BRIEF bytes={info.st_size} {json.dumps(path)}{flag}')
    return False


def report_briefs(folder_fd, folder_path, cutoff, seen):
    failed = False
    try:
        with directory('.', folder_fd) as list_fd, os.scandir(list_fd) as entries:
            for entry in entries:
                name = entry.name
                if fnmatchcase(name, '*brief*.md') and 'log' not in name and 'archive' not in name:
                    failed |= report_brief(folder_fd, folder_path, name, cutoff, seen)
    except PermissionError as error:
        # A directory can permit lookup of a known name while denying listing.
        report_brief(folder_fd, folder_path, 'manager-brief.md', cutoff, seen)
        print(f'Cannot list {json.dumps(folder_path)}: {error.strerror}', file=sys.stderr)
        return True
    return failed


def main(root):
    cutoff = time.time() - 7 * 24 * 60 * 60
    failed = False
    search = getattr(os, 'O_PATH', os.O_RDONLY)
    seen = set()
    for branch, base in (('compressed', os.path.join(root, 'compressed')), ('.', root)):
        try:
            with directory(root) as root_fd, directory(branch, root_fd) as base_fd, os.scandir(base_fd) as folders:
                for folder in folders:
                    if '-manager' not in folder.name:
                        continue
                    path = os.path.join(base, folder.name)
                    try:
                        if not folder.is_dir(follow_symlinks=False):
                            continue
                        # Keep each lookup relative to the opened parent, including when a name is replaced.
                        with directory(folder.name, base_fd, search) as folder_fd:
                            failed |= report_briefs(folder_fd, path, cutoff, seen)
                    except (FileNotFoundError, NotADirectoryError):
                        continue
                    except OSError as error:
                        print(f'Cannot inspect {json.dumps(path)}: {error.strerror}', file=sys.stderr)
                        failed = True
                        continue
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            print(f'Cannot list {json.dumps(base)}: {error.strerror}', file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
