"""entered_backfill: PURE dry planner (rows 2133, 2151). plan(rows) -> (planned, not_checked) for the stage 0 rows of {ticket: row} that have no int `entered`.
planned = [{"ticket", "entered"}] with entered equal to the recorded int ts of the row (above 0), never a guess. A stage 0 row is planned only when sweep_tick.tickets_from_rows reads it at stage 0 (the sweep's own rule, reused, not copied: stage_numbering 2, a whole-number stage, no sub_state rework); a stage 0 row the sweep refuses is that line, NOT CHECKED. A ticket key that is not all ASCII digits, and a row with no usable ts (missing, bool, not an int, 0 or less), are one NOT CHECKED line each and are not planned. Rows at another stage are ignored.
A rows value that is not a dict is one NOT CHECKED line, never an exception.
plan() itself writes nothing and reads nothing. Row 2212 adds a command line (main) around it:
  python3 tools/entered_backfill.py                        DRY (the default): reads the ledger (kv_ledger.cli_open, read only), one line per row, one count line, writes nothing. Exit 0, or 2 when any row is NOT CHECKED.
  python3 tools/entered_backfill.py --rows-file FILE       the same from {ticket: row} in a file (tests, a scratch copy).
  python3 tools/entered_backfill.py --apply (--rows 1,2 | --all) --allow-file FILE   LIVE: one guarded compare-and-set write per planned row (guard.write, only the field `entered`), a failed write stops the run (exit 2, names the row).
Live needs BOTH --apply and an --allow-file that is a regular non-empty file (lstat, checked at run time before every write); anything else is dry and the first line says so. A row that already has a valid entered is kept, never written; a bad existing entered (not a whole number, a bool, 0 or less, in the future, older than the row's own ts) is NOT CHECKED and not written.
stage_numbering (the answer to the 228 'stage_numbering None' rows): the row field kv_ledger.numbering_of reads (absent or 1 = the OLD numbers 0..8, 2 = the NEW numbers, stage = engine stage). The sweep (sweep_tick.tickets_from_rows -> kv_ledger.row_engine_stage) reads ONLY rows marked 2, so it refuses an unmarked row with 'stage_numbering None is not 2' (absent and null both print None). Those rows are not renumbered yet (tools/stage_renumber.py, row 1878 step 5): the missing input is the renumber, so the line says so; no entered is planned for them."""
import argparse
import os
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import json  # noqa: E402
import sweep_tick  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

BY = "entered-backfill"
MAX_FILE = 8 * 1024 * 1024
MAX_DEPTH = 64


def _int_s(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _digits(t):
    return isinstance(t, str) and t.isascii() and t.isdigit()


def plan(rows):
    if not isinstance(rows, dict):
        return [], ["NOT CHECKED: rows is not an object (%s)" % type(rows).__name__]
    planned, not_checked = [], []
    for t, r in rows.items():
        if not isinstance(r, dict) or r.get("stage") != 0:
            continue
        if not _digits(t):
            not_checked.append("NOT CHECKED: ticket %r: the key is not all digits" % (t,))
            continue
        tk, notes = sweep_tick.tickets_from_rows({t: r})
        if notes:
            not_checked.extend(notes)
            continue
        if tk[t]["stage"] != 0 or _int_s(r.get("entered")):
            continue
        ts = r.get("ts")
        if _int_s(ts) and ts > 0:
            planned.append({"ticket": t, "entered": ts})
        else:
            not_checked.append("NOT CHECKED: ticket %s: no recorded entry time" % t)
    return planned, not_checked


def _safe(v):
    """A short text of an untrusted value: a scalar shown (cut at 40), anything else by type name only (never repr of a nested value)."""
    if v is None or isinstance(v, (bool, int, float)):
        return repr(v)[:40]
    if isinstance(v, str):
        return repr(v[:40])
    return "a " + type(v).__name__


def _too_deep(v, limit=MAX_DEPTH):
    """True when v nests deeper than limit. Iterative: does not depend on the recursion limit."""
    stack = [(v, 0)]
    while stack:
        x, d = stack.pop()
        if isinstance(x, (dict, list, tuple)):
            if d >= limit:
                return True
            stack.extend((y, d + 1) for y in (x.values() if isinstance(x, dict) else x))
    return False


def _tk(t):
    return t if _digits(t) else _safe(t)


def _nc(t, why):
    return "ticket %s: NOT CHECKED: %s" % (_tk(t), why)


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool)


def classify(t, r, now):
    """(kind, value_or_text) for one ledger entry: ("planned", entered) | ("kept", entered) | ("ignored", text) | ("nc", line). Never raises."""
    try:
        return _classify(t, r, now)
    except Exception as e:      # noqa: BLE001
        return "nc", _nc(t, "the row could not be read (%s)" % type(e).__name__)


