#!/usr/bin/env python3
"""build_progress_tick (G11 V1 gap): the caller of engine/bifrost/build_progress.py. It reads the tickets at stage 2 from the KV, the named-test results from a FILE
(as exit_tick reads its inputs; no test is run here), hands each ticket to build_progress.step and prints ONE line per ticket.

    python3 tools/build_progress_tick.py --results FILE [--apply --db LEDGER --switch FILE]

--results: {"<ticket>": {"named": ["tests/<file>.py::<name>", ...], "results": {"<test>": "pass"|...}, "hour": int, "history": [int, ...]}}.
hour = whole hours since the branch cut (or the QA fail); history = the counts logged in this window, oldest first. Who produces this file is NOT CHECKED (another row).
Stage 2 = bifrost.kv_ledger.engine_view(row)[0] == 2 (no second rule here). The KV is only READ (kv_ledger.open_live, tower python).
A ticket with no entry in the file, a results map that is not a map, or a bad hour or history is NOT CHECKED, never "no movement". A results file that cannot be read makes every stage 2 ticket NOT CHECKED.
The file must be a regular file (exit_tick.open_regular: lstat, O_NONBLOCK|O_NOFOLLOW, fstat), at most exit_tick.MAX_INPUT bytes; every printed line is escaped (exit_tick.safe_line). Never a traceback.
Dry is the default: nothing is written; a ticket the step says to stop gets a `would write` line. --apply alone is REFUSED (exit 2): no writer is named.
--apply --db LEDGER --switch FILE (row NEW-N3b) writes BUILD_STOPPED for each stage 2 ticket whose step is "stop", through bifrost.red_marker.send_back (red and its BOARD_SET order at hour 5 only),
with ts = the entry's `since` (the window start, a whole number: never the wall clock), so a second run is a duplicate and writes nothing. It is REFUSED unless the switch is a regular file a person made
(exit_tick.open_regular: never blocks, no symlink). The writer targets the sqlite ledger file: its effect on the live KV is NOT CHECKED. The cron line never carries --apply.
An entry that stops needs `since` (a whole number of seconds, 0 to 4102444800); without it the ticket is NOT CHECKED and stops nothing.
Output, one result line per ticket (a stop adds its would write / written / already written line), then one summary line:
    ticket <t> movement count <n> last <m>          the count rose
    ticket <t> no movement count <n> last <m>       the count did not rise (at the stop hour the step says stop)
    would write: ticket <t> BUILD_STOPPED hour <h>  dry, the step says stop
    written: ticket <t> BUILD_STOPPED hour <h>      --apply, the event is in the ledger
    already written: ticket <t> BUILD_STOPPED hour <h>   --apply, the same stop was written before: nothing new
    build_progress_tick writer=ledger-event         --apply, before the ticket lines
    ticket <t> baseline count <n>                   hour 0 or no history: the first count
    ticket <t> already done count <n>               hour 0 and every named test passes
    ticket <t> NOT CHECKED: <why>
    build-progress tickets=<n> not_checked=<n>
Exit 0 = every ticket checked (or none at stage 2), 2 = anything NOT CHECKED, a bad argument or REFUSED.
LIMIT: not run against the live KV, GitHub, Dum-E or the tower crontab (NOT CHECKED)."""
import argparse
import os
import sqlite3
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (the one copy of open_regular, safe_line and _load)
from exit_tick import safe_line  # noqa: E402
from bifrost import build_progress, db, kv_ledger, red_marker  # noqa: E402

WRITER = None          # no writer is named: --apply writes nothing
STAGE = 2
KV_USER = "build-progress"
REFUSED_APPLY = "REFUSED: --apply writes nothing: no writer is named"
REFUSED_SWITCH = "REFUSED: --apply needs the stop switch file (a person makes it): %s"
WRITER_NAME = "ledger-event"
MAX_SINCE = 4102444800      # year 2100: a larger time is not a time
MAX_HOUR = 100000           # a stop at a larger hour is not a build hour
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


