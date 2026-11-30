#!/usr/bin/env python3
"""C7: the caller of bifrost.qa_tick.qa_tick, on the one ledger, the NATS KV (KVLedger, Alan 30-11 00:00: never a second ledger copy: no sqlite, json or snapshot copy). It reads the tickets at engine
stage 3 (QA) from the KV (kvl.engine_stages()) and the facts of each from a json file (nothing is read from GitHub or the QA server), runs the five QA steps (start, named, reads, order, apply) in one pass
and prints the tick line and the report as json. Dry by default and always plan only: the steps run with RECORDING callbacks (they only list what they would do; the KV is never written, so the dry mode
needs no copy of anything). --apply is NOT CHECKED: the apply step submits QA_CHECK_RESULT events and the KV row holds no event log (the same as qa_submit --kv), so nothing can be written; exit 2, zero puts.

  python3 tools/qa_tick.py --kv --facts facts.json [--apply]       (the CLI has no live bucket: run_kv(kvl, facts) takes the KVLedger as a parameter; the CLI prints NOT_WIRED, exit 2)
--facts: {"<ticket>": {"start": {...}, "named": {...}, "reads": {...}, "order": {...}, "apply": {...}}}, each the facts dict of that driver (see engine/bifrost/qa_tick.py); a missing one is NOT CHECKED.
Exit: 0 done (or nothing to do), 2 not checked (bad facts, --apply, no live KV)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, qa_tick  # noqa: E402

STEPS = qa_tick.STEPS
KV_LINE = "NOT CHECKED: the KV ledger holds no events (no QA_CHECK_RESULT per head): the apply step has nothing to write to, nothing written"


def _tickets(kvl):
    """{ticket: {stage: 3}} of every ticket at engine stage 3 (QA), read from the live KV (kvl.engine_stages)."""
    return {t: {"stage": 3} for t, st in kvl.engine_stages().items() if st == 3}


def _plan(tickets, facts):
    """One qa_tick pass with recording callbacks only: nothing is written anywhere."""
    plan = {s: [] for s in STEPS}

    def rec(step):
        return lambda *a: plan[step].append(a[-1] if step == "start" else {"ticket": a[0], "data": a[1]})

    def apply(ticket, order, event):
        plan["apply"].append({"ticket": ticket, "order": order, "event": event, "verdict": None})

    steps = {s: rec(s) for s in STEPS}
    steps["apply"] = apply
    rep = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=True, steps=steps)
    rep["plan"] = plan
    rep["refused"] = []
    return rep


def run_kv(kvl, facts, apply=False):
    """-> (exit code, report dict or None, lines). Reads the KV (never writes it). Without apply: the shadow tick plus the would-do plan. With apply: NOT CHECKED per ticket in QA, exit 2."""
    if not isinstance(facts, dict) or not all(isinstance(v, dict) for v in facts.values()):
        raise ValueError("not checked: the facts file must be an object of ticket -> facts (an object)")
    tickets = _tickets(kvl)
    if apply:
        return 2, None, ["%s: %s" % (t, KV_LINE) for t in sorted(tickets)] or ["nothing at stage 3 (QA): nothing to apply"]
    shadow = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=False)
    rep = _plan(tickets, facts)
    rep["shadow"], rep["state"] = True, shadow["state"]
    rep["would"] = qa_tick.tick_line({**rep, "shadow": False})
    rep["line"] = qa_tick.tick_line(shadow)
    rep["applied"] = False
    return 0, rep, []


def main(argv=None, kvl=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true", required=True, help="the ledger is the KV (the only ledger)")
    ap.add_argument("--facts", required=True)
    ap.add_argument("--apply", action="store_true", help="NOT CHECKED on the KV (no event log): exit 2, nothing written")
    a = ap.parse_args(argv)
    if kvl is None:
        print(kv_ledger.NOT_WIRED, file=sys.stderr)
        return 2
    try:
        code, rep, lines = run_kv(kvl, json.loads(Path(a.facts).read_text()), apply=a.apply)
    except (OSError, ValueError, kv_ledger.NotChecked, qa_tick.DriverError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    if rep is None:
        print("\n".join(lines))
        return code
    print(rep["line"])
    print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
