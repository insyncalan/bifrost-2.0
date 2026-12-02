"""Row 1958 (G11, follow-up of 1795): the writer of the two machine events that had none. Each event is written once, through ledger.submit (the existing event path and guard), no new event type.
BUILD_ROUND_LIMIT_HIT (a counter): a ticket at Build whose failed rounds reach ROUND_LIMIT. A round is a BUILD_EXIT_CHECKED with result fail or a QA_FAILED (the transition rows T12 and T16, effect round 1).
  ROUND_LIMIT = 3 is the design's "at most 3 rounds, still failing after 3 -> escalate to Jarvis and Wanda" (docs/design-v2.0.md:86 and :261); this row changes no limit. The escalation is the T09 effect; nothing is sent here.
QA_TIMEOUT (a clock): a ticket at QA whose wait since its latest BUILD_EXIT_CHECKED (the stage 3 clock of rules sweep.json) reaches the hour of the stage 3 rung whose fail event is QA_TIMEOUT (3 h today, read from sweep.json, never repeated here).
Once only (per build cycle for the round limit): the event time is derived from the ledger (the last counted round, or the clock start plus the timeout), so the same event id and content come back as "duplicate"; and after QA_TIMEOUT the ticket has left stage 3 (T40).
tick(con, now, live=False) is DRY by default: it lists what it would write and writes nothing; live=True writes. Nothing calls it on a schedule yet (a caller is a later row)."""
from . import ledger, sweep_runner

ROLE = "Engine"
ROUND_LIMIT = 3
HOUR = 3600
ROUND_KINDS = ("BUILD_EXIT_CHECKED", "QA_FAILED")


def _env(ticket, sid, event, ts):
    return {"ticket": ticket, "source": "event-writers", "source_id": sid, "event": event, "actor": "engine", "role": ROLE, "ts": ts}


def _stage(con, ticket):
    r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (str(ticket),)).fetchone()
    return None if r is None else str(r["stage"])


def cycle_start(con, ticket):
    """-> the seq of the event that started the ticket's current build cycle, or None: the latest event that moved it INTO Build (stage 2) from another stage, other than a QA_FAILED (that is a failed round of the same cycle).
    That is the entry check, a return from rework and a revert; BUILD_STOPPED ends a cycle (it leaves Build), so the next entry starts a new one (PM rule 02-12 15:48)."""
    start, prev = None, None
    for r in con.execute("SELECT seq, kind, stage FROM event_log WHERE ticket = ? ORDER BY seq", (str(ticket),)).fetchall():
        if str(r["stage"]) == "2" and prev is not None and prev != "2" and r["kind"] != "QA_FAILED":
            start = r["seq"]
        prev = str(r["stage"])
    return start


def failed_rounds(con, ticket):
    """-> (count, ts of the last one) of the CURRENT build cycle: BUILD_EXIT_CHECKED with result fail and QA_FAILED since cycle_start. (0, None) when there is no cycle."""
    start = cycle_start(con, ticket)
    if start is None:
        return 0, None
    rows = con.execute("SELECT ts FROM event_log WHERE ticket = ? AND seq > ? AND ((kind = 'BUILD_EXIT_CHECKED' AND result = 'fail') OR kind = 'QA_FAILED') ORDER BY seq", (str(ticket), start)).fetchall()
    return len(rows), (rows[-1]["ts"] if rows else None)


def _hour(h):
    return isinstance(h, int) and not isinstance(h, bool) and h > 0


def qa_timeout_hours(sweep=None):
    """The hour of the stage 3 rung that fails with QA_TIMEOUT (sweep.json), or None = NOT CHECKED (a file or rung that is not what it should be, an hour that is not a whole number above 0, no rung or more than one)."""
    try:
        sweep = sweep if sweep is not None else sweep_runner.load()
        rungs = sweep["rungs"]
        if not isinstance(rungs, list):
            return None
        hs = []
        for r in rungs:
            if not isinstance(r, dict) or r.get("stage") != 3:
                continue
            fail = (r.get("action") or {}).get("fail") if isinstance(r.get("action") or {}, dict) else None
            if isinstance(fail, dict) and fail.get("event") == "QA_TIMEOUT":
                hs.append(r.get("hour"))
    except (KeyError, TypeError, AttributeError, ValueError, OSError):
        return None
    return hs[0] if len(hs) == 1 and _hour(hs[0]) else None


def _written(con, sid):
    """True when the event id of this writer's source id is already in the ledger (checked before a submit, live or dry: a second submit is never made)"""
    return con.execute("SELECT 1 FROM event_log WHERE event_id = ?", ("event-writers:%s" % sid,)).fetchone() is not None


def round_limit(con, ticket, now, live=False, limit=ROUND_LIMIT):
    """-> the ticket when BUILD_ROUND_LIMIT_HIT is due (written when live), else None. Due: at Build (stage 2) with `limit` failed rounds or more, and not written before.
    The count is per build cycle (cycle_start); the event is once per cycle and limit (the cycle is in its id), so a later cycle can hit the limit again; its content holds no changing count."""
    t = str(ticket)
    if _stage(con, t) != "2":
        return None
    n, last = failed_rounds(con, t)
    sid = "round-limit:%s:c%s:%s" % (t, cycle_start(con, t), limit)
    if n < limit or last is None or _written(con, sid):
        return None
    if live:
        out = ledger.submit(con, _env(t, sid, {"type": "BUILD_ROUND_LIMIT_HIT", "limit": limit}, last), now)
        if out["status"] != "accepted":
            return None            # "duplicate": already written; "rejected": the ledger said no, so nothing was written
    return t


def qa_timeout(con, ticket, now, live=False, hours=None):
    """-> the ticket when QA_TIMEOUT is due (written when live), else None (also None = NOT CHECKED when the hours are not a whole number above 0). Due: at QA (stage 3) and the wait since the latest BUILD_EXIT_CHECKED is `hours` or more."""
    t = str(ticket)
    hours = hours if hours is not None else qa_timeout_hours()
    if not _hour(hours) or _stage(con, t) != "3":
        return None
    r = con.execute("SELECT MAX(ts) AS ts FROM event_log WHERE ticket = ? AND kind = 'BUILD_EXIT_CHECKED'", (t,)).fetchone()
    start = r["ts"] if r else None
    sid = "qa-timeout:%s:%s" % (t, start)
    if start is None or now - start < hours * HOUR or _written(con, sid):
        return None
    if live:
        out = ledger.submit(con, _env(t, sid, {"type": "QA_TIMEOUT", "wait_s": hours * HOUR}, start + hours * HOUR), now)
        if out["status"] != "accepted":
            return None
    return t


def tick(con, now, live=False):
    """Every ticket of the ledger once. -> {"live", "round_limit": [tickets], "qa_timeout": [tickets], "not_written": [{ticket, event, why}]}: the tickets whose event was due (and written when live); a ticket whose write raised is listed in not_written as NOT CHECKED and never stops the others."""
    rep = {"live": live is True, "round_limit": [], "qa_timeout": [], "not_written": []}
    for r in con.execute("SELECT ticket FROM ticket_state ORDER BY ticket").fetchall():
        for key, fn in (("round_limit", round_limit), ("qa_timeout", qa_timeout)):
            try:
                got = fn(con, r["ticket"], now, live=live is True)
            except Exception as e:           # one ticket that fails is NOT CHECKED and listed; the others still run
                rep["not_written"].append({"ticket": r["ticket"], "event": key, "why": "NOT CHECKED: %s: %s" % (type(e).__name__, str(e)[:200])})
                continue
            if got is not None:
                rep[key].append(got)
    return rep
