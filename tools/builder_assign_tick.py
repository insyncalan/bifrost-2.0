#!/usr/bin/env python3
"""Row 1913 (Bifrost G11): the thin caller of engine/bifrost/builder_assign.py. A stage-1 ticket that the pickup plan lists as picked gets a builder (the KV row field `builder`) and one notifier line.
It starts no build session, moves no stage and never writes `owner`. The tickets come from the pickup plan (tools/pickup_path.py run_kv, dry: kv_pickup_plan, the rows with action 'pick'); the rows from kv_ledger.KVLedger.rows().

  python3 tools/builder_assign_tick.py 1901 1902 --builders builders.json --head <full main sha> --quote "<pickup words and time>" [--queue q.json ...] [--apply]

--builders: a JSON list of names the tower lead keeps; a missing or unreadable file is NOT CHECKED. Dry is the DEFAULT: nothing is written, nothing is sent; one JSON report is printed.
--apply writes ONE guarded compare-and-set row write per ticket (`builder`, the revision read) through the KV guard, then one notifier line. --apply with no KV reachable, or with no notifier wired, is NOT CHECKED, exit 2, nothing written.
The notifier send path is not in this tool (engine/bifrost/notifier.py takes an injected sender): until the tower lead wires one, --apply is refused. Run with the tower python.
Exit: 0 the report was printed with nothing not checked; 2 anything NOT CHECKED (a row, the builder list, a write, a notifier line, the KV)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import board_extra, builder_assign, kv_ledger, notifier  # noqa: E402

NOT_WIRED = "NOT CHECKED: --apply needs a notifier (none is wired in this tool), nothing written"


def _builders(path):
    if not path:
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            got = json.load(fh)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, list) else None


def guarded_writer(kvl):
    """The one guarded row write: re-read the row, refuse if its revision moved or a builder is set, write `builder` only (all other fields as read)."""
    def write(item):
        got = kvl.get(item["ticket"])
        if got is None or got[1] != item["rev"] or builder_assign._set(got[0]) is not None:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read, nothing written" % item["ticket"])
        new = dict(got[0], builder=item["builder"])
        kvl._run(kvl.guard.write(kvl.b, str(item["ticket"]), new, by=kvl.by, cmd="builder-assign", mode="update", last=got[1], old=got[0],
                                 reason="builder assigned: %s" % item["builder"], log_path=kvl.log_path))
    return write


def picked_of(kvl, tickets, head, quote, a):
    import pickup_path
    out = pickup_path.run_kv(kvl, tickets, head, quote, {k: getattr(a, k, None) for k in pickup_path.INPUTS}, actor=a.actor, apply=False)
    return [r["ticket"] for r in out["rows"] if r.get("action") == "pick"], list(out.get("not_checked_reads") or [])


def main(argv=None, kvl=None, write=None, notify=None, picked=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tickets", nargs="+")
    ap.add_argument("--builders")
    ap.add_argument("--head")
    ap.add_argument("--quote")
    ap.add_argument("--actor", default="relay")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--outbox", help="--apply: the outbox-only file that gets ONE board Team order per assignment (row 1959); without it no order is queued")
    for k in ("queue", "claims", "deps", "files", "bodies", "ready_hash", "stamps", "adds", "on_main", "open_prs"):
        ap.add_argument("--" + k.replace("_", "-"), dest=k)
    a = ap.parse_args(argv)
    names = _builders(a.builders)
    own = kvl is None
    if a.apply and not callable(notify):
        print(NOT_WIRED)
        return 2
    try:
        if own:
            kvl = kv_ledger.open_live(by="builder-assign")
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    try:
        rows = kvl.rows()
        nc = list(kvl.failed_lines()) if callable(getattr(kvl, "failed_lines", None)) else []
        if picked is None:
            if not a.head or not (a.quote or "").strip():
                print("NOT CHECKED: --head and --quote are needed to read the pickup plan")
                return 2
            picked, more = picked_of(kvl, a.tickets, a.head, a.quote, a)
            nc += more
        revs = {}
        for t in picked:
            try:
                got = kvl.get(t)
            except kv_ledger.NotChecked as e:
                nc.append(str(e))
                continue
            if got:
                revs[str(t)] = got[1]
        live = a.apply
        team, ocon = None, None
        if live and a.outbox:
            import time
            ocon = notifier.open_outbox(a.outbox)
            team = lambda item: board_extra.queue_team(ocon, item["ticket"], item["builder"], int(time.time()))
        try:
            rep = builder_assign.assign(rows, picked, names, live=live, write=(write or guarded_writer(kvl)) if live else None, notify=notify, revs=revs, team=team)
        finally:
            if ocon is not None:
                ocon.close()
    except (OSError, ValueError, kv_ledger.NotChecked, builder_assign.DriverError) as e:
        print(str(e) if str(e).startswith("NOT CHECKED") else "NOT CHECKED: %s" % e)
        return 2
    finally:
        if own and kvl is not None:
            kvl.close()
    rep["not_checked"] = rep["not_checked"] + [{"ticket": "?", "why": x} for x in nc]
    print(json.dumps(rep, indent=1, sort_keys=True))
    return 2 if rep["not_checked"] else 0


if __name__ == "__main__":
    sys.exit(main())
