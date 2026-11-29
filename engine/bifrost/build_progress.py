"""W5-1, build progress (design v2.0, "Build progress"). One measure, by script: the count of named tests passing. No rise since the last log = "no movement".
The time of the last commit is never an input. Hour 0 is the baseline (0 is normal there). Before the stop hour the movement is logged and nothing stops. From the stop hour (sweep.json, Build rung with ends=true; 5 on 29-11) no movement
= STOP the build (BUILD_STOPPED); moving but not done = keep it open. No reassign, no 8-hour hard stop.
A return from QA (QA_FAILED) starts a new window: the caller passes the history from the QA fail, whose first entry is the count at that moment.
Pure functions: nothing here reads git, a clock or the ledger, and nothing is written (Dum-E writes the log line).
LIMIT: the caller runs the named tests and hands the results in; a result map that was not read is None and is "not checked", never "no movement"."""

import json
from pathlib import Path

SWEEP_PATH = Path(__file__).resolve().parent.parent / "rules" / "sweep.json"


def stop_hour():
    """The hour that ends a build: the Build (stage 2) rung of engine/rules/sweep.json whose fail action has "ends": true. The one place for it."""
    rungs = json.loads(SWEEP_PATH.read_text())["rungs"]
    hours = [r["hour"] for r in rungs if r["stage"] == 2 and isinstance(r["hour"], int) and r["action"].get("fail", {}).get("ends")]
    if len(hours) != 1:
        raise ValueError("sweep.json must carry exactly one Build rung that ends the build")
    return hours[0]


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
    stop = hour >= stop_hour() and not moved
    return {"action": "stop" if stop else "keep", "moved": moved, "count": count, "last": last}


RED_HOUR = 5      # P0 (ticket 1796): a ticket sent back (BUILD_STOPPED) at exactly this build hour is red. The hour-5 rule itself is the sweep row, not here.


def red_flag(hour, got):
    """The red flag for a send-back: {"hour", "reason"} when `got` (the result of step()) is a stop and the hour is RED_HOUR, else None. A stop at any other hour, or any other action, is not red."""
    if not isinstance(got, dict) or got.get("action") != "stop" or hour != RED_HOUR or isinstance(hour, bool):
        return None
    return {"hour": hour, "reason": "no movement: count %s, last %s" % (got.get("count"), got.get("last"))}
