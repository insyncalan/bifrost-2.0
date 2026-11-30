#!/usr/bin/env python3
"""C7: the caller of bifrost.qa_tick.qa_tick, on the one ledger, the NATS KV (KVLedger, Alan 30-11 00:00: never a second ledger copy: no sqlite, json or snapshot copy). It reads the tickets at engine
stage 3 (QA) from the KV (kvl.engine_stages()) and the facts of each from a json file (nothing is read from GitHub or the QA server), runs the five QA steps (start, named, reads, order, apply) in one pass
and prints the tick line and the report as json. Dry by default and always plan only: the steps run with RECORDING callbacks (they only list what they would do; the KV is never written, so the dry mode
needs no copy of anything). --apply is NOT CHECKED: the apply step submits QA_CHECK_RESULT events and the KV row holds no event log (the same as qa_submit --kv), so nothing can be written; exit 2, zero puts.

  python3 tools/qa_tick.py --kv --facts facts.json [--apply]       (opens kv_ledger.cli_open('qa-tick'); a KV that cannot be reached prints its one NOT CHECKED line, exit 2)
--facts: {"<ticket>": {"start": {...}, "named": {...}, "reads": {...}, "order": {...}, "apply": {...}}}, each the facts dict of that driver (see engine/bifrost/qa_tick.py); a missing one is NOT CHECKED.
Exit: 0 done (or nothing to do), 2 any NOT CHECKED (bad facts, --apply, no live KV, a failed-read key, a row outside the stage rules, missing facts for a ticket)."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, qa_tick  # noqa: E402

STEPS = qa_tick.STEPS
KV_LINE = "NOT CHECKED: the KV ledger holds no events (no QA_CHECK_RESULT per head): the apply step has nothing to write to, nothing written"


def _tickets(rows):
    """PURE. ({ticket: {stage: 3}} of every ticket at engine stage 3 (QA), [NOT CHECKED line per row whose stage is outside 0..8 or whose (stage, sub_state) is outside the rules]) over {ticket: KV row dict}.
    Per row via kv_ledger.row_engine_stage: a bad row never hides the others and is never silently dropped."""
    out, nc = {}, []
    for t in sorted(rows, key=lambda x: (len(str(x)), str(x))):
        try:
            st = kv_ledger.row_engine_stage(rows[t], t)[0]
        except kv_ledger.NotChecked as e:
            nc.append("NOT CHECKED: %s" % str(e).replace("NOT CHECKED: ", "", 1))
            continue
        if st is None:
            nc.append("NOT CHECKED: ticket %s: KV stage %r is not in 0..8" % (t, rows[t].get("stage") if isinstance(rows[t], dict) else None))
        elif st == 3:
            out[t] = {"stage": 3}
    return out, nc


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
    """I/O wrapper: the one read is kvl.rows(), then kv_run. Never writes the KV."""
    rows = kvl.rows()
    f = getattr(kvl, "failed_lines", None)
    return kv_run(rows, facts, apply, failed=list(f()) if callable(f) else [])


def kv_run(rows, facts, apply=False, failed=()):
    """PURE over rows = {ticket: KV row dict}. -> (exit code, report dict or None, lines). Without apply: the shadow tick plus the would-do plan. With apply: NOT CHECKED per ticket in QA, exit 2.
    failed = the NOT CHECKED lines of keys the read could not get. Any NOT CHECKED (failed read, bad row, missing facts, a step) is exit 2, as qa_submit and pickup_path; the report is still printed."""
    if not isinstance(facts, dict) or not all(isinstance(v, dict) for v in facts.values()):
        raise ValueError("not checked: the facts file must be an object of ticket -> facts (an object)")
    tickets, nc = _tickets(rows)
    nc = list(failed) + nc
    if apply:
        return 2, None, ["%s: %s" % (t, KV_LINE) for t in sorted(tickets)] + nc or ["nothing at stage 3 (QA): nothing to apply"]
    shadow = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=False)
    rep = _plan(tickets, facts)
    rep["shadow"], rep["state"] = True, shadow["state"]
    rep["would"] = qa_tick.tick_line({**rep, "shadow": False})
    rep["line"] = qa_tick.tick_line(shadow)
    rep["applied"] = False
    rep["not_checked"] = rep["not_checked"] + nc
    return (2 if rep["not_checked"] else 0), rep, []


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true", required=True, help="the ledger is the KV (the only ledger)")
    ap.add_argument("--facts", required=True)
    ap.add_argument("--apply", action="store_true", help="NOT CHECKED on the KV (no event log): exit 2, nothing written")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, None)
    if rc is not None:
        return rc
    try:
        facts = json.loads(Path(a.facts).read_text())
    except (OSError, ValueError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    kvl = kv_ledger.cli_open("qa-tick")
    if kvl is None:
        return 2
    try:
        code, rep, lines = run_kv(kvl, facts, apply=a.apply)
    except (ValueError, kv_ledger.NotChecked, qa_tick.DriverError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    finally:
        kvl.close()
    if rep is None:
        print("\n".join(lines))
        return code
    print(rep["line"])
    print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
