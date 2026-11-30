"""P2 (row 1811, plan C6): the exit driver. Each sweep it takes every ticket at stage 2 (Build) that has a Ready for QA signal, runs exit_check on the facts the caller gathered for it
and builds the BUILD_EXIT_CHECKED event, pass or fail. A fail also gives the builder ONE job naming each failing check; a pass lets the ticket go to QA with no person.
Pure decisions, no clock, no GitHub, no ledger read: the caller gathers the facts (exit_check's keys; the per-head pre_ci fact is `pre_ci_note`) and hands in the writer. SHADOW first (plan O8):
unless live is exactly True nothing is written. A fact that was not gathered (facts_of gives None or a malformed head) or a failing write is NOT CHECKED, listed, never a pass.

tickets: {ticket: {"stage": int, "ready_for_qa": dict|None (the signal), "builder": str|None}}; facts_of(ticket) -> exit_check facts dict, or None (not gathered); done: {(ticket, head)} already checked.
write(item) with item {ticket, event, job|None} is called only when live is True.
-> {"shadow", "writes", "events": [{ticket, event}], "jobs": [{ticket, lead, kind, failing}], "checked": [(ticket, head)], "not_checked": [{ticket, why}]}"""
from . import exit_check

STAGE = 2
KIND = "exit_check_failed"


class DriverError(RuntimeError):
    pass


def pre_ci_note(head, result):
    """The value the caller hands in as the `pre_ci` fact: {head, result}. A head that is not a full sha is refused."""
    if not isinstance(head, str) or not exit_check.SHA.match(head):
        raise DriverError("the pre_ci note needs a full sha head")
    return {"head": head, "result": result}


def drive_exit(tickets, facts_of, live=False, write=None, done=()):
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "events": [], "jobs": [], "checked": [], "not_checked": []}
    seen, items = set(done), []
    for tk in sorted(tickets, key=str):
        t = tickets[tk]
        if not isinstance(t, dict) or t.get("stage") != STAGE or not t.get("ready_for_qa"):
            continue
        f = facts_of(tk)
        head = f.get("head") if isinstance(f, dict) else None
        if not isinstance(head, str) or not exit_check.SHA.match(head):
            rep["not_checked"].append({"ticket": tk, "why": "the facts were not gathered (or have no full sha head), the exit check was not run"})
            continue
        if (tk, head) in seen:
            continue                                                 # this head was checked already
        got = exit_check.exit_check(f)
        event, job = exit_check.build_event(got), None
        if got["result"] == "fail":
            lead = t.get("builder")
            if isinstance(lead, str) and lead.strip():
                job = {"ticket": tk, "lead": lead, "kind": KIND, "failing": got["failing"]}
            else:
                rep["not_checked"].append({"ticket": tk, "why": "no builder named, the job has nobody to go to"})
        seen.add((tk, head))
        items.append({"ticket": tk, "event": event, "job": job, "head": head})
    for it in items:
        if live is True:
            try:
                write({"ticket": it["ticket"], "event": it["event"], "job": it["job"]})
                rep["writes"] += 1
            except Exception as e:                   # a write that failed is not a done check: the next sweep takes the head again
                rep["not_checked"].append({"ticket": it["ticket"], "why": "the event was not written: %s: %s" % (type(e).__name__, e)})
                continue
        rep["events"].append({"ticket": it["ticket"], "event": it["event"]})
        if it["job"]:
            rep["jobs"].append(it["job"])
        rep["checked"].append((it["ticket"], it["head"]))
    return rep
