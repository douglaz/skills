# A review holds its own marker lock while launching. Match only this user's
# markers and probe the locks without waiting.
warn_if_review_launching() {
  $review_warned && return 0
  if python3 -I - "${CFASTLANE_REVIEW_MARKER_DIR:-/tmp}" 2>/dev/null <<'PY'
import fcntl
import os
import stat
import sys
from pathlib import Path


uid = os.geteuid()
for marker in Path(sys.argv[1]).glob(f'cfastlane-review.{uid}.*'):
    try:
        fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if info.st_uid != uid or not stat.S_ISREG(info.st_mode):
                continue
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                sys.exit(0)
        finally:
            os.close(fd)
    except OSError:
        pass
sys.exit(1)
PY
  then
    (printf '%s\n' 'WARNING: A cfastlane review launch overlapped this install. Its record may name the wrong launcher version.' >&2) || :
    review_warned=true
  fi
}
