"""W5-1, build progress (design v2.0, "Build progress"). One measure, by script: the count of named tests passing. No rise since the last log = "no movement".
The time of the last commit is never an input. Hour 0 is the baseline (0 is normal there). At +2 the movement is logged and nothing stops. At +4 no movement
= STOP the build (BUILD_STOPPED); moving but not done = keep it open. After +4 every 2 h window with no movement stops. No reassign, no 8-hour hard stop.
A return from QA (QA_FAILED) starts a new window: the caller passes the history from the QA fail, whose first entry is the count at that moment.
Pure functions: nothing here reads git, a clock or the ledger, and nothing is written (Dum-E writes the log line).
LIMIT: the caller runs the named tests and hands the results in; a result map that was not read is None and is "not checked", never "no movement"."""

STOP_HOURS = 4


def passing(named, results):
    """The count of named tests ("tests/<file>.py::<name>") whose result is "pass". Tests that are not named do not count. None when the results were not read."""
    if not isinstance(named, list) or not named or not isinstance(results, dict):
        return None
    return sum(1 for t in set(named) if results.get(t) == "pass")


def step(hour, history, count):
    """One sweep of a build. hour: whole hours since the clock started (the branch cut, or the QA fail). history: the counts logged in this window, oldest first.
    count: the count now. -> {"action": "baseline" | "keep" | "stop" | "not checked", "moved": bool | None, "count", "last"}. "stop" is BUILD_STOPPED."""
    if not isinstance(hour, int) or isinstance(hour, bool) or hour < 0:
        raise ValueError("hour must be whole hours, 0 or more")
    if count is None:
        return {"action": "not checked", "moved": None, "count": None, "last": history[-1] if history else None}
    last = history[-1] if history else None
    if hour == 0 or last is None:
        return {"action": "baseline", "moved": None, "count": count, "last": last}
    moved = count > last
    stop = hour >= STOP_HOURS and not moved
    return {"action": "stop" if stop else "keep", "moved": moved, "count": count, "last": last}


RED_HOUR = 5      # P0 (ticket 1796): a ticket sent back (BUILD_STOPPED) at exactly this build hour is red. The hour-5 rule itself is the sweep row, not here.


def red_flag(hour, got):
    """The red flag for a send-back: {"hour", "reason"} when `got` (the result of step()) is a stop and the hour is RED_HOUR, else None. A stop at any other hour, or any other action, is not red."""
    if not isinstance(got, dict) or got.get("action") != "stop" or hour != RED_HOUR or isinstance(hour, bool):
        return None
    return {"hour": hour, "reason": "no movement: count %s, last %s" % (got.get("count"), got.get("last"))}
