"""Read-only audit: every READY_CHECK_PASSED event of the ledger that has no body_hash (missing, null or empty in its stored body), except one that a later ready event of the same ticket replaced with a hash.
  python3 -m bifrost.audit_ready --db ledger.sqlite      (from engine/)
The file is opened with mode=ro: nothing is written, not even a journal. One line per event (ALL of them, never a sample): ticket, source, writer, time, event id, stage now; then a count line.
Exit 0 = none without a hash, 1 = some, 2 = bad usage or the db cannot be read (not checked). Standard library only."""
import argparse
import json
import os
import sqlite3
import sys


def _hash(body):
    try:
        h = json.loads(body).get("body_hash")
    except (ValueError, AttributeError):
        return None
    return h if isinstance(h, str) and h.strip() else None


def find(path):
    """-> [(ticket, source, writer, ts, time_dubai, event_id, stage_now)] of every hashless ready event, oldest ticket order."""
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if not os.path.isfile(a.db):
        print("not checked: --db %s is not a file" % a.db, file=sys.stderr)
        return 2
    try:
        rows = find(a.db)
    except sqlite3.Error as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    for t, src, w, ts, dub, eid, st in rows:
        print("%s source %s writer %s ts %s (%s) event %s now at %s" % (t, src, w, ts, dub, eid, "stage %s" % st if st is not None else "no stage"))
    print("%d ready events without a body_hash" % len(rows))
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
