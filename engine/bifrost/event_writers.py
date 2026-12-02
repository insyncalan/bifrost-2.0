"""Row 1958 (G11, follow-up of 1795): the writer of the two machine events that had none. Each event is written once, through ledger.submit (the existing event path and guard), no new event type.
BUILD_ROUND_LIMIT_HIT (a counter): a ticket at Build whose failed rounds reach ROUND_LIMIT. A round is a BUILD_EXIT_CHECKED with result fail or a QA_FAILED (the transition rows T12 and T16, effect round 1).
  ROUND_LIMIT = 3 is the design's "at most 3 rounds, still failing after 3 -> escalate to Jarvis and Wanda" (docs/design-v2.0.md:86 and :261); this row changes no limit. The escalation is the T09 effect; nothing is sent here.
QA_TIMEOUT (a clock): a ticket at QA whose wait since its latest BUILD_EXIT_CHECKED (the stage 3 clock of rules sweep.json) reaches the hour of the stage 3 rung whose fail event is QA_TIMEOUT (3 h today, read from sweep.json, never repeated here).
Once only: the event time is derived from the ledger (the last counted round, or the clock start plus the timeout), so the same event id and content come back as "duplicate"; and after QA_TIMEOUT the ticket has left stage 3 (T40).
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


def failed_rounds(con, ticket):
    """-> (count, ts of the last one): the ticket's BUILD_EXIT_CHECKED with result fail and its QA_FAILED, from the ledger."""
    rows = con.execute("SELECT ts FROM event_log WHERE ticket = ? AND ((kind = 'BUILD_EXIT_CHECKED' AND result = 'fail') OR kind = 'QA_FAILED') ORDER BY seq", (str(ticket),)).fetchall()
    return len(rows), (rows[-1]["ts"] if rows else None)


def qa_timeout_hours(sweep=None):
    """The hour of the stage 3 rung that fails with QA_TIMEOUT (sweep.json), or None."""
    sweep = sweep if sweep is not None else sweep_runner.load()
    hs = [r["hour"] for r in sweep["rungs"] if r["stage"] == 3 and isinstance(r["hour"], int) and ((r.get("action") or {}).get("fail") or {}).get("event") == "QA_TIMEOUT"]
    return hs[0] if len(hs) == 1 else None


def round_limit(con, ticket, now, live=False, limit=ROUND_LIMIT):
    """-> the ticket when BUILD_ROUND_LIMIT_HIT is due (written when live), else None. Due: at Build (stage 2) with `limit` failed rounds or more."""
    t = str(ticket)
    if _stage(con, t) != "2":
        return None
    n, last = failed_rounds(con, t)
    if n < limit or last is None:
        return None
    if live:
        out = ledger.submit(con, _env(t, "round-limit:%s:%s" % (t, limit), {"type": "BUILD_ROUND_LIMIT_HIT", "rounds": n, "limit": limit}, last), now)
        if out["status"] != "accepted":
            return None            # "duplicate": already written; "rejected": the ledger said no, so nothing was written
    elif con.execute("SELECT 1 FROM event_log WHERE event_id = ?", ("event-writers:round-limit:%s:%s" % (t, limit),)).fetchone():
        return None
    return t


def qa_timeout(con, ticket, now, live=False, hours=None):
    """-> the ticket when QA_TIMEOUT is due (written when live), else None. Due: at QA (stage 3) and the wait since the latest BUILD_EXIT_CHECKED is `hours` or more."""
    t = str(ticket)
    hours = hours if hours is not None else qa_timeout_hours()
    if hours is None or _stage(con, t) != "3":
        return None
    r = con.execute("SELECT MAX(ts) AS ts FROM event_log WHERE ticket = ? AND kind = 'BUILD_EXIT_CHECKED'", (t,)).fetchone()
    start = r["ts"] if r else None
    if start is None or now - start < hours * HOUR:
        return None
    if live:
        out = ledger.submit(con, _env(t, "qa-timeout:%s:%s" % (t, start), {"type": "QA_TIMEOUT", "wait_s": hours * HOUR}, start + hours * HOUR), now)
        if out["status"] != "accepted":
            return None
    return t


def tick(con, now, live=False):
    """Every ticket of the ledger once. -> {"live", "round_limit": [tickets], "qa_timeout": [tickets]}: the tickets whose event was due (and written when live)."""
    rep = {"live": live is True, "round_limit": [], "qa_timeout": []}
    for r in con.execute("SELECT ticket FROM ticket_state ORDER BY ticket").fetchall():
        for key, fn in (("round_limit", round_limit), ("qa_timeout", qa_timeout)):
            got = fn(con, r["ticket"], now, live=live is True)
            if got is not None:
                rep[key].append(got)
    return rep
