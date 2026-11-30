#!/usr/bin/env python3
"""C12 (design v2.0, BUILD_STOPPED -> 1 Ready for Build): the DRY caller for the re-entry queue. It puts the stopped tickets first in the Ready queue (pickup.reentry_queue: oldest stop first,
no duplicates) and runs pickup.pickup_plan on that queue, each ticket on its own entry check. It prints the plan as JSON: who enters, who is skipped and why. It WRITES NOTHING: there is no
--apply and no writer, no event is recorded, no branch is ordered, and there is NO second copy of the ledger (no sqlite, json or snapshot): the one ledger is the KV bucket ITEMS, read live
through kv_ledger.KVLedger (rows(), engine_stage()), read only (a re-pickup cuts a fresh branch from main with a new clock; that is the pickup path, not this tool).

  python3 tools/reentry_tick.py --kv --stopped s.json [--queue q.json] [--facts f.json] [--lead Stark] [--have 0] [--limit 10]

--queue ["1388", ...] the Ready queue, top first. --facts {ticket: entry_check facts} (see bifrost.entry_check); a ticket without facts is skipped as "not checked". --have is the Build count of --lead.
--stopped [["7", 2000], ...] the tickets whose last BUILD_STOPPED has no later passing entry check, with the stop time: the KV row has no event log, so this is an input, never read from a store here.
Without it the stopped tickets are NOT CHECKED (listed in "not_checked"), never an empty list. A ticket the KV holds at an engine stage other than 1 (Ready for Build), or not at all, is skipped.
Exit: 0 the plan was printed with nothing not checked; 2 not checked: the KV or an input could not be read, or a fact is NOT CHECKED."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import entry_check, kv_ledger, pickup  # noqa: E402

STOPPED_NC = "the stopped tickets (BUILD_STOPPED) are not in the KV row: pass --stopped"


def _load(p):
    if not p:
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def _stopped(raw):
    """[(ticket text, time)] from the --stopped input; ValueError when it is not that shape."""
    try:
        return [(str(t), int(ts)) for t, ts in raw]
    except (TypeError, ValueError):
        raise ValueError("--stopped must be a list of [ticket, time] pairs")


def plan(kvl, queue, facts, lead, have, limit, stopped=None):
    """The dry plan. kvl: a KVLedger (live, or over FakeKV in tests); only rows() / engine_stage() are called, nothing is put. stopped None = NOT CHECKED."""
    st = stopped or []
    q = pickup.reentry_queue(st, [str(t) for t in queue])
    rows = kvl.rows()
    not_ready = {}
    for t in q:
        try:
            es = kvl.engine_stage(t) if t in rows else (None, False)
        except kv_ledger.NotChecked as e:
            not_ready[t] = ["not checked: %s" % e]
            continue
        if es[0] != 1:
            not_ready[t] = ["not in Ready for Build in the KV (engine stage %s)" % (es[0],)]

    def ok(t, _lead):
        if t in not_ready:
            return {"result": "fail", "failing": [{"check": w} for w in not_ready[t]]}
        f = (facts or {}).get(t)
        if not isinstance(f, dict):
            raise LookupError("no entry facts")
        return entry_check.entry_check(f)
    got = pickup.pickup_plan({lead: have}, [lead], q, limit, ok)
    out = {"dry": True, "lead": lead, "stopped": [t for t, _ in st], "queue": q,
           "enter": [{"lead": l, "ticket": t, "re_entry": t in {s for s, _ in st}} for l, t in got["entries"]],
           "skipped": [{"ticket": t, "why": c or ["entry check failed"]} for t, c in got["skipped"]],
           "shortfall": [{"lead": l, "have": h, "short": s, "why": w} for l, h, s, w in got["shortfall"]],
           "not_checked": [] if stopped is not None else [STOPPED_NC]}
    return out


def run_kv(kvl, queue, facts=None, lead="lead", have=0, limit=10, stopped=None):
    """-> (exit code, plan). 2 when anything is not checked, else 0."""
    out = plan(kvl, queue, facts, lead, have, limit, stopped)
    return (2 if out["not_checked"] else 0), out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true", required=True, help="read the live KV (the one ledger), read only")
    ap.add_argument("--queue")
    ap.add_argument("--facts")
    ap.add_argument("--stopped")
    ap.add_argument("--lead", default="lead")
    ap.add_argument("--have", type=int, default=0)
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args(argv)
    kvl = None
    try:
        queue, facts, raw = _load(a.queue) or [], _load(a.facts), _load(a.stopped)
        stopped = None if raw is None else _stopped(raw)
        kvl = kv_ledger.open_live("reentry-tick")
        code, out = run_kv(kvl, queue, facts, a.lead, a.have, a.limit, stopped)
    except (OSError, ValueError, kv_ledger.NotChecked) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    finally:
        if kvl is not None:
            kvl.close()
    print(json.dumps(out, indent=1, sort_keys=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
