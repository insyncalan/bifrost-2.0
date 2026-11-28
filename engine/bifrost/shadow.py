"""W9-2: the Keeper shadow, the one allowed shadow. Each day the engine's side and the old Keeper's side are compared on four things: the stage of every ticket, its release, the events by id,
and the board writes each side made (the engine's are only WOULD-BE writes: it writes nothing to the board in shadow). A difference is EXPLAINED when the caller lists it with a reason
(a ruled difference, not a guess) and UNEXPLAINED otherwise. A day is clean when it has no unexplained difference; a side that could not be read (None) makes the day NOT CHECKED. One unexplained or
not-checked day restarts the count; the shadow is done after N = 7 clean days in a row (clean = explained differences only) that contained the 4 drills: release cut, force-push, revert, hand merge
(a drill that no real day produced is STAGED and marked so). Pure: no clock, no GitHub, no write; the caller keeps the list of day results. NOT CHECKED: the written W9-2 shadow spec was not on this box; the boxes here follow the summary of it (daily compare, explained or not, N = 7, 4 drills).
A side is {"tickets": {ticket: {"stage": "...", "release": "..."|None}}, "events": [ids], "writes": [{"ticket", "field", "value"}]}."""
from . import drift

N_DAYS = 7
DRILLS = ("release_cut", "force_push", "revert", "hand_merge")


def engine_side(con, board, release=None, now=0):
    """The engine's side from the ledger: stage text of each ticket, event ids, and the would-be board writes (drift.compare against `board`). Reads only."""
    status = drift.ledger_status(con)
    rel = release or {}
    return {"tickets": {t: {"stage": s, "release": rel.get(t)} for t, s in status.items()},
            "events": [r[0] for r in con.execute("SELECT event_id FROM event_log ORDER BY event_id")],
            "writes": [{"ticket": d["ticket"], "field": "status", "value": d["ledger"]} for d in drift.compare(status, board) if d["kind"] == "fix"]}


def _valid(side):
    return isinstance(side, dict) and isinstance(side.get("tickets"), dict) and isinstance(side.get("events"), list) and isinstance(side.get("writes"), list)


def compare_day(day, engine, keeper, explained=None):
    """-> {"day", "status": "clean"|"unexplained"|"not_checked", "diffs": [{"kind","key","engine","keeper","explained":reason|None}]}. explained: {(kind, key): reason}."""
    if not (_valid(engine) and _valid(keeper)):
        return {"day": day, "status": "not_checked", "diffs": []}
    ex, out = explained or {}, []

    def add(kind, key, e, k):
        out.append({"kind": kind, "key": key, "engine": e, "keeper": k, "explained": ex.get((kind, key))})
    et, kt = engine["tickets"], keeper["tickets"]
    for t in sorted(set(et) | set(kt)):
        a, b = et.get(t), kt.get(t)
        for f in ("stage", "release"):
            va, vb = (a or {}).get(f) if isinstance(a, dict) else None, (b or {}).get(f) if isinstance(b, dict) else None
            if va != vb or (a is None) != (b is None):
                add(f, t, va, vb)
    for i in sorted(set(engine["events"]) ^ set(keeper["events"])):
        add("event", i, i in engine["events"], i in keeper["events"])
    w = lambda side: {(x.get("ticket"), x.get("field"), str(x.get("value"))) for x in side["writes"] if isinstance(x, dict)}
    for x in sorted(w(engine) ^ w(keeper), key=str):
        add("write", "/".join(map(str, x)), x in w(engine), x in w(keeper))
    return {"day": day, "status": "unexplained" if any(d["explained"] is None for d in out) else "clean", "diffs": out}


def streak(results):
    """Clean days in a row at the end of `results` (day results in date order). An unexplained or not-checked day restarts the count at 0."""
    n = 0
    for r in results:
        n = n + 1 if r["status"] == "clean" else 0
    return n


def status(results, drills=(), n_days=N_DAYS):
    """-> {"streak", "needed", "drills_missing": [...], "staged": [...], "done": bool}. drills: [{"name", "staged": bool, "day"}] seen on the days of the current streak."""
    s = streak(results)
    days = {r["day"] for r in results[len(results) - s:]} if s else set()
    seen = {d["name"]: d for d in drills if isinstance(d, dict) and d.get("day") in days}
    missing = [d for d in DRILLS if d not in seen]
    return {"streak": s, "needed": n_days, "drills_missing": missing, "staged": sorted(d for d, v in seen.items() if v.get("staged")), "done": s >= n_days and not missing}
