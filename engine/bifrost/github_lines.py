"""P9a: a collector line (bifrost/collector.py) -> the ledger envelope Dum-E takes in. The gateway takes only envelopes; a raw line is refused.
Each line keeps its own id (source `github`, the line's source_id), so the live event and the hourly catch-up read are one event. The role is GitHub: the source, not a decider.
  MERGED, MERGE_FACTS  -> bifrost.merged.envelope (the merge, and what was read about it)
  TICKET_CREATED       -> TICKET_CREATED, a move of the state engine (a new plan issue is a ticket in the Backlog); the issue's number, title, labels and body
  ISSUE_EDITED         -> ISSUE_EDITED, a record with the same copy (title, labels, body) as it is now
  READY_FOR_QA         -> READY_FOR_QA, a record: the PR and its head
  MERGE_CONFLICT       -> MERGE_FAILED with reason "conflict", a move (the engine has a row for it from Ready to Merge only; from another stage it refuses, on record)
  REWORK_FIX_RECORDED  -> REWORK_FIX_RECORDED, a record (P7-06): pr, fixed_head, fix_files, proofs {honesty, named_tests, affected_tests -> sha}, read_head; the rework submit step reads it
  PR_HEAD_CHANGED      -> PR_HEAD_CHANGED, a record (P9a-12): pr, head_sha (the new head), previous_head (null when unknown), forced; from a pull_request synchronize
  PR_REVERTED          -> PR_REVERTED, a move: `pr` and `reverted_pr` are the PR that was reverted (null when the revert does not name it), `revert_pr` the revert itself
None: a line that cannot be an event (no ticket, a time without its offset, no id, a head that is not 40 hex where the kind needs one, text that cannot be encoded) or a
name not listed here. LIMITS: RELEASE_PUBLISHED and TAG_CREATED name no ticket, so they are no ledger event here. ISSUE_EDITED is NOT turned into the engine's BODY_CHANGED or
BODY_CHANGED_IN_FLIGHT: which of the two depends on the ticket's stage and on whether the body (not the title or a label) changed, and nothing decides that yet. CI_RESULT has
its own maker (bifrost.qa.ci_result); MERGIFY_RESULT, MERGE_DEQUEUED and HEAD_CHANGED are not read by the hourly script (the Events read takes pull request, issue and release
events only) and are not made here. An issue body over MAX_BODY characters is not kept: body null, with its length and sha256.
No envelope made here names a stage: the stand-in decider (dume.fold) sets any stage an envelope names, so a TICKET_CREATED read late would send a ticket in work back to the
Backlog. With the stand-in a new ticket starts in the Backlog by itself, and MERGE_FAILED and PR_REVERTED are kept as events and move nothing; they move under the state engine.
A revert that does not name the PR it reverts is still handed on (pr null): the ticket is the one the collector read from the revert's branch or title.
The time of READY_FOR_QA and MERGE_CONFLICT can be the PR's updated_at while their id names no time: a second producer of the same id at another time is refused by the ledger as
the same event with other content; the hourly run skips ids the ledger already holds. Title and labels have no size cap."""
import datetime
import hashlib

from . import collector, dume, merged

SOURCE, ROLE = "github", "GitHub"
MAX_BODY = 20000
MOVES = {"TICKET_CREATED": "TICKET_CREATED", "MERGE_CONFLICT": "MERGE_FAILED", "PR_REVERTED": "PR_REVERTED"}
PROOFS = ("honesty", "named_tests", "affected_tests")
RECORDS = {"ISSUE_EDITED": "ISSUE_EDITED", "READY_FOR_QA": "READY_FOR_QA", "REWORK_FIX_RECORDED": "REWORK_FIX_RECORDED", "PR_HEAD_CHANGED": "PR_HEAD_CHANGED"}


def _whole(v):
    return v if type(v) is int and v > 0 else None


def _text(v):
    return v if isinstance(v, str) else None


