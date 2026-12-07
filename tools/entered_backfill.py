"""entered_backfill: PURE dry planner (rows 2133, 2151). plan(rows) -> (planned, not_checked) for the stage 0 rows of {ticket: row} that have no int `entered`.
planned = [{"ticket", "entered"}] with entered equal to the recorded int ts of the row (above 0), never a guess. A stage 0 row is planned only when sweep_tick.tickets_from_rows reads it at stage 0 (the sweep's own rule, reused, not copied: stage_numbering 2, a whole-number stage, no sub_state rework); a stage 0 row the sweep refuses is that line, NOT CHECKED. A ticket key that is not all ASCII digits, and a row with no usable ts (missing, bool, not an int, 0 or less), are one NOT CHECKED line each and are not planned. Rows at another stage are ignored.
A rows value that is not a dict is one NOT CHECKED line, never an exception.
Writes nothing, reads nothing: no write path exists in this file (an apply is a later step, on the Head's word)."""
import sweep_tick


def _int_s(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _digits(t):
    return isinstance(t, str) and t.isascii() and t.isdigit()


def plan(rows):
    if not isinstance(rows, dict):
        return [], ["NOT CHECKED: rows is not an object (%s)" % type(rows).__name__]
    planned, not_checked = [], []
    for t, r in rows.items():
        if not isinstance(r, dict) or r.get("stage") != 0:
            continue
        if not _digits(t):
            not_checked.append("NOT CHECKED: ticket %r: the key is not all digits" % (t,))
            continue
        tk, notes = sweep_tick.tickets_from_rows({t: r})
        if notes:
            not_checked.extend(notes)
            continue
        if tk[t]["stage"] != 0 or _int_s(r.get("entered")):
            continue
        ts = r.get("ts")
        if _int_s(ts) and ts > 0:
            planned.append({"ticket": t, "entered": ts})
        else:
            not_checked.append("NOT CHECKED: ticket %s: no recorded entry time" % t)
    return planned, not_checked
