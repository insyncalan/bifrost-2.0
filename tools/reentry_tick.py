#!/usr/bin/env python3
"""C12 (design v2.0, BUILD_STOPPED -> 1 Ready for Build): the DRY caller for the re-entry queue. It reads the stopped tickets from the ledger (red_marker.stopped_tickets), puts them
first in the Ready queue (pickup.reentry_queue: oldest stop first, no duplicates) and runs pickup.pickup_plan on that queue, each ticket on its own entry check. It prints the plan as JSON:
who enters, who is skipped and why. It WRITES NOTHING: there is no --apply, the ledger is opened read-only and copied to memory, no event is recorded, no branch is ordered (a re-pickup cuts a
fresh branch from main with a new clock; that is the pickup path, not this tool).

  python3 tools/reentry_tick.py --db ledger.sqlite [--queue q.json] [--facts f.json] [--lead Stark] [--have 0] [--limit 10]

--queue ["1388", ...] the Ready queue, top first. --facts {ticket: entry_check facts} (see bifrost.entry_check); a ticket without facts is skipped as "not checked". --have is the Build count of --lead.
Exit: 0 the plan was printed; 2 not checked: the ledger or an input could not be read."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import entry_check, pickup, red_marker  # noqa: E402


def _copy(path):
    """The ledger as an in-memory copy, opened read-only (a missing file is an error, never created)."""
    src = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve().as_posix(), uri=True)
    try:
        dst = sqlite3.connect(":memory:")
        src.backup(dst)
    finally:
        src.close()
    dst.row_factory = sqlite3.Row
    return dst


def _load(p):
    if not p:
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def plan(con, queue, facts, lead, have, limit):
    stopped = red_marker.stopped_tickets(con)
    if stopped == "not checked":
        raise ValueError("the stopped tickets could not be read from the ledger")
    q = pickup.reentry_queue(stopped, [str(t) for t in queue])

    def ok(t, _lead):
        f = (facts or {}).get(t)
        if not isinstance(f, dict):
            raise LookupError("no entry facts")
        return entry_check.entry_check(f)
    got = pickup.pickup_plan({lead: have}, [lead], q, limit, ok)
    return {"dry": True, "lead": lead, "stopped": [t for t, _ in stopped], "queue": q,
            "enter": [{"lead": l, "ticket": t, "re_entry": t in {s for s, _ in stopped}} for l, t in got["entries"]],
            "skipped": [{"ticket": t, "why": c or ["entry check failed"]} for t, c in got["skipped"]],
            "shortfall": [{"lead": l, "have": h, "short": s, "why": w} for l, h, s, w in got["shortfall"]]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--queue")
    ap.add_argument("--facts")
    ap.add_argument("--lead", default="lead")
    ap.add_argument("--have", type=int, default=0)
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args(argv)
    try:
        con = _copy(a.db)
        try:
            out = plan(con, _load(a.queue) or [], _load(a.facts), a.lead, a.have, a.limit)
        finally:
            con.close()
    except (OSError, ValueError, sqlite3.Error) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
