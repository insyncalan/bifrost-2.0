"""P7 Rework lane rules (Ready to Merge - Rework). Pure functions.
A fix touches only files already in the PR and passes test-honesty; the Rework queue over 5 tickets and a decision waiting over 24 hours go to Jarvis."""
from datetime import datetime, timedelta

QUEUE_LIMIT = 5
WAIT = timedelta(hours=24)


def check_fix(pr_files, fix_files, honesty_ok):
    """-> (ok, reasons). A file outside the PR, or a failed test-honesty run, refuses the fix."""
    why = ["file not in the PR: %s" % f for f in fix_files if f not in set(pr_files)]
    if not honesty_ok:
        why.append("test-honesty failed")
    return (not why, why)


def alerts(rows, now):
    """rows: [{'ticket', 'work', 'hold_since' (ISO, when work is 'hold')}] = the tickets in Rework. -> escalations to Jarvis (the specialist must not be a bottleneck)."""
    out = []
    if len(rows) > QUEUE_LIMIT:
        out.append({"to": ["Jarvis"], "event": "REWORK_QUEUE_OVER_LIMIT", "count": len(rows)})
    for r in rows:
        if r.get("work") == "hold" and now - datetime.fromisoformat(r["hold_since"]) > WAIT:
            out.append({"to": ["Jarvis"], "event": "DECISION_WAITING_24H", "ticket": r["ticket"]})
    return out
