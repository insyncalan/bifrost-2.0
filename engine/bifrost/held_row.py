"""held_row (defect 2149): the ONE reading of 'is this KV row held'. PURE: a row dict in, a verdict out.

reading(row) -> (state, why): state is 'held', 'free' or 'unreadable'.
  held: a hold that is a non-blank string not a false word (or any other truthy non-string), `stopped` not None, work == 'hold', or hold_why / hold_reason set.
  unreadable: a hold that is a blank string or a false word ('0', 'false', 'no', any case): not a lead name, not guessed (NOT CHECKED, the row is neither held nor moved).
  free: nothing set.
stopped_or_work_hold(row) is the part every tick shares (queue_tick and rework_tick keep their own reading of the hold field itself)."""

FALSE_WORDS = ("0", "false", "no")


def stopped_or_work_hold(row):
    return row.get("stopped") is not None or row.get("work") == "hold"


def _set(v):
    return bool(v.strip()) if isinstance(v, str) else bool(v)


def reading(row):
    hold = row.get("hold")
    if isinstance(hold, str) and hold:
        if not hold.strip() or hold.strip().lower() in FALSE_WORDS:
            return "unreadable", "hold %r is not a lead name" % hold
        return "held", "hold"
    if hold and not isinstance(hold, str):
        return "held", "hold"
    if stopped_or_work_hold(row):
        return "held", "stopped or work hold"
    if _set(row.get("hold_why")) or _set(row.get("hold_reason")):
        return "held", "hold_why or hold_reason"
    return "free", ""


def is_held(row):
    return reading(row)[0] == "held"
