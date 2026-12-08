#!/usr/bin/env python3
"""W3-3b: the daily ledger recompute. One run = one day: it opens the ledger READ-ONLY, calls ledger.recompute (replay every ticket's events, compare with ticket_state) and prints ONE line.

    python3 tools/ledger_recompute_daily.py --db LEDGER [--day YYYY-MM-DD]

Line: `recompute <day> tickets=N differences=N ok|ALERT`; with differences the first 5 follow (one per line) and "N more not shown" says how many were cut.
It writes NOTHING: no outbox order, no message, no ledger change (the file is opened mode=ro). The only clock is the injected one.
Exit 0 = ran (ok or ALERT), 2 = NOT CHECKED (no ledger, not a ledger, recompute raised): never a pass.
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('ledger-recompute-daily'); tower python) instead of --db, READ ONLY. The recompute REPLAYS the event log against ticket_state; the KV holds no event log (a row is the state, there is nothing to replay), so in --kv the recompute is NOT CHECKED and the line says so, exit 2: never ok, never ALERT. What the rows allow is one consistency check: every row's stage is an int in 0..8 and its (stage, sub_state) pair is inside the rules (kv_ledger.engine_stages_split); the rows outside are listed, and a stage 3..6 row with no sub_state is counted as provisional. A key whose read failed is NOT CHECKED too. --kv with --db is REFUSED (exit 2); a KV that cannot be reached: one line on stderr, exit 2, no fallback to --db.
--print-cron [--python P] [--checkout C] (row 2033): prints the one cron line (the job's `at` from heartbeat.JOBS, python, this tool; no argument, no --apply) and nothing else; it installs and writes nothing.
LIMIT: the live ledger path and the cron are not checked here; the tests use fixtures."""
import argparse
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import heartbeat, kv_ledger, ledger  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
CAP = 5


NO_LOG = "NOT CHECKED: the KV holds no event log to recompute from"


def kv_check(rows):
    """PURE. rows = {ticket: KV row dict} -> {"tickets": rows that are dicts, "outside": [NOT CHECKED line] for a stage outside 0..8 or a pair outside the rules, "provisional": [ticket] of stage 3..6 rows with no sub_state}. Reads only; the input is not changed."""
    _stages, outside = kv_ledger.engine_stages_split(rows)
    prov = sorted((t for t, r in rows.items() if isinstance(r, dict) and t not in outside and kv_ledger.engine_view(r)[1]), key=lambda x: (len(str(x)), str(x)))
    return {"tickets": sum(1 for r in rows.values() if isinstance(r, dict)), "outside": kv_ledger.outside_lines(outside), "provisional": prov}


def run_kv(kvl):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come back in out["failed"]. Writes nothing."""
    out = kv_check(kvl.rows())
    out["failed"] = kvl.failed_lines()
    return out


def kv_lines(day, out, failed):
    head = "recompute %s kv tickets=%d outside=%d provisional=%d failed_reads=%d %s (ledger.recompute replays event_log against ticket_state; the KV row has no event_log)" % (
        day, out["tickets"], len(out["outside"]), len(out["provisional"]), len(failed), NO_LOG)
    return [head] + failed + out["outside"]


def main_kv(day):
    kvl = kv_ledger.cli_open("ledger-recompute-daily")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print("\n".join(kv_lines(day, out, out["failed"])))
    return 2


def main(argv=None, clock=None):
    rc = heartbeat.print_cron_if_asked("ledger_recompute_daily", argv, CHECKOUT)      # row 2033
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description="W3-3b: the daily ledger recompute")
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; read only; the recompute is NOT CHECKED there; tower python only")
    ap.add_argument("--day")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if not a.kv and not a.db:
        ap.error("--db is required (or --kv)")
    day = a.day or (clock() if clock else datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d")
    if a.kv:
        return main_kv(day)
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