def _classify(t, r, now):
    tk = _tk(t)
    if not isinstance(r, dict):
        return "nc", "ticket %s: NOT CHECKED: row is not an object (%s)" % (tk, type(r).__name__)
    if _too_deep(r):
        return "nc", "ticket %s: NOT CHECKED: the row nests deeper than %d levels" % (tk, MAX_DEPTH)
    st = r.get("stage")
    if not _whole(st):
        return "nc", "ticket %s: NOT CHECKED: stage is not a whole number (%s)" % (tk, _safe(st))
    if st != 0:
        return "ignored", "ticket %s: ignored: stage %d is not 0" % (tk, st)
    if not _digits(t):
        return "nc", "ticket %s: NOT CHECKED: the key is not all digits" % tk
    if "stage_numbering" not in r or r["stage_numbering"] != 2 or isinstance(r["stage_numbering"], bool):
        if "stage_numbering" not in r:
            what, hint = "absent (the old numbering)", "; the missing input is the stage renumber of this row (tools/stage_renumber.py, row 1878 step 5)"
        elif r["stage_numbering"] is None:
            what, hint = "null", "; the missing input is a stage_numbering of 2 on this row (tools/stage_renumber.py, row 1878 step 5)"
        elif r["stage_numbering"] == 1 and not isinstance(r["stage_numbering"], bool):
            what, hint = "1 (the old numbering)", "; the missing input is the stage renumber of this row (tools/stage_renumber.py, row 1878 step 5)"
        else:
            what, hint = _safe(r["stage_numbering"]), " (not 1 or 2)"
        return "nc", "ticket %s: NOT CHECKED: stage_numbering is %s: the sweep reads only stage_numbering 2 rows, no entered planned%s" % (tk, what, hint)
    ts = r.get("ts")
    if r.get("entered") is not None:
        e = r["entered"]
        if not _whole(e):
            why = "is not a whole number (%s)" % _safe(e)
        elif e <= 0:
            why = "is not above 0 (%d)" % e
        elif e > now:
            why = "is in the future (%d)" % e
        elif _whole(ts) and ts > 0 and e < ts:
            why = "is older than the row's own ts (%d < %d)" % (e, ts)
        else:
            return "kept", e
        return "nc", "ticket %s: NOT CHECKED: the existing entered %s, not written" % (tk, why)
    if not (_whole(ts) and ts > 0):
        return "nc", "ticket %s: NOT CHECKED: no recorded entry time" % tk
    if ts > now:
        return "nc", "ticket %s: NOT CHECKED: the recorded entry time is in the future (%d)" % (tk, ts)
    planned, notes = plan({t: r})
    if notes:
        return "nc", _nc(t, notes[0].split(": ", 2)[-1])
    if planned:
        return "planned", planned[0]["entered"]
    return "nc", "ticket %s: NOT CHECKED: not planned by plan()" % tk


def classify_all(rows, now):
    """-> [(ticket, kind, value_or_text)] in key order, or None + one line when rows is not an object."""
    if not isinstance(rows, dict):
        return None, "NOT CHECKED: the ledger is not an object (%s)" % type(rows).__name__
    res = []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        k, v = classify(t, rows[t], now)
        res.append((t, k, v))
    return res, None


def allow_state(path):
    """(True, "") when path is a regular non-empty file (lstat: a symlink, a directory, an empty or missing file is not); else (False, why). Checked at run time."""
    if not path:
        return False, "no --allow-file"
    try:
        stt = os.lstat(path)
    except OSError:
        return False, "--allow-file is missing or unreadable"
    if not stat.S_ISREG(stt.st_mode):
        return False, "--allow-file is not a regular file (a symlink or a directory)"
    if stt.st_size == 0:
        return False, "--allow-file is empty"
    return True, ""


def load_rows(path):
    """({ticket: row}, None) or (None, why). One regular file, at most 8 MB; a parser that recurses too deep is NOT CHECKED, not a crash."""
    try:
        stt = os.lstat(path)
        if not stat.S_ISREG(stt.st_mode) or stt.st_size > MAX_FILE:
            return None, "the rows file is not a regular file of at most 8 MB"
        with open(path, "rb") as f:
            data = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError, RecursionError, UnicodeError) as e:
        return None, "the rows file could not be read (%s)" % type(e).__name__
    return data, None


def _row_list(s):
    out = []
    for x in s.split(","):
        if not _digits(x):      # no strip: '1\n', ' 1' and '1 ,2' are not ticket numbers
            raise argparse.ArgumentTypeError("--rows is a comma list of ticket numbers")
        out.append(x)
    if not out:
        raise argparse.ArgumentTypeError("--rows is empty")
    return out


