"""P1 (row 1802, plan R1 + C2): the Ready driver. Each sweep it looks at every ticket at stage 0 (Backlog) and stage 1 (Ready for Build), checks it is compliant and:
  - a ticket that fails (the ready lint, the board lint, the REVIEW stamp, or the live five-item hash differs from the stored one) gets ONE make-it-compliant job to its lead;
  - a compliant Backlog ticket is proposed for Ready (a move), a compliant Ready ticket gets nothing.
Pure decisions, no clock, no GitHub, no ledger read: the caller gathers the facts and hands in the writers. SHADOW first (plan O8): unless live is exactly True nothing is written; the report says what it would do.
A fact that was not gathered (no body, no verdict, no lead, a failing write) is NOT CHECKED, listed in the report, never a pass and never dropped.

tickets: {ticket: {"stage": int, "body": str|None, "lead": str|None, "lint": {"pass": bool, "codes": [..], "stamp": "current"|"stale"|"none"}|None, "stored_hash": str|None, "created": int}}
-> {"shadow", "writes", "jobs": [{ticket, lead, kind, reasons, codes}], "moves": [ticket], "held": [ticket], "later": [ticket], "not_checked": [{ticket, why}]}"""
from . import ready

SWEEP_SECONDS = 300          # plan P1 exit: a new Backlog ticket is Ready or held by a named lead within 5 minutes of a sweep
KIND = "make_it_compliant"
STAGES = (0, 1)
STAMPS = ("current", "stale", "none")


class DriverError(RuntimeError):
    pass


def check(t):
    """-> (reasons, codes, why_not): reasons = failing check names, codes = the ready lint codes, why_not = None or the fact that was not gathered (then nothing else is decided)."""
    body, v = t.get("body"), t.get("lint")
    if not isinstance(body, str):
        return [], [], "no ticket body given, the ready lint was not run"
    if not isinstance(v, dict) or not isinstance(v.get("pass"), bool) or v.get("stamp") not in STAMPS:
        return [], [], "no board lint verdict given (or it is malformed)"
    ok, _n, codes = ready.ready_lint(body)
    reasons = []
    if not ok:
        reasons.append("READY_LINT")
    if not v["pass"]:
        reasons.append("BOARD_LINT")
    if v["stamp"] != "current":
        reasons.append("STAMP_" + v["stamp"].upper())
    live, stored = ready.five_items_hash(body), t.get("stored_hash")
    if stored is None:
        if t.get("stage") == 1:
            reasons.append("HASH_NOT_STORED")        # no hashless Ready (W10-5)
    elif live != stored:
        reasons.append("HASH_DIFFERS")
    return reasons, codes, None


def drive(tickets, now, live=False, send=None, move=None, open_jobs=()):
    """One sweep at `now`. live must be exactly True to write: send(job) for each job, move(ticket) for each move; a live run with no writers is refused. open_jobs: tickets that already hold an unanswered job (no second one)."""
    if live is True and not (callable(send) and callable(move)):
        raise DriverError("live needs both writers (send, move)")
    rep = {"shadow": live is not True, "writes": 0, "jobs": [], "moves": [], "held": [], "later": [], "not_checked": []}
    for tk in sorted(tickets, key=str):
        t = tickets[tk]
        if not isinstance(t, dict) or t.get("stage") not in STAGES:
            continue
        created = t.get("created")
        if isinstance(created, (int, float)) and created > now:
            rep["later"].append(tk)                  # made after this sweep started: the next sweep takes it
            continue
        reasons, codes, why = check(t)
        if why:
            rep["not_checked"].append({"ticket": tk, "why": why})
        elif not reasons:
            if t["stage"] == 0:
                rep["moves"].append(tk)
        elif tk in open_jobs:
            rep["held"].append(tk)
        elif not (isinstance(t.get("lead"), str) and t["lead"].strip()):
            rep["not_checked"].append({"ticket": tk, "why": "no lead named, the job has nobody to go to"})
        else:
            rep["jobs"].append({"ticket": tk, "lead": t["lead"], "kind": KIND, "reasons": reasons, "codes": codes})
    if live is True:
        for job in list(rep["jobs"]):
            try:
                send(job)
                rep["writes"] += 1
            except Exception as e:               # a write that failed is not a done job
                rep["jobs"].remove(job)
                rep["not_checked"].append({"ticket": job["ticket"], "why": "the job was not sent: %s: %s" % (type(e).__name__, e)})
        for tk in list(rep["moves"]):
            try:
                move(tk)
                rep["writes"] += 1
            except Exception as e:
                rep["moves"].remove(tk)
                rep["not_checked"].append({"ticket": tk, "why": "the move was not made: %s: %s" % (type(e).__name__, e)})
    return rep
