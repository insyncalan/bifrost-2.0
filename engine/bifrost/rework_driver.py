"""P4 (row 1820, plan C9): the Rework driver. Each sweep it takes every ticket at stage 4R whose work-state is active and reads the REWORK_SUBMITTED event the caller gathered (rework.submit).
A fail gives the ticket's build lead ONE job naming the failing step (the reasons of that event, nothing else); a pass gets no job and ONE request for MERGE_QUEUED (the C8 merge driver writes the label).
A held ticket (work hold) is not chased; a ticket that already holds an unanswered job gets no second one.
Pure decisions, no clock, no GitHub, no ledger read: the caller gathers the facts and hands in the writer. SHADOW first (plan O8): unless live is exactly True nothing is written.
A fact that was not gathered, a ticket with no lead, or a failing write is NOT CHECKED, listed, never a pass.

tickets: {ticket: {"stage": "4R", "work": "active"|"hold", "lead": str|None (the ticket's build lead)}}; rework_of(ticket) -> the REWORK_SUBMITTED event dict, or None (not gathered);
open_jobs: tickets that already hold an unanswered job. write(item) with item {ticket, job|None, queue|None} is called only when live is True.
-> {"shadow", "writes", "jobs": [{ticket, lead, kind, failing}], "queue": [{ticket, event}], "held": [ticket], "not_checked": [{ticket, why}]}"""
STAGE = "4R"
KIND = "rework_failed"
QUEUE_EVENT = "MERGE_QUEUED"


class DriverError(RuntimeError):
    pass


def drive_rework(tickets, rework_of, live=False, write=None, open_jobs=()):
    if live is True and not callable(write):
        raise DriverError("live needs a writer (write)")
    rep = {"shadow": live is not True, "writes": 0, "jobs": [], "queue": [], "held": [], "not_checked": []}
    items = []
    for tk in sorted(tickets, key=str):
        t = tickets[tk]
        if not isinstance(t, dict) or t.get("stage") != STAGE or t.get("work") != "active":
            continue                                         # not in Rework, or held (a held row is not chased)
        ev = rework_of(tk)
        res = ev.get("result") if isinstance(ev, dict) and ev.get("type") == "REWORK_SUBMITTED" else None
        if res not in ("pass", "fail"):
            rep["not_checked"].append({"ticket": tk, "why": "the rework result was not gathered, nothing was decided"})
        elif res == "pass":
            items.append({"ticket": tk, "job": None, "queue": {"ticket": tk, "event": QUEUE_EVENT}})
        elif tk in open_jobs:
            rep["held"].append(tk)                           # the lead already holds a job for this ticket
        elif not (isinstance(t.get("lead"), str) and t["lead"].strip()):
            rep["not_checked"].append({"ticket": tk, "why": "no lead named, the job has nobody to go to"})
        else:
            items.append({"ticket": tk, "queue": None,
                          "job": {"ticket": tk, "lead": t["lead"], "kind": KIND, "failing": list(ev.get("reasons") or [])}})
    for it in items:
        if live is True:
            try:
                write(dict(it))
                rep["writes"] += 1
            except Exception as e:                   # a write that failed is not a sent job: the next sweep takes the ticket again
                rep["not_checked"].append({"ticket": it["ticket"], "why": "the write failed: %s: %s" % (type(e).__name__, e)})
                continue
        if it["job"]:
            rep["jobs"].append(it["job"])
        if it["queue"]:
            rep["queue"].append(it["queue"])
    return rep
