"""entered_backfill: PURE dry planner (row 2133). plan(rows) -> (planned, not_checked) for the stage 0 rows of {ticket: row} that have no int `entered`.
planned = [{"ticket", "entered"}] with entered equal to the recorded int ts of the row, never a guess. A stage 0 row with no usable ts (missing, bool, negative, not an int) is one NOT CHECKED line and is not planned. Rows at another stage are ignored.
Writes nothing, reads nothing: no write path exists in this file (an apply is a later step, on the Head's word)."""


def _int_s(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def plan(rows):
    planned, not_checked = [], []
    for t, r in rows.items():
        if not isinstance(r, dict) or r.get("stage") != 0 or isinstance(r.get("stage"), bool) or _int_s(r.get("entered")):
            continue
        if _int_s(r.get("ts")):
            planned.append({"ticket": t, "entered": r["ts"]})
        else:
            not_checked.append("NOT CHECKED: ticket %s: no recorded entry time" % t)
    return planned, not_checked
