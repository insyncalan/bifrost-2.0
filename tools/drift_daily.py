#!/usr/bin/env python3
"""W9-4g: the daily drift job. One run = one day: it opens the ledger, reads the board, calls drift.run_daily and prints ONE line.

    python3 tools/drift_daily.py --db LEDGER [--day YYYY-MM-DD] [--board-json FILE] [--closed-log closed-by-hand.jsonl] [--apply]

It is Dum-E's job (the ledger's one writer): run_daily writes only the OUTBOX (one BOARD_SET order per ticket, field and day, so a retry never doubles). Without --apply it runs on a COPY of the ledger and the file is not touched.
Closed by hand: the list is drift.closed_by_hand(): the ledger's ISSUE_CLOSED / ISSUE_REOPENED events decide (the last one of a ticket); the feed's closed-by-hand.jsonl (--closed-log) only speaks for a ticket the ledger has no such event for.
A --closed-log that cannot be read is NOT CHECKED: the line says closed_log=not_read and "not_checked: closed log", the run is a dry run even with --apply (nothing is ordered, because a hand-closed ticket the ledger does not know could get a board fix), exit 2. Board: --board-json (a list of project items, as shadow_daily reads it) or the live Dum-E read of shadow_daily (requester 'shadow'); no board = exit 2.
GitHub events are not read here (github=not checked): the feed (W9-4e) takes them in. Exit 0 = ran, 2 = NOT CHECKED (no ledger, no board, a failed read, a closed log that cannot be read).
LIMIT: the live board read and the cron are NOT CHECKED against the tower; the tests use fixtures."""
import argparse
import datetime
import os
import shutil
import sqlite3
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import db, drift  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))


def _count(diffs, kind):
    return sum(1 for d in diffs if d["kind"] == kind)


def line(day, out, closed_log, applied):      # closed_log: "none" (not asked), None (asked, not read) or the list of lines
    d = out["diffs"]
    return "drift %s board=%s fix=%d release_fix=%d board_only=%d closed_by_hand=%d orders=%d github=%s closed_log=%s not_checked=%d %s" % (
        day, out["board"].replace(" ", "_"), _count(d, "fix"), _count(d, "release_fix"), _count(d, "board_only"), _count(d, "closed_by_hand"), out["orders"], out["github"].replace(" ", "_"),
        "not_read" if closed_log is None else "ledger_only" if closed_log == "none" else "%d_lines" % len(closed_log), len(out["not_checked"]), "applied" if applied else "dry-run") + (" not_checked: closed log not read" if closed_log is None else "")


def main(argv=None, read_board=None, clock=None):
    ap = argparse.ArgumentParser(description="W9-4g: the daily drift job")
    ap.add_argument("--db", required=True)
    ap.add_argument("--day")
    ap.add_argument("--board-json")
    ap.add_argument("--closed-log")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    now = clock() if clock else datetime.datetime.now(DUBAI)
    day = a.day or now.strftime("%Y-%m-%d")
    if not os.path.isfile(a.db):
        print("drift %s not_checked (the ledger file is not there)" % day)
        return 2
    board = shadow_daily.board_from_items(shadow_daily.load_json(a.board_json)) if a.board_json else (read_board or shadow_daily.read_board_live)(now)
    if board is None:
        print("drift %s not_checked (the board could not be read)" % day)
        return 2
    closed = drift.read_closed_log(a.closed_log) if a.closed_log else "none"
    apply = a.apply and closed is not None      # no fallback list: write nothing
    with tempfile.TemporaryDirectory() as d:
        path = a.db
        if not apply:
            path = os.path.join(d, "copy.db")
            shutil.copyfile(a.db, path)
        try:
            con = db.migrate(db.connect(path))
            try:
                out = drift.run_daily(con, board, None, day, int(now.timestamp()), closed=None if closed == "none" else closed or [])
            finally:
                con.close()
        except sqlite3.Error as e:
            print("drift %s not_checked (the ledger could not be used: %s)" % (day, e))
            return 2
    print(line(day, out, closed, apply))
    return 2 if closed is None else 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("drift_daily", main, os.environ.get("BIFROST_HEARTBEATS")))