def _issue_copy(line):
    body = _text(line.get("body"))
    keep = body is not None and len(body) <= MAX_BODY
    labels = line.get("labels")
    return {"issue": _whole(int(line["ticket"])) if str(line["ticket"]).isdigit() and len(str(line["ticket"])) < 10 else None, "title": _text(line.get("title")),
            "labels": [l for l in labels if isinstance(l, str)] if isinstance(labels, list) else None, "body": body if keep else None,
            "body_chars": len(body) if body is not None and not keep else None,
            "body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest() if body is not None and not keep else None, "url": _text(line.get("evidence"))}


def envelope(line):
    """-> the envelope of one collector line (no seq: it is queued), or None when it cannot be written (see the module text)."""
    if not isinstance(line, dict):
        return None
    name = line.get("name")
    if name in merged.KINDS:
        return merged.envelope(line)
    kind = MOVES.get(name) or RECORDS.get(name) if isinstance(name, str) else None
    ticket = line.get("ticket")
    if not kind or type(ticket) not in (str, int) or not str(ticket).strip() or not isinstance(line.get("source_id"), str) or not line["source_id"]:
        return None
    try:
        when = datetime.datetime.fromisoformat(line["time"])
        if when.tzinfo is None or "T" not in line["time"]:
            return None
        ts = int(when.timestamp())
        head = collector._fact(line.get("head_sha"), "sha")
        body = {"kind": kind}
        if name in ("TICKET_CREATED", "ISSUE_EDITED"):
            body.update(_issue_copy(line))
        elif name == "REWORK_FIX_RECORDED":
            fix = collector.shaped(None, line.get("fix_files"), None, None)["files"]
            proofs = line.get("proofs")
            head, read = collector._fact(line.get("fixed_head"), "sha"), collector._fact(line.get("read_head"), "sha")
            if fix is None or not isinstance(proofs, dict) or not head or not read or not _whole(line.get("pr")):
                return None
            body.update(pr=_whole(line.get("pr")), fixed_head=head, fix_files=fix, proofs={k: collector._fact(proofs.get(k), "sha") for k in PROOFS}, read_head=read)
        elif name == "PR_HEAD_CHANGED":
            body.update(pr=_whole(line.get("pr")), head_sha=head, previous_head=collector._fact(line.get("previous_head"), "sha"), forced=line.get("forced") is True)
        elif name == "READY_FOR_QA":
            body.update(pr=_whole(line.get("pr")), head_sha=head)
        elif name == "MERGE_CONFLICT":
            body.update(reason="conflict", pr=_whole(line.get("pr")), head_sha=head, pr_files=collector.shaped(None, line.get("pr_files"), None, None)["files"])
        else:
            body.update(pr=_whole(line.get("reverted_pr")), reverted_pr=_whole(line.get("reverted_pr")), revert_pr=_whole(line.get("revert_pr")), head_sha=head, url=_text(line.get("evidence")))
        if name in ("READY_FOR_QA", "MERGE_CONFLICT", "PR_HEAD_CHANGED") and not (head and body["pr"]):
            return None
        env = {"ticket": str(ticket).strip(), "source": SOURCE, "source_id": line["source_id"], "event": body, "actor": str(line.get("actor") or "github"), "role": ROLE, "ts": ts}
        if name in ("READY_FOR_QA", "MERGE_CONFLICT", "PR_HEAD_CHANGED"):
            env["head"] = head
        if name == "PR_REVERTED":
            env["outside_pipeline"] = bool(line.get("outside_pipeline"))
        dume.canon(env).encode("utf-8")
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return None if dume.problems(env, numbered=False) else env


def handed_on(facts):
    """The hour's facts for the gateway: each collector line as its envelope; an envelope, or a line that cannot be one, as it is (the gateway refuses that line, on record)."""
    return [f if isinstance(f, dict) and isinstance(f.get("event"), dict) else envelope(f) or f for f in facts]
