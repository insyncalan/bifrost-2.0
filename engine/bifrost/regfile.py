"""Refuse a non-regular input file BEFORE it can block (open() on a FIFO with no writer blocks forever).

The file is opened ONCE with O_RDONLY|O_NONBLOCK|O_NOFOLLOW|O_CLOEXEC (never blocks, never through a symlink), then fstat on the open fd:
only a regular file is read, so a file swapped for a FIFO between a check and the open cannot hang. Same wording as tools/exit_tick.open_regular
(not imported: engine/bifrost modules do not import tools/).

API (stable; the other engine modules import it):
  check_regular(path)                 -> None; raises OSError('<name> is not a regular file') for a FIFO, folder, device or symlink (even one to a regular file),
                                         ValueError('file too big (over 8388608 bytes)') for a file over MAX_INPUT (8 MB, the exit_tick cap).
                                         A missing path raises the OSError that os.open raises (FileNotFoundError).
  read_regular_text(path, limit=None) -> str; the file's utf-8 text read from the fd opened once; limit = max characters or None. Same errors; bad utf-8 raises UnicodeDecodeError (a ValueError).
The fd is closed on every path.
"""
import errno
import os
import stat

MAX_INPUT = 8 * 1024 * 1024      # the same cap as tools/exit_tick.MAX_INPUT: a bigger file is refused, never read whole


def _open(path):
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
        if st.st_size > MAX_INPUT:
            raise ValueError("file too big (over %d bytes)" % MAX_INPUT)      # the wording of tools/exit_tick._load
    except BaseException:
        os.close(fd)
        raise
    return fd


def check_regular(path):
    os.close(_open(path))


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
