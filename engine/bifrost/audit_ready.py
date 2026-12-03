"""Read-only audit: every READY_CHECK_PASSED event of the ledger that has no body_hash (missing, null or empty in its stored body), except one that a later ready event of the same ticket replaced with a hash.
  python3 -m bifrost.audit_ready --db ledger.sqlite      (from engine/)
The file is opened with mode=ro: nothing is written, not even a journal. One line per event (ALL of them, never a sample): ticket, source, writer, time, event id, stage now; then a count line.
--kv (stage from the KV ledger, kv_ledger.KVLedger; run_kv(kvl) is what the tests call): the CLI opens the live KV (kv_ledger.open_live; NOT CHECKED, exit 2, when it cannot be reached). The KV holds no event bodies, so every ticket is 'NOT CHECKED' (with its stage, 'provisional' where the KV gives it so), exit 2.
Exit 0 = none without a hash, 1 = some, 2 = bad usage or the db cannot be read (not checked). Standard library only."""
import argparse
import json
import os
import sqlite3
import sys

from . import kv_ledger, kv_pickup_plan as kv_plan, regfile


def _hash(body):
    try:
        h = json.loads(body).get("body_hash")
    except (ValueError, AttributeError):
        return None
    return h if isinstance(h, str) and h.strip() else None


def find(path):
    """-> [(ticket, source, writer, ts, time_dubai, event_id, stage_now)] of every hashless ready event, oldest ticket order."""
    fd = regfile.open_fd(path)      # open once: a FIFO, a symlink, a folder is refused before sqlite sees it; sqlite reads THIS file, not the path again (no size cap on a ledger)
    try:
        con = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
    except BaseException:
        os.close(fd)
        raise
    try:
        out, last_hashed = [], {}
        rows = con.execute("SELECT ticket, source, writer, ts, time_dubai, event_id, body, seq FROM event_log WHERE kind = 'READY_CHECK_PASSED' ORDER BY ticket, seq").fetchall()
        for ticket, source, writer, ts, dub, eid, body, seq in rows:
            if _hash(body):
                last_hashed[ticket] = seq
        for ticket, source, writer, ts, dub, eid, body, seq in rows:
            # a hashless event that a LATER ready event of the same ticket carries a hash for was replaced (the re-derive): it is no gap any more
            if not _hash(body) and seq > last_hashed.get(ticket, -1):
                r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (ticket,)).fetchone()
                out.append((ticket, source, writer, ts, dub, eid, r[0] if r else None))
        return out
    finally:
        con.close()
        os.close(fd)


KV_NC = "NOT CHECKED: the KV holds no event bodies"


def run_kv(kvl, tickets=None):
    """The one read is kvl.rows(); the decision is kv_decide."""
    rows = kvl.rows()
    lines, n, code = kv_decide(rows, tickets)
    f = getattr(kvl, "failed_lines", None)
    bad = list(f()) if callable(f) else []
    return lines[:-1] + bad + ["%d tickets NOT CHECKED" % (n + len(bad))], n + len(bad), 2


def kv_decide(rows, tickets=None):
    """PURE: rows = {ticket: KV row dict}. -> (lines, not checked count, exit code). No ready event can be read from the KV: each ticket is not checked, so the exit is 2 (also with no ticket read)."""
    lines = []
    for t in (sorted(rows, key=int) if tickets is None else [str(x) for x in tickets]):
        stage, prov, why = kv_plan.row_stage(rows.get(t))
        if stage is None:
            lines.append("%s no row in the KV: %s" % (t, KV_NC) if rows.get(t) is None else "%s %s: %s" % (t, why, KV_NC))
        else:
            lines.append("%s now at stage %s%s: %s" % (t, stage, " (provisional)" if prov else "", KV_NC))
    n = len(lines)
    if not lines:
        lines.append("no tickets read from the KV: %s" % KV_NC)
    lines.append("%d tickets NOT CHECKED" % n)
    return lines, n, 2


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="stage reads from the live KV ledger (the NATS bucket ITEMS, read only); NOT CHECKED, exit 2, when it cannot be reached")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        kvl = kv_ledger.cli_open("audit-ready")
        if kvl is None:
            return 2
        try:
            lines, _n, code = run_kv(kvl)
        finally:
            kvl.close()
        for ln in lines:
            print(ln)
        return code
    if not a.db:
        print("not checked: --db is required", file=sys.stderr)
        return 2
    if not os.path.isfile(a.db):
        print("not checked: --db %s is not a file" % a.db, file=sys.stderr)
        return 2
    try:
        rows = find(a.db)
    except (sqlite3.Error, OSError, ValueError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    for t, src, w, ts, dub, eid, st in rows:
        print("%s source %s writer %s ts %s (%s) event %s now at %s" % (t, src, w, ts, dub, eid, "stage %s" % st if st is not None else "no stage"))
    print("%d ready events without a body_hash" % len(rows))
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
