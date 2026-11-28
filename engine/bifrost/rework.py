"""P7 Rework lane rules (Ready to Merge - Rework). Pure functions.
A fix touches only files already in the PR and passes test-honesty; the Rework queue over 5 tickets and a decision waiting over 24 hours go to Jarvis."""
import re
from datetime import datetime, timedelta

SHA = re.compile(r"[0-9a-f]{40}")
QUEUE_LIMIT = 5
WAIT = timedelta(hours=24)


def full_sha(x):
    """True for a full 40-hex sha (the same rule as build._sha): None, a short sha or any other string is not one."""
    return isinstance(x, str) and bool(SHA.fullmatch(x))


def check_fix(pr_files, fix_files, honesty_ok):
    """-> (ok, reasons). A file outside the PR, or a failed test-honesty run, refuses the fix."""
    why = ["file not in the PR: %s" % f for f in fix_files if f not in set(pr_files)]
    if not honesty_ok:
        why.append("test-honesty failed")
    return (not why, why)


def submit(ticket, failed_head, fixed_head, pr_files, fix_files, honesty_ok, named_tests_ok, read_head):
    """The REWORK_SUBMITTED event. It passes only with all three proofs: the fix is inside the PR files and test-honesty ran again (check_fix), the named and affected tests passed on the
    FIXED head, and a fresh reader approved that same head (read_head == fixed_head). A fix with no new commit never passes. -> engine event with result pass/fail and the reasons."""
    ok, why = check_fix(pr_files, fix_files, honesty_ok)
    why = list(why)
    if not full_sha(fixed_head) or not full_sha(read_head):
        why.append("head is not a full sha")
    if fixed_head == failed_head:
        why.append("no new commit on the PR")
    if not named_tests_ok:
        why.append("named tests not green on the fixed head")
    if read_head != fixed_head:
        why.append("no read approval on the fixed head")
    return {"type": "REWORK_SUBMITTED", "ticket": ticket, "result": "fail" if why else "pass", "reasons": why, "head_sha": fixed_head}


def fix_read_order(ticket, pr, failed_head, fixed_head, fix_files):
    """The order for a fresh reader: read ONLY the fix diff (failed head..fixed head), not the whole PR. No new commit, nothing to read -> None."""
    if fixed_head == failed_head or not full_sha(fixed_head) or not full_sha(failed_head):
        return None
    return {"kind": "READ_FIX_DIFF", "ticket": ticket, "pr": pr, "diff": "%s..%s" % (failed_head, fixed_head), "files": list(fix_files), "whole_pr": False}


def feature_change_needed(ticket, head_sha, why):
    """The specialist stops and reports: the row is held (engine row T23) and Wanda and Alan are told. Nothing moves until they decide (DECISION_RECORDED, T24/T25)."""
    ev = {"type": "FEATURE_CHANGE_NEEDED", "ticket": ticket, "head_sha": head_sha, "why": why}
    return ev, {"to": ["Wanda", "Alan"], "event": "FEATURE_CHANGE_NEEDED", "ticket": ticket, "why": why}


def alerts(rows, now):
    """rows: [{'ticket', 'work', 'hold_since' (ISO, when work is 'hold')}] = the tickets in Rework. -> escalations to Jarvis (the specialist must not be a bottleneck)."""
    out = []
    if len(rows) > QUEUE_LIMIT:
        out.append({"to": ["Jarvis"], "event": "REWORK_QUEUE_OVER_LIMIT", "count": len(rows)})
    for r in rows:
        try:
            since = datetime.fromisoformat(r.get("hold_since")) if r.get("work") == "hold" else None
        except (TypeError, ValueError):                       # a hold with no readable time: not checked, said so (same alert as no offset)
            since = datetime.min
        if since is not None and since.tzinfo is None:       # not checked, said so: the other alerts of this call still go out
            out.append({"to": ["Jarvis"], "event": "HOLD_TIME_NOT_CHECKED", "ticket": r["ticket"], "why": "hold_since has no time zone offset: the ledger must write it with its offset"})
            continue
        if since is not None and now - since > WAIT:
            out.append({"to": ["Jarvis"], "event": "DECISION_WAITING_24H", "ticket": r["ticket"]})
    return out


PROOFS = ("honesty", "named_tests", "affected_tests")


def submit_on_head(ticket, failed_head, fixed_head, pr_files, fix_files, proofs, read_head):
    """REWORK_SUBMITTED with each proof tied to the head it ran on. proofs: {'honesty', 'named_tests', 'affected_tests'} -> the full sha of the head that run PASSED on (a failed or missing run is None/absent).
    A proof that is missing or ran on any head but the fixed one (e.g. the failed head) fails the fix and is named. The other rules are submit()'s."""
    ev = submit(ticket, failed_head, fixed_head, pr_files, fix_files, True, True, read_head)
    proofs = proofs if isinstance(proofs, dict) else {}
    why = list(ev["reasons"]) + ["%s not on the fixed head" % k for k in PROOFS if not full_sha(fixed_head) or proofs.get(k) != fixed_head]
    return dict(ev, result="fail" if why else "pass", reasons=why)