def decide(ent):
    """PURE. one results entry -> the build_progress.step result. Raises ValueError (the caller says NOT CHECKED)."""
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
    return got


def judge(ent):
    """PURE. one results entry -> the line text after 'ticket <t> '. Raises ValueError (the caller says NOT CHECKED)."""
    got = decide(ent)
    if got["action"] == "already_done":
        return "already done count %d" % got["count"]
    if got["action"] == "baseline":
        return "baseline count %d" % got["count"]
    return "%s count %d last %d" % ("movement" if got["moved"] else "no movement", got["count"], got["last"])


def window_start(ent):
    """PURE. the entry's `since`: a whole number of seconds, not a bool, 0 to MAX_SINCE. Raises ValueError."""
    since = ent.get("since")
    if not isinstance(since, int) or isinstance(since, bool) or not 0 <= since <= MAX_SINCE:
        raise ValueError("a stop needs `since`, the window start as whole seconds")
    return since


def switch_ok(path):
    """True when the switch is a regular file (never blocks, never through a symlink)."""
    try:
        os.close(exit_tick.open_regular(path, os.O_RDONLY))
        return True
    except OSError:
        return False


def main(argv=None, reader=None, out=print, clock=time.time):
    """a crash that is not one of the named cases is NOT CHECKED, exit 2: never a traceback; every printed line is escaped"""
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, reader, out, clock)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: build_progress_tick crashed (%s), nothing more done" % type(e).__name__)
        out(SUMMARY % ("-", "-"))
        return 2


def _main(argv, reader, out, clock):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--db", help="the ledger file the BUILD_STOPPED is written to (with --apply and --switch)")
    ap.add_argument("--switch", help="the stop switch: a regular file a person makes; --apply is REFUSED without it")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.apply and not callable(WRITER) and not a.db:
        out(REFUSED_APPLY)
        out(SUMMARY % ("-", "-"))
        return 2
    if a.apply and not (a.switch and switch_ok(a.switch)):
        out(REFUSED_SWITCH % (a.switch or "(none)"))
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
    bad, con = 0, None
    try:
        if a.apply and a.db and tickets:
            try:
                con = db.migrate(db.connect(a.db))
            except (sqlite3.Error, OSError) as e:
                out("NOT CHECKED: the ledger was not opened (%s)" % type(e).__name__)
                out(SUMMARY % (len(tickets), len(tickets)))
                return 2
            out("build_progress_tick writer=" + WRITER_NAME)
        for t in tickets:
            try:
                if results is None:
                    raise ValueError(why)
                ent = results.get(t)
                out("ticket %s %s" % (t, judge(ent)))
                got = decide(ent)
                if got["action"] != "stop":
                    continue
                since = window_start(ent)
                if ent["hour"] > MAX_HOUR:
                    raise ValueError("a stop needs a build hour of at most %d" % MAX_HOUR)
                tag = "ticket %s BUILD_STOPPED hour %s" % (t, ent["hour"])
                if con is None:
                    out("would write: " + tag)
                    continue
                res = red_marker.send_back(con, t, ent["hour"], got, since, int(clock()))
                if res["status"] == "rejected":
                    bad += 1
                    out("NOT CHECKED: ticket %s: the ledger refused BUILD_STOPPED (%s)" % (t, res.get("reason")))
                else:
                    out(("already written: " if res["status"] == "duplicate" else "written: ") + tag)
            except (ValueError, TypeError) as e:
                bad += 1
                out("ticket %s NOT CHECKED: %s" % (t, e))
            except sqlite3.Error as e:
                bad += 1
                out("ticket %s NOT CHECKED: the ledger failed (%s)" % (t, type(e).__name__))
    finally:
        if con is not None:
            con.close()
    out(SUMMARY % (len(tickets), bad))
    return 2 if bad or rc else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("build_progress_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
