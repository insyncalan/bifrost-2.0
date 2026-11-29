"""W6-1, the Rework lane (stage 4R, after MERGE_FAILED). Pure: no I/O, no clock.
A fix may touch only files already in the PR; test-honesty, the named tests and the affected tests must each have passed on the FIXED head; a read approval of the fixed head
is needed. REWORK_SUBMITTED then has result pass (row T22: back to the queue, stage 4) or fail (T21: stays in 4R). A feature change stops the specialist: the row is held
(T23, work hold) and Wanda and Alan decide (T24, T25). Dropped from the old design: the Rework queue over 5 escalation, the 24 h decision timer and the fix-diff-only read
(the reader reads the whole PR on the fixed head). LIMIT: a ticket of None is not refused; a pass with empty fix_files is allowed (a rework that only reran the proofs); feature_change_needed does not validate the head or the ticket; the events are {type, ...}, not the ledger envelope (W3 wraps them); nothing here moves a ticket, the engine does."""
import re

SHA = re.compile(r"[0-9a-f]{40}\Z")
PROOFS = ("honesty", "named_tests", "affected_tests")


def _sha(x):
    return isinstance(x, str) and bool(SHA.match(x))


def submit(ticket, failed_head, fixed_head, pr_files, fix_files, proofs, read_head):
    """-> the REWORK_SUBMITTED event. proofs: {"honesty", "named_tests", "affected_tests"} -> the full sha of the head each run PASSED on (missing or None = it did not pass)."""
    proofs = proofs if isinstance(proofs, dict) else {}
    why = []
    if not all(isinstance(fs, (list, tuple)) and all(isinstance(f, str) for f in fs) for fs in (pr_files, fix_files)):
        why.append("the PR files or the fix files were not read as lists")
        pr_files = fix_files = ()
    pr = set(pr_files)
    why += [f"file not in the PR: {f}" for f in fix_files if f not in pr]
    if not _sha(fixed_head) or not _sha(read_head) or not _sha(failed_head):
        why.append("head is not a full sha")
    elif fixed_head == failed_head:
        why.append("no new commit on the PR")
    why += [f"{k} not passed on the fixed head" for k in PROOFS if not _sha(fixed_head) or proofs.get(k) != fixed_head]
    if read_head != fixed_head:
        why.append("no read approval on the fixed head")
    return {"type": "REWORK_SUBMITTED", "ticket": ticket, "result": "fail" if why else "pass", "reasons": why, "head_sha": fixed_head}


def feature_change_needed(ticket, head_sha, why):
    """-> (the event, the notice): the row is held and Wanda and Alan are told; nothing moves until they decide."""
    return ({"type": "FEATURE_CHANGE_NEEDED", "ticket": ticket, "head_sha": head_sha, "why": why},
            {"to": ["Wanda", "Alan"], "event": "FEATURE_CHANGE_NEEDED", "ticket": ticket, "why": why})


def send_feature_change(con, ticket, head_sha, why, now, sender, deadline=None):
    """feature_change_needed, then the notice is sent through the notifier, one message to each named person. -> {"event", "sent": {name: status}}."""
    from . import notifier
    event, notice = feature_change_needed(ticket, head_sha, why)
    sent = {to: notifier.notify(con, {"ticket": ticket, "reason": why, "lead": to}, now, sender, deadline=deadline)["status"] for to in notice["to"]}
    return {"event": event, "sent": sent}
