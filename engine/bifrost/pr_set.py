"""Row 2094: a PR event for a ticket whose ledger row has no `pr` sets it. Pure plan(row, event); the writer is built like merge_event.kv_writer (one compare-and-set write through kvl.guard.write).
event: {"name": "PR_OPENED" | "READY_FOR_QA", "ticket": text | None, "pr": int} (the collector event shape).
Keep the first: a row that has a different pr is refused with one line (changing a pr stays the `setpr` job). A pinned row, a missing row, a pr outside 1..99999999 and a name that is not a PR event are never written.
plan -> {"new": row | None, "changed": bool, "result": "set" | "unchanged" | "refused" | "not checked", "lines": [text]}"""
from . import kv_ledger

NAMES = ("PR_OPENED", "READY_FOR_QA")
MAX_PR = 99999999
TRIES = 5


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _no(result, why):
    return {"new": None, "changed": False, "result": result, "lines": ["pr not set: %s" % why]}


def plan(row, event, by="pr-set", now=None):
    """PURE. No clock, no read: `now` is the stamp of the fix_log entry (None when not given)."""
    ev = event if isinstance(event, dict) else {}
    t = ev.get("ticket")
    if not isinstance(t, str) or not t.strip():
        return _no("refused", "no ticket named")
    if ev.get("name") not in NAMES:
        return _no("refused", "the event is not a PR event")
    n = ev.get("pr")
    if not _int(n) or not 1 <= n <= MAX_PR:
        return _no("refused", "the PR number %r is not a whole number from 1 to %d" % (n, MAX_PR))
    if not isinstance(row, dict):
        return _no("not checked", "not checked: no row")
    if row.get("pin"):
        return _no("refused", "row pinned")
    have = row.get("pr")
    if have == n and _int(have):
        return {"new": None, "changed": False, "result": "unchanged", "lines": []}
    if have is not None:
        if _int(have):
            return {"new": None, "changed": False, "result": "refused", "lines": ["pr not set: ticket %s already has PR %s, event is PR %s" % (t.strip(), have, n)]}
        return _no("not checked", "not checked: the row pr %r is not a whole number" % (have,))
    log = list(row.get("fix_log") or [])
    log.append(dict(cmd="pr-set", by=by, ts=now, reason="PR %d opened: set pr" % n, old=dict(pr=None), new=dict(pr=n)))
    return {"new": dict(row, pr=n, fix_log=log[-10:]), "changed": True, "result": "set", "lines": []}


def _lost_race(err):
    """True for the store's stale-revision error (nothing was written)."""
    return "wrong last sequence" in str(err).lower() or "wronglast" in type(err).__name__.lower()


def kv_writer(kvl, by="pr-set", cmd="pr-set", now=None, tries=TRIES):
    """ONE compare-and-set write per try (kvl.guard.write, mode update, last = the revision just read, old = the row). A lost race is retried on a fresh read and a fresh plan, at most `tries` times, never an overwrite.
    Returns {"applied": bool, "rev", "lines", "tries"}; a refusal is a line, not a raise. A ticket-less event reads no row."""
    def write(event):
        t = event.get("ticket") if isinstance(event, dict) else None
        if not isinstance(t, str) or not t.strip():
            return {"applied": False, "rev": None, "lines": plan(None, event)["lines"], "tries": 0}
        for i in range(1, tries + 1):
            try:
                got = kvl.get(t.strip())
            except kv_ledger.NotChecked as e:
                return {"applied": False, "rev": None, "lines": ["pr not set: %s" % e], "tries": i}
            row, rev = got if got else (None, None)
            p = plan(row, dict(event, ticket=t.strip()), by, now)
            if p["new"] is None:
                return {"applied": False, "rev": None, "lines": p["lines"], "tries": i}
            try:
                r = kvl._run(kvl.guard.write(kvl.b, t.strip(), p["new"], by=by, cmd=cmd, mode="update", last=rev, old=row, reason="PR %s opened: set pr" % event["pr"], log_path=kvl.log_path))
            except Exception as e:
                if _lost_race(e):
                    continue
                return {"applied": False, "rev": None, "lines": ["pr not set: the write failed: %s: %s" % (type(e).__name__, e)], "tries": i}
            return {"applied": True, "rev": r, "lines": [], "tries": i}
        return {"applied": False, "rev": None, "lines": ["pr not set: the row changed %d times while writing, not checked" % tries], "tries": tries}
    return write