def apply_rows(k, res, chosen, allow, out, now):
    """One guarded compare-and-set write per planned chosen row. -> (rc, written, not_checked_count). Stops at the first failed write."""
    written, nc = 0, 0
    todo = [(t, v) for t, kind, v in res if kind == "planned" and (chosen is None or str(t) in chosen)]
    known = {str(t): kind for t, kind, _ in res}
    for t in sorted(chosen or (), key=lambda x: (len(x), x)):
        if known.get(t) != "planned":
            nc += 1
            out(_nc(t, "named by --rows but not planned (%s)" % known.get(t, "no such row")))
    for t, v in todo:
        ok, why = allow_state(allow)
        if not ok:
            out(_nc(t, "%s now, stopped, %d written" % (why, written)))
            return 2, written, nc + 1
        try:
            got = k.get(str(t))
        except Exception as e:      # noqa: BLE001
            out(_nc(t, "the fresh read failed (%s), stopped, %d written" % (type(e).__name__, written)))
            return 2, written, nc + 1
        kind, val = classify(t, got[0], now) if got else ("nc", _nc(t, "the row is gone"))
        if kind == "kept":
            out("ticket %s: not written: it now has a valid entered %s" % (t, val))
            continue
        if kind != "planned" or val != v:
            nc += 1
            out(val if kind == "nc" else _nc(t, "the fresh row plans %s, not %s, not written" % (val, v)))
            continue
        row, rev = got
        new = dict(row, entered=v)
        try:
            k._run(k.guard.write(k.b, str(t), new, by=BY, cmd=BY, mode="update", last=rev, old=row, reason="row 2212: entered = the recorded ts of the stage 0 row", log_path=k.log_path))
        except Exception as e:      # noqa: BLE001
            out(_nc(t, "the write failed (%s), stopped, %d written" % (type(e).__name__, written)))
            return 2, written, nc + 1
        written += 1
        out("ticket %s: written entered %s" % (t, v))
    return (2 if nc else 0), written, nc


def main(argv=None, out=print, kvl=None, now=None):
    ap = argparse.ArgumentParser(description="row 2212: the entered backfill of stage 0 rows. DRY by default (writes nothing); live needs --apply, --rows LIST or --all, and --allow-file FILE")
    ap.add_argument("--rows-file", help="{ticket: row} from a json file instead of the KV (dry only)")
    ap.add_argument("--apply", action="store_true", help="write the planned entered values through the guarded path (needs --allow-file and --rows or --all)")
    ap.add_argument("--rows", type=_row_list, help="comma list of tickets to write")
    ap.add_argument("--all", action="store_true", help="write every planned row")
    ap.add_argument("--allow-file", help="a regular non-empty file: the explicit allow for a live run")
    a = ap.parse_args(argv)
    if a.rows and a.all:
        ap.error("--rows and --all are exclusive")
    if a.apply and not (a.rows or a.all):
        ap.error("--apply needs --rows LIST or --all")
    if a.apply and a.rows_file:
        out("NOT CHECKED: --apply writes the KV, not a rows file; nothing written")
        return 2
    now = int(__import__("time").time()) if now is None else now
    ok, why = allow_state(a.allow_file)
    live = bool(a.apply and ok)
    if live:
        out("entered_backfill: mode LIVE apply (allow file ok; one guarded write per planned row)")
    elif a.apply:
        out("entered_backfill: mode dry (--apply asked but %s; nothing written)" % why)
    else:
        out("entered_backfill: mode dry (reads only, nothing written)")
    opened = False
    failed = []
    if a.rows_file:
        rows, why = load_rows(a.rows_file)
        if why:
            out("NOT CHECKED: " + why)
            return 2
    else:
        k = kvl
        if k is None:
            k = kv_ledger.cli_open(BY)
            opened = True
            if k is None:
                return 2
        try:
            rows = k.rows()
            failed = list(k.failed_lines())
        except Exception as e:      # noqa: BLE001
            out("NOT CHECKED: the ledger read failed (%s)" % type(e).__name__)
            if opened:
                k.close()
            return 2
    try:
        res, why = classify_all(rows, now)
        if why:
            out(why)
            return 2
        for x in failed:
            out(x if isinstance(x, str) else "NOT CHECKED: a key could not be read")
        count = {"planned": 0, "kept": 0, "ignored": 0, "nc": len(failed)}
        for t, kind, v in res:
            count[kind] += 1
            out("ticket %s: planned entered %s" % (_tk(t), v) if kind == "planned" else "ticket %s: kept entered %s" % (_tk(t), v) if kind == "kept" else v)
        written, rc = 0, 2 if count["nc"] else 0
        if live and failed:
            out("NOT CHECKED: a key could not be read, NOTHING written")
            rc = 2
        elif live:
            rc2, written, nc2 = apply_rows(k, res, set(a.rows) if a.rows else None, a.allow_file, out, now)
            rc = max(rc, rc2)
        out("count: planned %d, kept %d, ignored %d, NOT CHECKED %d, written %d" % (count["planned"], count["kept"], count["ignored"], count["nc"], written))
        return rc
    finally:
        if opened:
            k.close()


if __name__ == "__main__":
    sys.exit(main())
