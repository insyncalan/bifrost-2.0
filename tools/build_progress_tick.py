#!/usr/bin/env python3
"""build_progress_tick (G11 V1 gap): the caller of engine/bifrost/build_progress.py. It reads the tickets at stage 2 from the KV, the named-test results from a FILE
(as exit_tick reads its inputs; no test is run here), hands each ticket to build_progress.step and prints ONE line per ticket.

    python3 tools/build_progress_tick.py --results FILE [--apply]

--results: {"<ticket>": {"named": ["tests/<file>.py::<name>", ...], "results": {"<test>": "pass"|...}, "hour": int, "history": [int, ...]}}.
hour = whole hours since the branch cut (or the QA fail); history = the counts logged in this window, oldest first. Who produces this file is NOT CHECKED (another row).
Stage 2 = bifrost.kv_ledger.engine_view(row)[0] == 2 (no second rule here). The KV is only READ (kv_ledger.open_live, tower python).
A ticket with no entry in the file, a results map that is not a map, or a bad hour or history is NOT CHECKED, never "no movement". A results file that cannot be read makes every stage 2 ticket NOT CHECKED.
The file must be a regular file (exit_tick.open_regular: lstat, O_NONBLOCK|O_NOFOLLOW, fstat), at most exit_tick.MAX_INPUT bytes; every printed line is escaped (exit_tick.safe_line). Never a traceback.
Dry is the default: nothing is written. --apply is REFUSED (exit 2): no writer is named, and the stop itself is a later row.
Output, one line per ticket, then one summary line:
    ticket <t> movement count <n> last <m>          the count rose
    ticket <t> no movement count <n> last <m>       the count did not rise (at the stop hour the step says stop: nothing is stopped here)
    ticket <t> baseline count <n>                   hour 0 or no history: the first count
    ticket <t> already done count <n>               hour 0 and every named test passes
    ticket <t> NOT CHECKED: <why>
    build-progress tickets=<n> not_checked=<n>
Exit 0 = every ticket checked (or none at stage 2), 2 = anything NOT CHECKED, a bad argument or REFUSED.
LIMIT: not run against the live KV, GitHub, Dum-E or the tower crontab (NOT CHECKED)."""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (the one copy of open_regular, safe_line and _load)
from exit_tick import safe_line  # noqa: E402
from bifrost import build_progress, kv_ledger  # noqa: E402

WRITER = None          # no writer is named: --apply writes nothing
STAGE = 2
KV_USER = "build-progress"
REFUSED_APPLY = "REFUSED: --apply writes nothing: no writer is named"
SUMMARY = "build-progress tickets=%s not_checked=%s"


def live_reader():
    """-> (rows {ticket: row dict}, [NOT CHECKED lines of the keys that could not be read]). Raises kv_ledger.NotChecked."""
    kvl = kv_ledger.open_live(by=KV_USER)
    try:
        return kvl.rows(), kvl.failed_lines()
    finally:
        kvl.close()


def stage_2(rows):
    """PURE. rows {ticket: KV row} -> the tickets at stage 2, by number (a key that is not a plain number or a row that is not a dict is no ticket)."""
    got = [t for t, r in rows.items() if isinstance(t, str) and t.isascii() and t.isdigit() and isinstance(r, dict) and kv_ledger.engine_view(r)[0] == STAGE]
    return sorted(got, key=int)


def judge(ent):
    """PURE. one results entry -> the line text after 'ticket <t> '. Raises ValueError (the caller says NOT CHECKED)."""
    if not isinstance(ent, dict):
        raise ValueError("no entry in the results file")
    hist = ent.get("history")
    if not isinstance(hist, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in hist):
        raise ValueError("history is not a list of counts")
    named = ent.get("named")
    if isinstance(named, list) and not all(isinstance(x, str) for x in named):
        raise ValueError("the entry's named list must hold text only")
    count = build_progress.passing(named, ent.get("results"))
    got = build_progress.step(ent.get("hour"), hist, count, len(set(named)) if count is not None else None)
    if got["action"] == "not checked":
        raise ValueError("the named-test results were not read")
    if got["action"] == "already_done":
        return "already done count %d" % got["count"]
    if got["action"] == "baseline":
        return "baseline count %d" % got["count"]
    return "%s count %d last %d" % ("movement" if got["moved"] else "no movement", got["count"], got["last"])


def main(argv=None, reader=None, out=print):
    """a crash that is not one of the named cases is NOT CHECKED, exit 2: never a traceback; every printed line is escaped"""
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, reader, out)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: build_progress_tick crashed (%s), nothing more done" % type(e).__name__)
        out(SUMMARY % ("-", "-"))
        return 2


def _main(argv, reader, out):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--apply", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.apply and not callable(WRITER):
        out(REFUSED_APPLY)
        out(SUMMARY % ("-", "-"))
        return 2
    try:
        got = (reader or live_reader)()
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and isinstance(got[0], dict) and isinstance(got[1], list)):
            raise ValueError("KV answered a wrong shape")
        tickets = stage_2(got[0])
    except kv_ledger.NotChecked as e:
        out(str(e)[:300])
        out(SUMMARY % ("-", "-"))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: KV not read (%s)" % type(e).__name__)
        out(SUMMARY % ("-", "-"))
        return 2
    for n in got[1]:
        out(str(n)[:300])
    rc, results = (2 if got[1] else 0), None
    try:
        results = exit_tick._load(a.results)
        if not isinstance(results, dict):
            raise ValueError("the results file must hold a json object")
    except (OSError, ValueError, RecursionError) as e:
        why = "results file not read (%s: %s)" % (type(e).__name__, e)
    bad = 0
    for t in tickets:
        try:
            if results is None:
                raise ValueError(why)
            out("ticket %s %s" % (t, judge(results.get(t))))
        except (ValueError, TypeError) as e:
            bad += 1
            out("ticket %s NOT CHECKED: %s" % (t, e))
    out(SUMMARY % (len(tickets), bad))
    return 2 if bad or rc else 0


if __name__ == "__main__":
    sys.exit(main())
