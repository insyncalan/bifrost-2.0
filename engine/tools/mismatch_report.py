"""P11-09 (a): the report FILE of the 7.2 comparison (replay against the old rows), written from a compare result. This file only formats and writes; it does not run
any compare and opens no database. The result is a dict:

    imported (int), duplicate (int), rejected (list), skipped (list of (row, reason)), mismatches (list of (row, field, old, new)), rebuilt_equal (bool)

The file mismatch-report.txt: line 1 the count line, then every MISMATCH line, then every SKIPPED line, nothing else, nothing cut. compared = imported + duplicate +
rejected; skipped rows are not compared; rows_read = compared + skipped.

LIMIT: the adapter that runs a compare and hands its result here is not built (which module is the compare is not decided); the shapes above are this tool's own
contract, not checked against any compare."""
from pathlib import Path

NAME = "mismatch-report.txt"


def _one_line(text):
    return " ".join(str(text).split())


def lines(result, rows_read):
    compared = result["imported"] + result["duplicate"] + len(result["rejected"])
    skipped = result["skipped"]
    if rows_read != compared + len(skipped):
        raise ValueError(f"rows_read {rows_read} is not compared {compared} + skipped {len(skipped)}")
    out = [f"rows_read={rows_read} compared={compared} imported={result['imported']} duplicate={result['duplicate']} rejected={len(result['rejected'])} "
           f"skipped={len(skipped)} mismatches={len(result['mismatches'])} rebuilt_equal={result['rebuilt_equal']}"]
    out += [f"MISMATCH row={row} field={field} old={old!r} new={new!r}" for row, field, old, new in result["mismatches"]]
    out += [f"SKIPPED row={row} reason={_one_line(reason)}" for row, reason in skipped]
    return out


def write(result, rows_read, out_dir):
    """Write the report into out_dir (which must exist) and return its path. Nothing else is written."""
    body = "\n".join(lines(result, rows_read)) + "\n"
    out_dir = Path(out_dir)
    if not out_dir.is_dir():
        raise FileNotFoundError(f"the report folder is not there: {out_dir}")
    path = out_dir / NAME
    path.write_text(body, encoding="utf-8")
    return path
