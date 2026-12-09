"""W9-3: the cutover. Every Active Sprint row becomes a TICKET_CREATED event at 0 Backlog in the new ledger (the 7 rows the old ledger had merged start at Backlog too, stage 0: ruled 28-11).
The WHOLE list is checked first and nothing is written if any row is bad. A dry run checks and counts only (an existing --db is opened read-only); `--apply` writes, and only into a ledger that is new
or holds only cutover events, and never twice for a ticket. One event per row, id = cutover + the row id. rows.json: [{"ticket": "1234", "title": "...", "old_merged": true|false}].
`--add` (needs --db) puts new rows into a LIVE ledger that already holds non-cutover events (seed-stage, back-to-backlog): it skips only the "not cutover events" refusal; a ticket that has any event is still refused. A hand step on the live ledger.
Usage: python3 -m bifrost.cutover rows.json --ts N [--expect N] [--db ledger.sqlite [--add] [--apply]]. Exit 0 = ok, 1 = rows refused or the created count is not --expect, 2 = nothing written (bad list, wrong count, bad ledger).
The count check (plan W9: count equals the rows) is run with --apply on an EMPTY scratch ledger; --apply on the live ledger is a hand step for the owner, never a test."""
import argparse
import json
import os
import sqlite3
import sys

from . import regfile, db, kv_ledger, ledger


def _envelope(row, ts):
    return {"ticket": str(row["ticket"]).strip(), "source": "cutover", "source_id": str(row["ticket"]).strip(), "actor": "cutover", "role": "Dum-E", "ts": ts,
            "event": {"type": "TICKET_CREATED", "title": row.get("title"), "old_merged": bool(row.get("old_merged"))}}


def check(con, rows, expect=None, add=False):
    """-> the problems of the whole list against ledger `con` (read only). Empty = fine."""
    if not isinstance(rows, list) or not rows:
        return ["the list is empty or not a list"]
    bad, seen = [], set()
    for i, r in enumerate(rows):
        t = r.get("ticket") if isinstance(r, dict) else None
        if not isinstance(t, (str, int)) or isinstance(t, bool) or not str(t).strip():
            bad.append(f"row {i}: not an object with a ticket id")
        elif str(t).strip() in seen:
            bad.append(f"row {i}: ticket {str(t).strip()} is repeated")
        else:
            seen.add(str(t).strip())
    if expect is not None and len(rows) != expect:
        bad.append(f"the list has {len(rows)} rows, --expect says {expect}")
    if con is not None:
        have = {r[0] for r in con.execute("SELECT DISTINCT ticket FROM event_log")}
        bad += [f"ticket {t} already has events in the ledger" for t in sorted(seen & have)]
        other = con.execute("SELECT COUNT(*) FROM event_log WHERE source != 'cutover'").fetchone()[0]
        if other and not add:
            bad.append(f"the ledger holds {other} events that are not cutover events")
    return bad


def run(con, rows, ts):
    """Write the rows (the list was checked). -> {"rows", "created", "duplicate", "refused", "old_merged", "stages"}."""
    out = {"rows": len(rows), "created": 0, "duplicate": 0, "refused": [], "old_merged": sum(1 for r in rows if r.get("old_merged")), "stages": {}}
    for r in rows:
        o = ledger.submit(con, _envelope(r, ts), ts)
        if o["status"] == "accepted":
            out["created"] += 1
        elif o["status"] == "duplicate":
            out["duplicate"] += 1
        else:
            out["refused"].append((str(r["ticket"]), o["reason"]))
    for s, n in con.execute("SELECT stage, COUNT(*) FROM ticket_state GROUP BY stage"):
        out["stages"][s] = n
    return out


def plan_kv(rows, kv_rows, expect=None):
    """PURE decision of --kv: the list is checked first (check(None, ...)); each ticket is a move to KV stage 0 (from its row in kv_rows = {ticket: row dict}), already there, or NOT CHECKED (no KV row: this tool creates none).
    -> (bad lines or None, entries); entry = dict(ticket, kind 'move'|'same'|'nc', frm, to, msg)."""
    bad = check(None, rows, expect)
    if bad:
        return ["problem: %s" % b for b in bad], []
    entries = []
    for r in rows:
        t = str(r["ticket"]).strip()
        try:
            m = kv_ledger.plan_move(kv_rows.get(t), t, 0)
        except kv_ledger.NotChecked as e:
            entries.append(dict(ticket=t, kind="nc", frm=None, to=None, msg=str(e)))
            continue
        entries.append(dict(ticket=t, kind="move" if m["changed"] else "same", frm=m["frm"], to=m["to"], msg=""))
    return None, entries


