"""List recent manager brief sizes for a round, using file metadata only."""

import json
import os
import stat
import sys
import time
from contextlib import contextmanager


BRIEF_NAME = 'manager-brief.md'


@contextmanager
def directory(name, parent=None, access=os.O_RDONLY):
    fd = os.open(name, access | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def main(root):
    cutoff = time.time() - 7 * 24 * 60 * 60
    failed = False
    search = getattr(os, 'O_PATH', os.O_RDONLY)
    for branch, base in (('compressed', os.path.join(root, 'compressed')), ('.', root)):
        try:
            with directory(root) as root_fd, directory(branch, root_fd) as base_fd, os.scandir(base_fd) as folders:
                for folder in folders:
                    if '-manager' not in folder.name:
                        continue
                    path = os.path.join(base, folder.name, BRIEF_NAME)
                    try:
                        if not folder.is_dir(follow_symlinks=False):
                            continue
                        # Keep each lookup relative to the opened parent, including when a name is replaced.
                        with directory(folder.name, base_fd, search) as folder_fd:
                            info = os.stat(BRIEF_NAME, dir_fd=folder_fd, follow_symlinks=False)
                    except (FileNotFoundError, NotADirectoryError):
                        continue
                    except OSError as error:
                        print(f'Cannot inspect {json.dumps(path)}: {error.strerror}', file=sys.stderr)
                        failed = True
                        continue
                    if stat.S_ISREG(info.st_mode) and info.st_mtime >= cutoff:
                        flag = ' BRIEF_LARGE' if info.st_size > 32768 else ''
                        print(f'  BRIEF bytes={info.st_size} {json.dumps(path)}{flag}')
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as error:
            print(f'Cannot list {json.dumps(base)}: {error.strerror}', file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
