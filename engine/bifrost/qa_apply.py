"""P3 (row 1816, plan C7d): the apply step of the QA driver, after qa_named (1813) and qa_order (1814). Pure, no clock, no GitHub, no ledger: the caller hands in the facts and the `apply` function (which runs tools/qa_submit.py --apply). SHADOW first (plan O8): nothing is applied unless live is exactly True.

drive_apply(tickets, facts_of, live=False, apply=None, done=()) -> {"shadow", "items": [{ticket, result, order, event, server_lines, stale, owed, why}], "applied": [ticket], "skipped": [ticket], "done": [key], "not_checked": [{ticket, why}]}
  facts_of(ticket) -> {"head", "need", "lines"} or None (not read: result "not checked", never an apply, never a pass). lines are the lines before they were filtered, `server` lines included.
  1. Every `server` line is kept out of the order (listed in server_lines); the order is built by qa_order.build_order from the other lines. The ledger never gets a server line (Romanoff 30-11, Q1).
  2. A newest `server` line of the current head that failed gives ONE event {type: QA_FAILED, ticket, head_sha}, made by qa_glue.verdict_event (the kind qa_submit already submits). A pass, a not checked line or a fail on another head gives none.
  3. apply(ticket, order, event) is called when the order is ready, or when there is a QA_FAILED event (a failure is final; the lines present go with it). A waiting order with no event is not applied, its owed checks are listed.
  4. The same ticket, head and lines (check and run id of each) with the same event are applied once: the key goes to "done", the caller hands "done" back next sweep; a new run of a check is a new key.
  Live with no apply function is refused (DriverError); an apply that raises is listed in not_checked and the other tickets are still applied.
LIMIT: qa_submit._apply (tools/qa_submit.py:57-82) submits only the order lines and then makes its OWN verdict from the ledger results, so a server fail (no server line in the ledger) never becomes QA_FAILED through it: `apply` must submit the QA_FAILED event itself (ledger.submit, role Dum-E, the same envelope as qa_submit.py:75-80). That is the live row's job. Whether the ledger accepts the event from this caller is NOT CHECKED here (no live apply was run).
LIMIT: a key is marked done only after apply returned without raising; whether the ledger took every line is the caller's report from qa_submit, not read here."""
from bifrost import qa_glue, qa_order

NC = "not checked"
DriverError = qa_order.DriverError


def split_lines(lines):
    """-> (lines without `server`, server lines). Raises ValueError "not checked" when lines is not a list of objects."""
    if not isinstance(lines, list) or not all(isinstance(x, dict) for x in lines):
        raise ValueError("not checked: lines must be a list of objects")
    return [x for x in lines if x.get("check") != "server"], [x for x in lines if x.get("check") == "server"]


def _key(ticket, head, order, event):
    parts = sorted("%s:%s" % (x.get("check"), x.get("run_id")) for x in order["lines"])
    return "%s|%s|%s|%s" % (ticket, head, ",".join(parts), event["type"] if event else "")


def drive_apply(tickets, facts_of, live=False, apply=None, done=()):
    live = live is True
    if live and not callable(apply):
        raise DriverError("live needs an apply function: apply(ticket, order, event)")
    seen = set(done)
    rep = {"shadow": not live, "items": [], "applied": [], "skipped": [], "done": list(done), "not_checked": []}

    def nc(t, why):
        rep["items"].append({"ticket": t, "result": NC, "order": None, "event": None, "server_lines": [], "stale": [], "owed": [], "why": why})
        rep["not_checked"].append({"ticket": t, "why": why})
    for t in tickets:
        try:
            f = facts_of(t)
        except Exception as e:
            nc(t, "facts not read: %s" % str(e)[:80])
            continue
        if not isinstance(f, dict) or not isinstance(f.get("head"), str) or not f["head"] or not isinstance(f.get("lines"), list) or not isinstance(f.get("need"), dict):
            nc(t, "no head, no lines list or no need was read")
            continue
        try:
            rest, server = split_lines(f["lines"])
            r = qa_order.build_order(t, f["head"], f["need"], rest)
        except ValueError as e:
            nc(t, str(e)[:120])
            continue
        event = qa_glue.verdict_event(f["need"], server, f["head"], t) if server else None
        if event is not None and event.get("type") != "QA_FAILED":
            event = None                                         # only a server fail is an event here; the other checks are qa_submit's to judge
        rep["items"].append({"ticket": t, "result": r["result"], "order": r["order"], "event": event, "server_lines": server, "stale": r["stale"], "owed": r["owed"], "why": ""})
        if not live or (r["result"] != "ready" and event is None):
            continue
        k = _key(t, f["head"], r["order"], event)
        if k in seen:
            rep["skipped"].append(t)
            continue
        try:
            apply(t, r["order"], event)
        except Exception as e:
            rep["not_checked"].append({"ticket": t, "why": "apply failed: %s" % str(e)[:80]})
            continue
        seen.add(k)
        rep["done"].append(k)
        rep["applied"].append(t)
    return rep
