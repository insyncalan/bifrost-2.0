"""W9-3: the cutover. Every Active Sprint row becomes a TICKET_CREATED event at 0 Backlog in the new ledger (the 7 rows the old ledger had merged start at Backlog too, stage 0: ruled 28-11).
A dry run replays the rows into a scratch in-memory ledger and writes nothing to the real one; `--apply` writes. One event per row, id = cutover + the row id, so a run twice changes nothing.
rows.json: [{"ticket": "1234", "title": "...", "old_merged": true|false}]. Usage: python3 -m bifrost.cutover rows.json [--apply --db ledger.sqlite] (the time comes from --ts)."""
import argparse
import json
import sys

from . import db, ledger


def _envelope(row, ts):
    return {"ticket": str(row["ticket"]), "source": "cutover", "source_id": str(row["ticket"]), "actor": "cutover", "role": "Dum-E", "ts": ts,
            "event": {"type": "TICKET_CREATED", "title": row.get("title"), "old_merged": bool(row.get("old_merged"))}}


def run(con, rows, ts):
    """-> {"rows": n, "created": n, "duplicate": n, "refused": [(ticket, reason)], "old_merged": n, "stages": {stage: n}} for the ledger `con`."""
    out = {"rows": len(rows), "created": 0, "duplicate": 0, "refused": [], "old_merged": sum(1 for r in rows if r.get("old_merged")), "stages": {}}
    for r in rows:
        o = ledger.submit(con, _envelope(r, ts), ts) if isinstance(r, dict) and r.get("ticket") else {"status": "rejected", "reason": "the row has no ticket"}
        if o["status"] == "accepted":
            out["created"] += 1
        elif o["status"] == "duplicate":
            out["duplicate"] += 1
        else:
            out["refused"].append((str(r.get("ticket")) if isinstance(r, dict) else None, o["reason"]))
    for s, n in con.execute("SELECT stage, COUNT(*) FROM ticket_state GROUP BY stage"):
        out["stages"][s] = n
    return out


def dry_run(rows, ts):
    """The same run on a scratch ledger: the real one is not opened."""
    return run(db.migrate(db.connect()), rows, ts)


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("rows")
    a.add_argument("--apply", action="store_true")
    a.add_argument("--db")
    a.add_argument("--ts", type=int, required=True)
    n = a.parse_args(argv)
    rows = json.load(open(n.rows))
    if n.apply and not n.db:
        sys.exit("--apply needs --db")
    out = run(db.migrate(db.connect(n.db)), rows, n.ts) if n.apply else dry_run(rows, n.ts)
    print(json.dumps(dict(out, applied=n.apply), sort_keys=True))
    return 0 if not out["refused"] else 1


if __name__ == "__main__":
    sys.exit(main())