def report_kv(entries, apply=False, failed=None):
    """PURE report of planned entries -> (exit code, lines). failed = {ticket: ('refused'|'nc', text)} for writes the I/O part could not do (they replace that ticket's move)."""
    failed = failed or {}
    lines, moved, same, nc, refused = [], 0, 0, 0, 0
    for e in entries:
        t = e["ticket"]
        if t in failed:
            kind, msg = failed[t]
            if kind == "refused":
                refused += 1
                lines.append("%s: REFUSED by the guard: %s (nothing written)" % (t, msg))
            else:
                nc += 1
                lines.append("NOT CHECKED: %s: the write failed: %s" % (t, msg))
        elif e["kind"] == "nc":
            nc += 1
            lines.append("NOT CHECKED: %s: %s, nothing written" % (t, e["msg"]))
        elif e["kind"] == "same":
            same += 1
            lines.append("%s already at KV stage %s: nothing to do" % (t, e["to"]))
        else:
            moved += 1
            lines.append("%s %s: KV stage %s -> %s" % ("applied" if apply else "would move", t, e["frm"], e["to"]))
    lines.append("NOT CHECKED: title and old_merged are events, not in the KV; no row is created by this tool")
    lines.append("%s: %d moved, %d already at 0, %d not checked, %d refused" % ("applied" if apply else "dry run", moved, same, nc, refused))
    return (1 if refused or nc else 0), lines


def run_kv(kvl, rows, ts=None, apply=False, expect=None):
    """--kv, thin I/O: read the rows, decide with plan_kv, write each move through KVLedger.move only when apply, report with report_kv. -> (exit code, lines)."""
    kv_rows = kvl.rows()
    bad, entries = plan_kv(rows, kv_rows, expect)
    if bad:
        return 2, bad
    failed = {}
    if apply:
        stopped = False
        for e in entries:
            if e["kind"] != "move":
                continue
            if stopped:      # row 2276: the queue was unreachable on an earlier ticket; this one was never tried, so it is NOT CHECKED and never reported applied
                failed[e["ticket"]] = ("nc", "not tried: the queue stopped the run, nothing written")
                continue
            try:
                got = kvl.get(e["ticket"])      # row 2191 AP4: the write is made on the revision of a read that still shows the row the plan was made on
                if got is None or got[0] != kv_rows.get(e["ticket"]):
                    raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % e["ticket"])
                kvl.move(e["ticket"], 0, "cutover", "cutover to 0 Backlog", apply=True, if_rev=got[1])
            except kv_ledger.QueueUnreachable as x:      # row 2276: one entry, the loop stops, no direct write
                failed[e["ticket"]] = ("nc", str(x))
                stopped = True
            except kv_ledger.NotChecked as x:
                failed[e["ticket"]] = ("nc", str(x))
            except Exception as x:
                guard_refusal = getattr(kvl.guard, "DirectWriteRefused", ())
                failed[e["ticket"]] = ("refused", str(x)) if guard_refusal and isinstance(x, guard_refusal) else ("nc", "%s: %s" % (type(x).__name__, x))
    return report_kv(entries, apply, failed)


def _read_only(fd):
    con = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
    con.row_factory = sqlite3.Row
    return con


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("rows")
    a.add_argument("--apply", action="store_true")
    a.add_argument("--add", action="store_true")
    a.add_argument("--db")
    a.add_argument("--ts", type=int)
    a.add_argument("--expect", type=int)
    a.add_argument("--kv", action="store_true", help="the stage move on the live KV ledger (the NATS bucket ITEMS; dry unless --apply); NOT CHECKED, exit 2, when it cannot be reached; no --db is opened")
    n = a.parse_args(argv)
    rc = kv_ledger.refuse_cli(n.kv, n.db)
    if rc is not None:
        return rc
    if n.kv:
        kvl = kv_ledger.cli_open("cutover")
        if kvl is None:
            return 2
        try:
            rows = regfile.read_json(n.rows)
        except (OSError, ValueError) as e:
            kvl.close()
            print(json.dumps({"applied": False, "problems": [f"rows file: {type(e).__name__}"]}))
            return 2
        try:
            code, lines = run_kv(kvl, rows, n.ts, apply=n.apply, expect=n.expect)
        finally:
            kvl.close()
        for ln in lines:
            print(ln, file=sys.stderr if code == 2 else sys.stdout)
        return code
    if n.ts is None:
        a.error("--ts is required without --kv")
    if n.apply and not n.db:
        sys.exit("--apply needs --db")
    if n.add and not n.db:
        sys.exit("--add needs --db")
    try:
        rows = regfile.read_json(n.rows)
    except (OSError, ValueError) as e:
        print(json.dumps({"applied": False, "problems": [f"rows file: {type(e).__name__}"]}))
        return 2
    exists = bool(n.db) and os.path.exists(n.db)
    fd = None
    try:
        if exists:
            fd = regfile.open_fd(n.db)      # opened once, no size cap: a FIFO, a symlink, a folder is refused; sqlite reads THIS file
        look = _read_only(fd) if exists else db.migrate(db.connect())
        problems = check(look, rows, n.expect, n.add)
        look.close()
    except (sqlite3.Error, OSError, ValueError) as e:
        problems = [f"ledger: {e}"]
    finally:
        if fd is not None:
            os.close(fd)
    if problems:
        print(json.dumps({"applied": False, "problems": problems}))
        return 2
    if not n.apply:
        out = run(db.migrate(db.connect()), rows, n.ts) if not exists else {"rows": len(rows), "created": 0, "checked_only": True}
        print(json.dumps(dict(out, applied=False), sort_keys=True))
        return 0
    out = run(db.migrate(db.connect(n.db)), rows, n.ts)
    print(json.dumps(dict(out, applied=True), sort_keys=True))
    return 0 if not out["refused"] and (n.expect is None or out["created"] == n.expect) else 1


if __name__ == "__main__":
    sys.exit(main())
