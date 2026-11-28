"""P11-10 (d) and (e): the input gate and the row accounting of the 7.2 run on the old rows. It reads one JSON file and checks plain dicts; it runs no compare,
opens no database and writes nothing.

load(path)    the rows (a dict keyed by the row number as text); a missing file raises InputMissing, message "NOT CHECKED: input missing: <path>";
              a path that exists but is not a file (a directory) raises InputNotFile, "NOT CHECKED: input is not a file: <path>";
              bytes that are not UTF-8 raise InputNotJson, "NOT CHECKED: input is not UTF-8 text: <path>";
              a file that is not valid JSON (empty or truncated too) raises InputNotJson, message "NOT CHECKED: input is not valid JSON: <path>".
              This module has no command line: a caller that turns these two errors into an exit code is outside it (exit 2 not set here).
summary(rows) the checks of Done (d), including that every row is a dict with the keys row and stage (ValueError naming the key, never a raw error); returns {"n": rows in the file, "stage_counts": {stage: count}}, both computed from the file.
account(n, r) the check of Done (e) on a compare result r (imported, duplicate, rejected, skipped); returns the counts or raises.

LIMIT: duplicate keys inside the JSON text are not detected (json keeps the last one). The result r is the plain dict of the P11-09 report, not checked against any compare. The result holds counts of imported and duplicate rows, not their
ids, so account() cannot name the row ids that are missing: it states the difference. P11-10 (f), (g) and the check that a real compare run says rows_read = n
are not here (they need the compare)."""
import json
from pathlib import Path


class InputMissing(FileNotFoundError):
    pass


class InputNotFile(ValueError):
    pass


class InputNotJson(ValueError):
    pass


def load(path):
    path = Path(path)
    if not path.exists():
        raise InputMissing(f"NOT CHECKED: input missing: {path}")
    if not path.is_file():
        raise InputNotFile(f"NOT CHECKED: input is not a file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        raise InputNotJson(f"NOT CHECKED: input is not UTF-8 text: {path}") from None
    except json.JSONDecodeError:
        raise InputNotJson(f"NOT CHECKED: input is not valid JSON: {path}") from None


def summary(rows):
    if not isinstance(rows, dict):
        raise ValueError(f"input is not a dict of rows: {type(rows).__name__}")
    if not rows:
        raise ValueError("input has no rows")
    first_key, first_value = next(iter(rows.items()))
    if not isinstance(first_value, dict):
        raise ValueError(f"row key {first_key}: value is not a dict: {type(first_value).__name__}")
    for need in ("row", "stage"):
        if need not in first_value:
            raise ValueError(f"row key {first_key}: missing required key: {need}")
    first = set(first_value)
    counts = {}
    for key, value in rows.items():
        if not isinstance(value, dict):
            raise ValueError(f"row key {key}: value is not a dict: {type(value).__name__}")
        if set(value) != first:
            raise ValueError(f"row key {key}: keys differ from the first row: {', '.join(sorted(set(value) ^ first))}")
        if str(value["row"]) != key:
            raise ValueError(f"row key {key}: row field is {value['row']}")
        stage = value["stage"]
        if type(stage) is not int:
            raise ValueError(f"row key {key}: stage is not an int: {type(stage).__name__}")
        counts[stage] = counts.get(stage, 0) + 1
    return {"n": len(rows), "stage_counts": dict(sorted(counts.items()))}


def account(n, result):
    rejected = [row for row, _ in result["rejected"]]
    skipped = [row for row, _ in result["skipped"]]
    both = sorted(set(rejected) & set(skipped))
    if both:
        raise ValueError(f"row(s) both rejected and skipped: {both}")
    compared = result["imported"] + result["duplicate"] + len(rejected)
    if compared + len(skipped) != n:
        raise ValueError(f"rows read {n} but compared {compared} + skipped {len(skipped)} = {compared + len(skipped)}: "
                         f"{n - compared - len(skipped)} row(s) not accounted for")
    return {"rows_read": n, "compared": compared, "skipped": len(skipped), "rejected": len(rejected)}
