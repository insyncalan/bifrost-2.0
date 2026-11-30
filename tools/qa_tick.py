#!/usr/bin/env python3
"""C7: the caller of bifrost.qa_tick.qa_tick. It reads the tickets at stage 3 (QA) from the ledger and the facts of each from a json file (nothing is read from GitHub or the QA server), runs the
five QA steps (start, named, reads, order, apply) in one pass and prints the tick line and the report as json. Dry by default: the pass runs on a COPY of the ledger, the real file is not touched.
Only with --apply does the apply step write to the real ledger, through qa_submit.run (QA_CHECK_RESULT lines and the verdict) and, for a server fail, one QA_FAILED event. The start, named, reads and order
steps never write: the start commands that are due and the lines/orders made are only listed in the output (starting the QA server is not done here).

  python3 tools/qa_tick.py --db ledger.sqlite --facts facts.json [--apply]
--facts: {"<ticket>": {"start": {...}, "named": {...}, "reads": {...}, "order": {...}, "apply": {...}}}, each the facts dict of that driver (see engine/bifrost/qa_tick.py); a missing one is NOT CHECKED.
Exit: 0 done (or nothing to do), 1 the ledger refused a line or event, 2 bad input (facts or ledger unreadable)."""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import qa_submit  # noqa: E402
from bifrost import db, ledger, qa_tick  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402

STEPS = qa_tick.STEPS


def _tickets(path):
    """{ticket: {stage: int}} of every ticket at state 3 (QA), read from the ledger file read-only."""
    con = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve(), uri=True)
    try:
        rows = con.execute("SELECT ticket, state FROM ticket_state").fetchall()
    finally:
        con.close()
    out = {}
    for t, s in rows:
        if json.loads(s).get("state") == "3":
            out[t] = {"stage": 3}
    return out


def _tick(path, tickets, facts, live, now):
    """One qa_tick pass; with live the apply step writes to `path`, the other steps only record what they would do."""
    plan = {s: [] for s in STEPS}
    refused = []

    def rec(step):
        return lambda *a: plan[step].append(a[-1] if step == "start" else {"ticket": a[0], "data": a[1] if step != "apply" else a[1]})

    def apply(ticket, order, event):
        got = qa_submit.run(path, order, apply=True, now=now)
        refused.extend(got["refused"])
        plan["apply"].append({"ticket": ticket, "submitted": got["submitted"], "duplicates": got["duplicates"], "verdict": got["verdict"], "event": event})
        if event and event.get("type") == "QA_FAILED":
            con = db.migrate(db.connect(path))
            try:
                head = event["head_sha"]
                sub = ledger.submit(con, {"ticket": ticket, "source": "qa_tick", "source_id": "QA_FAILED:%s:server" % head[:8], "event": {"type": "QA_FAILED", "head": head},
                                          "actor": qa_submit.ACTOR, "role": qa_submit.ROLE, "ts": now + len(order["lines"]) + 2}, now=now)
            finally:
                con.close()
            if sub["status"] == "rejected":
                refused.append({"line": event, "reason": sub.get("reason")})

    steps = {s: rec(s) for s in STEPS}
    steps["apply"] = apply
    rep = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=live, steps=steps)
    rep["plan"] = plan
    rep["refused"] = refused
    return rep


def run(path, facts, apply=False, now=None):
    now = int(time.time()) if now is None else now
    if not isinstance(facts, dict) or not all(isinstance(v, dict) for v in facts.values()):
        raise ValueError("not checked: the facts file must be an object of ticket -> facts (an object)")
    tickets = _tickets(path)
    if apply:
        rep = _tick(path, tickets, facts, True, now)
    else:
        shadow = qa_tick.qa_tick(tickets, lambda t: facts.get(t), live=False)
        with tempfile.TemporaryDirectory() as d:
            copy = os.path.join(d, "copy.db")
            shutil.copyfile(path, copy)
            rep = _tick(copy, tickets, facts, True, now)             # a would-do preview on the copy
        rep["shadow"], rep["state"] = True, shadow["state"]
        rep["would"] = qa_tick.tick_line({**rep, "shadow": False})
    rep["line"] = qa_tick.tick_line(rep if apply else shadow)
    rep["applied"] = bool(apply)
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--facts", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    try:
        facts = json.loads(Path(a.facts).read_text())
        out = run(a.db, facts, apply=a.apply)
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict, qa_tick.DriverError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    print(out["line"])
    print(json.dumps(out, indent=1, sort_keys=True, default=str))
    return 1 if out["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
