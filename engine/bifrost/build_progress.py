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


def step(hour, history, count, total=None):
    """One sweep of a build. hour: whole hours since the clock started (the branch cut, or the QA fail). history: the counts logged in this window, oldest first.
    count: the count now. total (P2 R3, ticket 1810): the number of named tests, a whole number above 0, or None. At hour 0 with count == total every named test already passes: "already_done" (see already_done_note).
    -> {"action": "baseline" | "already_done" | "keep" | "stop" | "not checked", "moved": bool | None, "count", "last"}. "stop" is BUILD_STOPPED."""
    if not isinstance(hour, int) or isinstance(hour, bool) or hour < 0:
        raise ValueError("hour must be whole hours, 0 or more")
    if count is None:
        return {"action": "not checked", "moved": None, "count": None, "last": history[-1] if history else None}
    last = history[-1] if history else None
    if hour == 0 and isinstance(total, int) and not isinstance(total, bool) and total > 0 and count == total:
        return {"action": "already_done", "moved": None, "count": count, "last": last}
    if hour == 0 or last is None:
        return {"action": "baseline", "moved": None, "count": count, "last": last}
    moved = count > last
    stop = hour >= stop_hour() and not moved
    return {"action": "stop" if stop else "keep", "moved": moved, "count": count, "last": last}


def already_done_note(ticket):
    """P2 R3 (ticket 1810): the note for an "already_done" step. Text exactly "already done: check main", one receiver, Jarvis. Pure: nothing is written, the ticket is not moved or stopped (Romanoff 30-11 03:20)."""
    return {"ticket": ticket, "text": "already done: check main", "to": ["Jarvis"]}


RED_HOUR = 5      # P0 (ticket 1796): a ticket sent back (BUILD_STOPPED) at exactly this build hour is red. The hour-5 rule itself is the sweep row, not here.


def red_flag(hour, got):
    """The red flag for a send-back: {"hour", "reason"} when `got` (the result of step()) is a stop and the hour is RED_HOUR, else None. A stop at any other hour, or any other action, is not red."""
    if not isinstance(got, dict) or got.get("action") != "stop" or hour != RED_HOUR or isinstance(hour, bool):
        return None
    return {"hour": hour, "reason": "no movement: count %s, last %s" % (got.get("count"), got.get("last"))}


PROGRESS_CLASSES = ("fresh", "stale", "no_branch", "duplicate_branch", "changes_requested", "not_checked")


def _entered_ok(ent, now):
    """Row 2233: a whole number of 0 up to 10**11 (no bool), not after `now` when given."""
    return isinstance(ent, int) and not isinstance(ent, bool) and 0 <= ent < 10 ** 11 and not (isinstance(now, int) and not isinstance(now, bool) and ent > now)


def build_progress_data(rows, previous=None, now=None):
    """P2 R7 (ticket 1807): class every Build ticket from the Build data row. rows: one dict per ticket {"ticket", "branch", "pr", "entered", "build_started", "plus", "minus", "files", "last_commit", "status", "review"}, handed in by the caller.
    previous: {ticket: lines written at the previous Build rung} (sweep.json rungs 0, 2, 4, 5), or None. Lines written = plus + minus. -> {ticket: class}, one class per ticket; None when rows was not read.
    Order: a row with no branch key (not read), or with no valid entered (row 2233: a whole number of 0 up to 10**11, not after `now` when given) = not_checked, a row that is not a dict is skipped; no branch = no_branch; a branch named by 2 or more tickets = duplicate_branch; review CHANGES_REQUESTED = changes_requested;
    lines equal to the previous rung's (or none written) = stale (Romanoff 30-11 02:55: no other threshold; last_commit is never an input); else fresh.
    Pure: nothing here reads git, a clock or the ledger, and nothing is written."""
    if not isinstance(rows, list):
        return None
    branches = {}
    for r in rows:
        if isinstance(r, dict) and r.get("branch"):
            branches.setdefault(r["branch"], set()).add(r.get("ticket"))
    out = {}
    for r in rows:
        if not isinstance(r, dict) or r.get("ticket") is None:
            continue
        t = r["ticket"]
        plus, minus = r.get("plus"), r.get("minus")
        if "branch" not in r or not _entered_ok(r.get("entered"), now):      # row 2233: no valid entered = not_checked, never a class
            out[t] = "not_checked"
        elif not r.get("branch"):
            out[t] = "no_branch"
        elif len(branches[r["branch"]]) > 1:
            out[t] = "duplicate_branch"
        elif r.get("review") == "CHANGES_REQUESTED":
            out[t] = "changes_requested"
        elif not isinstance(plus, int) or not isinstance(minus, int):
            out[t] = "not_checked"
        else:
            lines = plus + minus
            last = (previous or {}).get(t)
            out[t] = "stale" if lines == 0 or lines == last else "fresh"
    return out


BRANCH_HOUR = 1    # P2 R2 (ticket 1809): the one Build hour that asks whether a branch exists (the stage 2 rung with gather branch_exists in sweep.json)


def branch_job(facts):
    """P2 R2 (ticket 1809): is the hour-1 branch job due? facts: {"hour": whole hours since BUILD_ENTRY_CHECKED, "branch_exists": bool}.
    -> {"due", "jobs", "action"}: due only at hour 1; jobs = one job to the lead when branch_exists is False, none when True; action "not_checked" (never a job, never a pass)
    when the fact was not read. Hours 0, 2, 4, 5 are never due. No escalation, no stop. Pure: nothing is read or written (the sweep runner sends the job)."""
    hour = facts.get("hour") if isinstance(facts, dict) else None
    exists = facts.get("branch_exists") if isinstance(facts, dict) else None
    if isinstance(hour, bool) or not isinstance(hour, int):
        return {"due": False, "jobs": [], "action": "not_checked"}
    if hour != BRANCH_HOUR:
        return {"due": False, "jobs": [], "action": "none"}
    if not isinstance(exists, bool):
        return {"due": True, "jobs": [], "action": "not_checked"}
    if exists:
        return {"due": True, "jobs": [], "action": "pass"}
    return {"due": True, "jobs": [{"to": "lead", "job": "branch_missing"}], "action": "job"}
