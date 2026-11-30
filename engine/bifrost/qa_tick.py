"""P3 (row 1818, plan C7f): the QA tick. One pass over the tickets at stage 3 (QA) that runs the five QA steps in order: start (qa_start, 1815), named tests (qa_named, 1813), reads (qa_reads, 1817),
order (qa_order, 1814), apply (qa_apply, 1816), and carries the done sets of start and apply in `state`. Pure, no clock, no GitHub, no ledger: the callbacks do every write. SHADOW first (plan O8):
unless live is exactly True no callback is called.

qa_tick(tickets, facts_of, live=False, steps=None, state=None) -> {"shadow", "state", "items", "started", "applied", "skipped", "not_checked"}
  tickets: {ticket: {"stage": int}}; only stage 3 is looked at (facts_of is not called for the others). facts_of(ticket) is called ONCE and gives {"start", "named", "reads", "order", "apply"}, each the facts
  dict that step's driver takes (see that module); a step whose facts are missing or not a dict is NOT CHECKED, never a default. None, or an error, makes all five not checked.
  steps: {"start": f(item), "named": f(ticket, lines), "reads": f(ticket, lines), "order": f(ticket, order), "apply": f(ticket, order, event)}, the callbacks of the five drivers. Live with any missing
  is refused (DriverError naming each). state: {"start_done": [(ticket, head)], "apply_done": [key]}, changed in place and returned; hand the same dict to the next tick.
  items: [{ticket, results: [{step, result, why}] x5}], result "ok" | "not checked" | "skipped". not_checked: [{ticket, step, why}] (facts, a step error, a callback that raised). skipped: [{ticket, step, why}].
  A step that is not checked skips the steps that need its output: order needs named and reads, apply needs order; the other tickets and the other steps still run. start has no dependant (a head with no run
  yet is order's "owed", not a pass). The tick starts no reader and clears no folder (Romanoff 30-11 Q1, Q2): the `start` callback gets the folder list in item["clear"]."""
from bifrost import qa_apply, qa_named, qa_order, qa_reads, qa_start

NC = "not checked"
STEPS = ("start", "named", "reads", "order", "apply")
NEEDS = {"order": ("named", "reads"), "apply": ("order",)}
DriverError = qa_order.DriverError


def _run(step, t, tk, f, live, cb, state):
    """-> (the step report, its not-checked entries of this ticket)."""
    one = [t]
    if step == "start":
        r = qa_start.drive_start({t: tk}, lambda _: f, live=live, start=cb, done=state["start_done"])
    elif step == "named":
        r = qa_named.drive_named(one, lambda _: f, live=live, write=cb)
    elif step == "reads":
        r = qa_reads.drive_reads(one, lambda _: f, live=live, write=cb)
    elif step == "order":
        r = qa_order.drive_order(one, lambda _: f, live=live, write=cb)
    else:
        r = qa_apply.drive_apply(one, lambda _: f, live=live, apply=cb, done=state["apply_done"])
    return r


def qa_tick(tickets, facts_of, live=False, steps=None, state=None):
    live = live is True
    steps = steps if isinstance(steps, dict) else {}
    if live:
        miss = [s for s in STEPS if not callable(steps.get(s))]
        if miss:
            raise DriverError("live needs a callback for each step, missing: " + ", ".join(miss))
    if state is None:
        state = {}
    state.setdefault("start_done", [])
    state.setdefault("apply_done", [])
    rep = {"shadow": not live, "state": state, "items": [], "started": [], "applied": [], "skipped": [], "not_checked": []}
    for t in sorted(tickets, key=str):
        tk = tickets[t]
        if not isinstance(tk, dict) or tk.get("stage") != qa_start.STAGE:
            continue
        try:
            facts = facts_of(t)
        except Exception as e:
            facts, why0 = None, "facts not read: %s" % str(e)[:80]
        else:
            why0 = "the facts were not gathered"
        res, bad = [], {}
        for s in STEPS:
            late = [n for n in NEEDS.get(s, ()) if n in bad]
            if late:
                why = "needs %s, which is not checked" % ", ".join(late)
                res.append({"step": s, "result": "skipped", "why": why})
                bad[s] = why
                rep["skipped"].append({"ticket": t, "step": s, "why": why})
                continue
            f = facts.get(s) if isinstance(facts, dict) else None
            if not isinstance(f, dict):
                why = why0 if not isinstance(facts, dict) else "the %s facts were not read" % s
                res.append({"step": s, "result": NC, "why": why})
                bad[s] = why
                rep["not_checked"].append({"ticket": t, "step": s, "why": why})
                continue
            r = _run(s, t, tk, f, live, steps.get(s), state)
            mine = [n["why"] for n in r["not_checked"] if n["ticket"] == t]
            if s == "start":
                state["start_done"] += [x for x in r["started"] if x not in state["start_done"]]
                rep["started"] += r["started"]
            elif s == "apply":
                state["apply_done"] = list(r["done"])
                rep["applied"] += r["applied"]
            if mine:
                res.append({"step": s, "result": NC, "why": mine[0]})
                bad[s] = mine[0]
                rep["not_checked"] += [{"ticket": t, "step": s, "why": w} for w in mine]
            else:
                res.append({"step": s, "result": "ok", "why": ""})
        rep["items"].append({"ticket": t, "results": res})
    return rep


def tick_line(report):
    nc = report["not_checked"]
    names = "; ".join("%s %s" % (n["ticket"], n["step"]) for n in nc)
    return "QA tick (%s): seen %d, started %d, applied %d, not checked %d%s" % (
        "shadow" if report["shadow"] else "live", len(report["items"]), len(report["started"]), len(report["applied"]), len(nc), (": " + names) if nc else "")
