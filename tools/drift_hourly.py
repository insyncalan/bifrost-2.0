#!/usr/bin/env python3
"""C11: the hourly board=ledger check. One run = one check: it opens a COPY of the ledger (the file is never touched), reads the board, calls drift.run_hourly and prints ONE summary line plus one ALERT line per alert.

    python3 tools/drift_hourly.py --db LEDGER [--board-json FILE]

It orders nothing (the daily tools/drift_daily.py repairs). Alerts: the board differs from the ledger (Status or Release), a BOARD_SET order pending over an hour, a BOARD_ALERT (a stage with no board Status text). Exit 0 = checked, clean; 1 = checked, ALERT printed (loud); 2 = NOT CHECKED (no ledger, no board, a failed read).
Dum-E sends the alert (the line is what the cron mail shows). LIMIT: the live board read and the cron line are NOT CHECKED against the tower; the tests use fixtures."""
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


def main(argv=None, read_board=None, clock=None):
    ap = argparse.ArgumentParser(description="C11: the hourly board=ledger check")
    ap.add_argument("--db", required=True)
    ap.add_argument("--board-json")
    a = ap.parse_args(argv)
    now = int(clock()) if clock else int(datetime.datetime.now(DUBAI).timestamp())
    stamp = datetime.datetime.fromtimestamp(now, DUBAI).strftime("%Y-%m-%d %H:%M")
    if not os.path.isfile(a.db):
        print("drift_hourly %s not_checked (the ledger file is not there)" % stamp)
        return 2
    board = shadow_daily.board_from_items(shadow_daily.load_json(a.board_json)) if a.board_json else (read_board or shadow_daily.read_board_live)(datetime.datetime.fromtimestamp(now, DUBAI))
    if board is None:
        print("drift_hourly %s not_checked (the board could not be read)" % stamp)
        return 2
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "copy.db")
        shutil.copyfile(a.db, path)
        try:
            con = db.migrate(db.connect(path))
            try:
                out = drift.run_hourly(con, board, now)
            finally:
                con.close()
        except sqlite3.Error as e:
            print("drift_hourly %s not_checked (the ledger could not be used: %s)" % (stamp, e))
            return 2
    print("drift_hourly %s board=%s diffs=%d stale=%d alerts=%d not_checked=%d" % (stamp, out["board"].replace(" ", "_"), len(out["diffs"]), len(out["stale"]), len(out["alerts"]), len(out["not_checked"])))
    for al in out["alerts"]:
        print("ALERT to=%s %s" % (",".join(al["to"]), al["why"]))
    return 1 if out["alerts"] else 2 if out["board"] != "checked" else 0      # a board that was not checked is never exit 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("drift_hourly", main, os.environ.get("BIFROST_HEARTBEATS")))
