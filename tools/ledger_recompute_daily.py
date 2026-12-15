#!/usr/bin/env python3
"""W3-3b, row 2336: the daily ledger check on the live KV. One run = one day: it opens the KV (bucket ITEMS) READ ONLY, checks each row's (stage, sub_state) pair against the rules and prints the NOT CHECKED line for the recompute.

    python3 tools/ledger_recompute_daily.py --kv [--day YYYY-MM-DD]

The SQLite path (--db, ledger.recompute over event_log) is RETIRED (row 2336): --db is refused with one named line, exit 2, nothing opened. --kv is the only store.
Line: `recompute <day> kv tickets=N outside=N provisional=N failed_reads=N NOT CHECKED: the KV holds no event log to recompute from (...)`; then the failed reads and the rows outside the rules. The recompute REPLAYS the event log against ticket_state; the KV holds no event log (a row is the state), so it is NOT CHECKED, exit 2, never a pass.
It writes NOTHING: no outbox order, no message, no ledger change. The only clock is the injected one.
--print-cron [--python P] [--checkout C] (row 2033): prints the one cron line (the job's `at` from heartbeat.JOBS, python, this tool; no argument, no --apply) and nothing else; it installs and writes nothing.
LIMIT: the live KV and the cron are not checked here; the tests use fakes."""
import argparse
import datetime
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import heartbeat, kv_ledger  # noqa: E402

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


DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing checked"


def main(argv=None, clock=None):
    rc = heartbeat.print_cron_if_asked("ledger_recompute_daily", argv, CHECKOUT)      # row 2033
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description="W3-3b: the daily ledger check on the live KV")
    ap.add_argument("--db", help="REFUSED: the SQLite path is retired (row 2336)")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS); read only; the recompute is NOT CHECKED there; tower python only")
    ap.add_argument("--day")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)      # --kv with --db: the shared refusal, as before
    if rc is not None:
        return rc
    if a.db is not None:
        print(DB_RETIRED, file=sys.stderr)
        return 2
    if not a.kv:
        ap.error("--kv is required (the live KV is the only store)")
    day = a.day or (clock() if clock else datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d")
    return main_kv(day)


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("ledger_recompute_daily", main, os.environ.get("BIFROST_HEARTBEATS")))
