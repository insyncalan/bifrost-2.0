"""P11-09 (a): the report FILE of the 7.2 comparison (replay against the old rows), written from a compare result. This file only formats and writes; it does not run
any compare and opens no database. The result is a dict:

    imported (int), duplicate (int), rejected (list), skipped (list of (row, reason)), mismatches (list of (row, field, old, new)), rebuilt_equal (bool)

The file mismatch-report.txt: line 1 the count line, then every MISMATCH line, then every SKIPPED line, nothing else, nothing cut. compared = imported + duplicate +
rejected; skipped rows are not compared; rows_read = compared + skipped.

Overwrite rule: a second write replaces the file; no backup is kept and nothing is appended. The file is UTF-8. The text is encoded first (strict), then written to a
temp file in the same folder and moved over the report with os.replace: a text that cannot be encoded (a lone surrogate) raises before anything is written and an
existing report stays byte-identical; no temp file is left behind. Every written value is put on one line (whitespace collapsed, other control characters written as \\xNN, see _one_line), so no value can forge a line. Counts (imported, duplicate,
rows_read) must be int (not bool, not float) and not negative; rebuilt_equal must be a bool; anything else raises ValueError. Only the counts of rejected rows are
used, not the rejected rows themselves.

LIMIT: the adapter that runs a compare and hands its result here is not built (which module is the compare is not decided); the shapes above are this tool's own
contract, not checked against any compare.
LIMIT: no fsync (the data is not forced to disk before the move; a power cut can leave the old or an empty report). A symlinked out_dir is followed. A symlinked
report file is replaced by a regular file (not written through; pinned). The report file is 0600 (pinned). Overwrite is silent (no warning, no backup). rejected,
skipped and mismatches are not type-checked: None or a number raises TypeError (pinned), any other sized object is not refused here."""
import os
import re
import tempfile
from pathlib import Path

NAME = "mismatch-report.txt"


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _one_line(text):
    """One decision: whitespace of every kind (str.split(): space, tab, \\r, \\n, \\x0b, \\x0c, \\x1c-\\x1f, \\x85, \\u2028, \\u2029 and the rest) collapses to ONE
    space (a run of white space becomes a single space, never several), so no value can break the line; every control character that is left (\\x00-\\x08, \\x0e-\\x1b, \\x7f, among them \\x00 \\x1b \\x7f) is written escaped
    as \\xNN (lower-case hex), so the file holds no raw control character. Nothing is cut."""
    return _CONTROL.sub(lambda m: "\\x%02x" % ord(m.group()), " ".join(str(text).split()))


def _count(name, value):
    if type(value) is not int or value < 0:
        raise ValueError(f"{name} must be a whole number of 0 or more, got {value!r}")
    return value


def lines(result, rows_read):
    _count("rows_read", rows_read)
    _count("imported", result["imported"])
    _count("duplicate", result["duplicate"])
    if type(result["rebuilt_equal"]) is not bool:
        raise ValueError(f"rebuilt_equal must be True or False, got {result['rebuilt_equal']!r}")
    compared = result["imported"] + result["duplicate"] + len(result["rejected"])
    skipped = result["skipped"]
    if rows_read != compared + len(skipped):
        raise ValueError(f"rows_read {rows_read} is not compared {compared} + skipped {len(skipped)}")
    out = [f"rows_read={rows_read} compared={compared} imported={result['imported']} duplicate={result['duplicate']} rejected={len(result['rejected'])} "
           f"skipped={len(skipped)} mismatches={len(result['mismatches'])} rebuilt_equal={result['rebuilt_equal']}"]
    out += [f"MISMATCH row={_one_line(row)} field={_one_line(field)} old={_one_line(repr(old))} new={_one_line(repr(new))}" for row, field, old, new in result["mismatches"]]
    out += [f"SKIPPED row={_one_line(row)} reason={_one_line(reason)}" for row, reason in skipped]
    return out


def write(result, rows_read, out_dir):
    """Write the report into out_dir (which must exist) and return its path. Nothing else is written."""
    data = ("\n".join(lines(result, rows_read)) + "\n").encode("utf-8")
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        raise FileNotFoundError(f"the report folder is not there: {out_dir}")
    path = out_dir / NAME
    fd, tmp = tempfile.mkstemp(dir=out_dir, prefix=".mismatch-report-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path
