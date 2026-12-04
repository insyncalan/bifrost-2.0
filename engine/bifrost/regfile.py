"""Refuse a non-regular input file BEFORE it can block (open() on a FIFO with no writer blocks forever).

Opened ONCE with O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC, then fstat on the fd: a file swapped for a FIFO cannot hang.
Wording of tools/exit_tick.open_regular (not imported: engine/bifrost does not import tools/).

API (stable; the other engine modules import it):
  check_regular(path)                 -> None; raises OSError('<name> is not a regular file') for a FIFO, folder, device or symlink (even one to a regular file),
                                         (no size check here: a ledger db may be big; read_regular_text refuses a file over MAX_INPUT (8 MB, the exit_tick cap) with ValueError('file too big (over 8388608 bytes)')).
                                         A missing path raises the OSError that os.open raises (FileNotFoundError).
  open_fd(path)                       -> fd of the regular file opened once, no size cap (for a sqlite file: connect to file:/dev/fd/<fd>?mode=ro, then close it).
  read_json(path)                     -> the parsed JSON of read_regular_text(path); a nest too deep for the parser (RecursionError) raises json.JSONDecodeError (a ValueError), like any bad JSON.
  read_regular_text(path, limit=None) -> str; the file's utf-8 text read from the fd opened once; limit = max characters or None. Same errors; bad utf-8 raises UnicodeDecodeError (a ValueError).
The fd is closed on every path.
"""
import errno
import json
import os
import stat

MAX_INPUT = 8 * 1024 * 1024      # the same cap as tools/exit_tick.MAX_INPUT: a bigger file is refused, never read whole


def _open(path, cap=True):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.EMLINK):      # O_NOFOLLOW on a symlink
            raise OSError("%s is not a regular file" % os.path.basename(path)) from None
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("%s is not a regular file" % os.path.basename(path))
        if cap and st.st_size > MAX_INPUT:
            raise ValueError("file too big (over %d bytes)" % MAX_INPUT)      # the wording of tools/exit_tick._load
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_fd(path):
    """-> an fd of the regular file, opened once (see above), NO size cap (a sqlite file may be big); the caller closes it. Connect through it: sqlite3.connect('file:/dev/fd/%d?mode=ro' % fd, uri=True)."""
    return _open(path, cap=False)


def check_regular(path):
    os.close(_open(path, cap=False))      # type only: a database file (the ledger) may be bigger than MAX_INPUT


def read_regular_text(path, limit=None):
    fd = _open(path)
    try:
        fh = open(fd, "rb")       # takes the fd over (closefd)
    except BaseException:
        os.close(fd)
        raise
    with fh:
        data = fh.read(MAX_INPUT + 1)      # bounded even when the file grows after the fstat
    if len(data) > MAX_INPUT:
        raise ValueError("file too big (over %d bytes)" % MAX_INPUT)
    text = data.decode("utf-8")
    return text if limit is None else text[:limit]


def read_json(path):
    text = read_regular_text(path)
    try:
        return json.loads(text)
    except RecursionError:      # a list nested 100000 deep: the same bad-JSON error every caller already handles
        raise json.JSONDecodeError("Expecting value", "", 0) from None
