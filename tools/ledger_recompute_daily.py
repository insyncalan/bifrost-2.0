#!/usr/bin/env python3
"""W3-3b: the daily ledger recompute. One run = one day: it opens the ledger READ-ONLY, calls ledger.recompute (replay every ticket's events, compare with ticket_state) and prints ONE line.

    python3 tools/ledger_recompute_daily.py --db LEDGER [--day YYYY-MM-DD]

Line: `recompute <day> tickets=N differences=N ok|ALERT`; with differences the first 5 follow (one per line) and "N more not shown" says how many were cut.
It writes NOTHING: no outbox order, no message, no ledger change (the file is opened mode=ro). The only clock is the injected one.
Exit 0 = ran (ok or ALERT), 2 = NOT CHECKED (no ledger, not a ledger, recompute raised): never a pass.
LIMIT: the live ledger path and the cron are not checked here; the tests use fixtures."""
import argparse
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import ledger  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CAP = 5


def main(argv=None, clock=None):
    ap = argparse.ArgumentParser(description="W3-3b: the daily ledger recompute")
    ap.add_argument("--db", required=True)
    ap.add_argument("--day")
    a = ap.parse_args(argv)
    day = a.day or (clock() if clock else datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d")
    con = shadow_daily.open_ledger(a.db)
    if con is None:
        print("recompute %s not_checked (the ledger is not there or not a ledger)" % day)
        return 2
    try:
        tickets = con.execute("SELECT COUNT(DISTINCT ticket) FROM event_log").fetchone()[0]
        diffs = ledger.recompute(con)
    except Exception as e:      # any failure is NOT CHECKED, never a pass
        print("recompute %s not_checked (%s: %s)" % (day, type(e).__name__, e))
        return 2
    finally:
        con.close()
    lines = ["recompute %s tickets=%d differences=%d %s" % (day, tickets, len(diffs), "ALERT" if diffs else "ok")]
    lines += ["  " + d for d in diffs[:CAP]]
    if len(diffs) > CAP:
        lines.append("  ... %d more not shown (first %d of %d)" % (len(diffs) - CAP, CAP, len(diffs)))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("ledger_recompute_daily", main, os.environ.get("BIFROST_HEARTBEATS")))
