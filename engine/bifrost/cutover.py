"""W9-3: the cutover. Every Active Sprint row becomes a TICKET_CREATED event at 0 Backlog in the new ledger (the 7 rows the old ledger had merged start at Backlog too, stage 0: ruled 28-11).
The WHOLE list is checked first and nothing is written if any row is bad. A dry run checks and counts only (an existing --db is opened read-only); `--apply` writes, and only into a ledger that is new
or holds only cutover events, and never twice for a ticket. One event per row, id = cutover + the row id. rows.json: [{"ticket": "1234", "title": "...", "old_merged": true|false}].
`--add` (needs --db) puts new rows into a LIVE ledger that already holds non-cutover events (seed-stage, back-to-backlog): it skips only the "not cutover events" refusal; a ticket that has any event is still refused. A hand step on the live ledger.
Row 2336 slice 6: the SQLite --db path (check, run, --add) is retired: --db is REFUSED (one line on stderr, exit 2, nothing opened); the SQLite text above is history.
Usage: python3 -m bifrost.cutover rows.json --kv [--ts N] [--expect N] [--apply]. Exit 0 = ok, 1 = rows refused or the created count is not --expect, 2 = nothing written (bad list, wrong count, bad ledger).
The count check (plan W9: count equals the rows) is run with --apply on an EMPTY scratch ledger; --apply on the live ledger is a hand step for the owner, never a test."""
import argparse
import json
import os
import sys

from . import regfile, kv_ledger

DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written"


def check(rows, expect=None):
    """PURE: the problems of the whole list (row 2336 slice 6: the SQLite ledger half, `con` and --add, is gone). Empty = fine."""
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
    return bad


def plan_kv(rows, kv_rows, expect=None):
    """PURE decision of --kv: the list is checked first (check(rows, expect)); each ticket is a move to KV stage 0 (from its row in kv_rows = {ticket: row dict}), already there, or NOT CHECKED (no KV row: this tool creates none).
    -> (bad lines or None, entries); entry = dict(ticket, kind 'move'|'same'|'nc', frm, to, msg)."""
    bad = check(rows, expect)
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


def _open_for_write(by):
    """Row 2361: --kv --apply opens the live KV with the Dum-E stage_sender (the one helper of the tools folder, tools/kv_write_open.py); None = NOT CHECKED printed, exit 2."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
    import kv_write_open
    return kv_write_open.open_for_write(by)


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
        kvl = (_open_for_write if n.apply else kv_ledger.cli_open)("cutover")      # row 2361: --apply moves stages: the Dum-E stage_sender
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
    if n.db:
        print(DB_RETIRED, file=sys.stderr)
        return 2
    print("NOT CHECKED: --kv is required (the SQLite --db path is retired, row 2336), nothing opened, nothing written", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
