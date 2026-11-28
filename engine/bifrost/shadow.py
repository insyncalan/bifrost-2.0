"""W9-2: the Keeper shadow, the one allowed shadow. Each day the engine's side and the old Keeper's side are compared on four things: the stage of every ticket, its release, the number of GitHub events of the day (by COUNT, not by id: the sides' ids are not the same kind),
and the board writes each side made (the engine's are only WOULD-BE writes: it writes nothing to the board in shadow; a Keeper write with no value is compared by ticket and field, W9-2d). A difference is EXPLAINED when the caller lists it with a non-empty reason
(a ruled difference, not a guess: the table of reasons is written down BEFORE the run, and a new reason needs a dated line in comms first) and UNEXPLAINED otherwise. A day is clean when it has no unexplained difference; a side that could not be read (None) makes the day NOT CHECKED. One unexplained or
not-checked day restarts the count; the shadow is done after N = 7 clean days in a row (clean = explained differences only) that contained the 4 drills: release cut, force-push, revert, hand merge
(a drill that no real day produced is STAGED and marked so). RELEASE: the engine side takes it from the ledger's release events (drift.ledger_release: the tag of the last RELEASE_CHECK_PASSED / RELEASE_PUBLISHED event of a Released ticket, None before), the Keeper side is the board's Release field; a leading 'v' is dropped on both sides before the compare; a wrong board Release is an UNEXPLAINED difference. A side or an item that cannot be read
(None, a wrong type, a junk write, an event id that is not a string) makes the day NOT CHECKED, never clean and never an exception. Pure: no clock, no GitHub, no write; the caller keeps the list of day results. NOT CHECKED: the written W9-2 shadow spec was not on this box; the boxes here follow the summary of it (daily compare, explained or not, N = 7, 4 drills).
A side is {"tickets": {ticket: {"stage": "...", "release": "..."|None}}, "events": [id strings], "writes": [{"ticket": str, "field": str, "value": str|number|None}]}."""
import datetime

from . import drift

N_DAYS = 7
DRILLS = ("release_cut", "force_push", "revert", "hand_merge")


def engine_side(con, board, day=None):
    """The engine's side from the ledger: stage text of each ticket, event ids, and the would-be board writes (drift.compare against `board`). Reads only. board None (not read) -> None (not checked).
    day ('YYYY-MM-DD', Dubai): only the event ids whose event time (ts, the writer's) lies in that Dubai day (UTC+4), so they compare with ONE day of the Keeper's ids; without a day: the whole log. tickets and writes are never day-filtered.
    A day that is not a date string -> None (not checked)."""
    if not isinstance(board, dict):
        return None
    where, args = "", ()
    if day is not None:
        try:
            start = int(datetime.datetime.combine(datetime.date.fromisoformat(day), datetime.time(), datetime.timezone(datetime.timedelta(hours=4))).timestamp())
        except (ValueError, TypeError):
            return None
        where, args = " WHERE ts >= ? AND ts < ?", (start, start + 86400)
    status = drift.ledger_status(con)
    rel = drift.ledger_release(con, [])
    return {"tickets": {t: {"stage": s, "release": rel.get(t, {"unread": "no release tag"})} for t, s in status.items()},
            "events": [r[0] for r in con.execute("SELECT event_id FROM event_log" + where + " ORDER BY event_id", args)],
            "writes": [{"ticket": d["ticket"], "field": "status", "value": d["ledger"]} for d in drift.compare(status, board) if d["kind"] == "fix"]}


def _valid(side):
    """True only when EVERY item is readable: tickets {str: {"stage": str, "release": str|None}}, events [str], writes [{ticket str, field str, value str|int|float|bool|None}]."""
    if not (isinstance(side, dict) and isinstance(side.get("tickets"), dict) and isinstance(side.get("events"), list) and isinstance(side.get("writes"), list)):
        return False
    if not all(isinstance(t, str) and isinstance(v, dict) and isinstance(v.get("stage"), str) and "release" in v and (v["release"] is None or isinstance(v["release"], str))
               for t, v in side["tickets"].items()):
        return False
    if not all(isinstance(e, str) for e in side["events"]):
        return False
    return all(isinstance(w, dict) and isinstance(w.get("ticket"), str) and isinstance(w.get("field"), str) and isinstance(w.get("value"), (str, int, float, bool, type(None))) for w in side["writes"])


def compare_day(day, engine, keeper, explained=None):
    """-> {"day", "status": "clean"|"unexplained"|"not_checked", "diffs": [{"kind","key","engine","keeper","explained":reason|None}]}. explained: {(kind, key): reason}."""
    if not (_valid(engine) and _valid(keeper)):
        return {"day": day, "status": "not_checked", "diffs": []}
    ex, out = explained if isinstance(explained, dict) else {}, []

    def add(kind, key, e, k):
        why = ex.get((kind, key))
        out.append({"kind": kind, "key": key, "engine": e, "keeper": k, "explained": why if isinstance(why, str) and why.strip() else None})
    et, kt = engine["tickets"], keeper["tickets"]
    for t in sorted(set(et) | set(kt)):
        a, b = et.get(t), kt.get(t)
        va, vb = (a or {}).get("stage"), (b or {}).get("stage")
        if va != vb:
            add("stage", t, va, vb)
        ra, rb = drift.norm_release((a or {}).get("release")), drift.norm_release((b or {}).get("release"))
        if ra != rb:
            add("release", t, ra, rb)
    n = lambda side: sum(1 for i in side["events"] if i.startswith("github:"))      # events by COUNT per day (ruled 28-11): Keeper's raw ids never equal the engine's, which are made from the fact
    if n(engine) != n(keeper):
        add("event_count", "github", n(engine), n(keeper))
    # writes (W9-2d): a Keeper write with a value is compared by value; one with NO value (None: the old Keeper logs only which ticket it wrote) is compared BY TICKET and field:
    # the engine's would-be write of that (ticket, field) matches it whatever its value, and a no-value Keeper write with no engine write for that (ticket, field) is a difference.
    kn = {(x["ticket"], x["field"]) for x in keeper["writes"] if x["value"] is None}
    ew = {(x["ticket"], x["field"], str(x["value"])) for x in engine["writes"]}
    kw = {(x["ticket"], x["field"], str(x["value"])) for x in keeper["writes"] if x["value"] is not None}
    e_ticket = {(t, f) for t, f, _ in ew}
    for x in sorted(((t, f, v) for t, f, v in ew if (t, f) not in kn and (t, f, v) not in kw), key=str):
        add("write", "/".join(x), True, False)
    for x in sorted(kw - ew, key=str):
        add("write", "/".join(x), False, True)
    for t, f in sorted(kn - e_ticket):
        add("write", "%s/%s/(no value)" % (t, f), False, True)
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
