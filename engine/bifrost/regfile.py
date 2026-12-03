"""Refuse a non-regular input file BEFORE opening it (open() on a FIFO with no writer blocks forever).

API (stable; the other engine modules import it):
  check_regular(path)                 -> None; raises OSError('<name> is not a regular file') when path is not a regular file
                                         (os.lstat first: a symlink is REFUSED, even one to a regular file, like open_regular; then S_ISREG).
                                         A missing path raises the OSError that os.lstat raises (FileNotFoundError).
  read_regular_text(path, limit=None) -> str; check_regular(path), then the file's text (utf-8); limit = max characters or None.
"""
import os
import stat


def check_regular(path):
    m = os.lstat(path).st_mode
    if stat.S_ISLNK(m) or not stat.S_ISREG(m):
        raise OSError("%s is not a regular file" % os.path.basename(path))   # the wording of tools/exit_tick.open_regular


def read_regular_text(path, limit=None):
    check_regular(path)
    with open(path, encoding="utf-8") as fh:
        return fh.read() if limit is None else fh.read(limit)
