"""P9b-06: the known-reasons table. One reviewed file (engine/rules/known_reasons.json) of known causes for a drift diff. A shadow entry gives `known` to drift_job.compare_hour,
a board entry gives `causes` to drift.board_vs_ledger. Every entry has an expiry: at 00:00 Dubai of its `expires` date it stops explaining, so nothing stays explained for ever.
Entry: id, cause, scope (shadow | board), tickets (ticket numbers, no wildcard), reason (goes into the drift line), proof (the ticket or PR number that shows the cause), added and expires (Dubai dates, YYYY-MM-DD).
The alias map (old board numbering) stays in drift.py: it is not a cause here. No clock here: `now` (epoch seconds) is the caller's. Offline.
LIMITS: it does not decide which causes are real (the owner adds entries with a proof); a file that is missing, unreadable or has one bad entry is NOT CHECKED (ok False, empty maps), never a pass."""
import datetime
import json
import os
import re

from . import drift_job

RULES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rules", "known_reasons.json")
MAX_LIFE_DAYS = 14      # the owner's number (two clean-day windows of drift.CLEAN_DAYS = 7); a recommendation, not a measured value
CAUSES = ("keeper_gap_duty_5", "keeper_gap_duty_9", "keeper_gap_duty_11", "collector_bug", "github_lag")
SCOPES = ("shadow", "board")
FIELDS = {"id", "cause", "scope", "tickets", "reason", "proof", "added", "expires"}
EMPTY = {"shadow": {}, "board": {}, "expired": [], "ok": False}


def _date(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ValueError("known reasons: a date must be YYYY-MM-DD")
    return datetime.date.fromisoformat(v)


def _text(e, key):
    v = e.get(key)
    if not isinstance(v, str) or not v.strip():
        raise ValueError(f"known reasons: {key} is missing")
    return v


def _checked(e):
    if not isinstance(e, dict) or set(e) != FIELDS:
        raise ValueError("known reasons: an entry needs exactly " + ", ".join(sorted(FIELDS)))
    _text(e, "id"), _text(e, "reason")
    if e["cause"] not in CAUSES or e["scope"] not in SCOPES:
        raise ValueError("known reasons: unknown cause or scope")
    t = e["tickets"]
    if not isinstance(t, list) or not t or any(not re.fullmatch(r"\d+", str(x)) or isinstance(x, bool) for x in t):
        raise ValueError("known reasons: tickets must be a list of ticket numbers, no wildcard")
    if not (isinstance(e["proof"], int) and not isinstance(e["proof"], bool) and e["proof"] > 0) and not (isinstance(e["proof"], str) and re.fullmatch(r"(PR )?#?\d+", e["proof"].strip())):
        raise ValueError("known reasons: proof must be a ticket or PR number")
    added, expires = _date(e["added"]), _date(e["expires"])
    if not 0 < (expires - added).days <= MAX_LIFE_DAYS:
        raise ValueError(f"known reasons: expires must be after added and at most {MAX_LIFE_DAYS} days later")
    return expires


def load(path=None, *, now):
    """-> {"shadow": {ticket: reason}, "board": {ticket: reason}, "expired": [entry ids at or past expiry], "ok": bool}. Not ok: empty maps."""
    try:
        with open(path or RULES, encoding="utf-8") as f:
            entries = json.load(f)["entries"]
        if not isinstance(entries, list):
            raise ValueError("entries must be a list")
        expiry = [_checked(e) for e in entries]
        if len({e["id"] for e in entries}) != len(entries):
            raise ValueError("known reasons: an id is used twice")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"shadow": {}, "board": {}, "expired": [], "ok": False}
    out = {"shadow": {}, "board": {}, "expired": [], "ok": True}
    for e, exp in zip(entries, expiry):
        if now >= datetime.datetime(exp.year, exp.month, exp.day, tzinfo=drift_job.DUBAI).timestamp():      # 00:00 Dubai of the date
            out["expired"].append(e["id"])
        else:
            out[e["scope"]].update({str(t): e["reason"] for t in e["tickets"]})
    return out


def for_hour(path, log_path, now):
    """The table for one hourly run, read once. No path and no shipped file: nothing read, nothing logged. A bad or unreadable file logs one NOT CHECKED line; an expired entry logs one line per Dubai day."""
    if path is None and not os.path.exists(RULES):
        return dict(EMPTY, ok=True)
    got = load(path, now=now)
    hour = int(now) // drift_job.HOUR
    today = datetime.datetime.fromtimestamp(now, drift_job.DUBAI).strftime("%Y-%m-%d")
    if not got["ok"]:
        drift_job._append(log_path, [{"key": f"not-checked:known-reasons:{hour}", "line": "NOT CHECKED: known reasons could not be read, no entry explains a diff this hour", "hour": hour}])
    else:
        drift_job._append(log_path, [{"key": f"known-expired:{i}:{today}", "line": f"known reason {i} expired {today}", "hour": hour} for i in got["expired"]])
    return got
