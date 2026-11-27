"""P4 part 2: the Ready check wired to the engine. Pure functions, no I/O, no clock, no model. They turn a ticket body into the EVENT the engine decides on (decide.mjs, rows T02, T03, T04, T14 of
rules/transitions.json) and, for a failed check, the ORDER that asks Dum-E to post the failing items as a ticket comment. The engine decides; nothing here moves a state.
  check_events(body, ticket=None) -> (event, order): READY_CHECK_PASSED {hash} and no order, or READY_CHECK_FAILED {hash, failing_items} and an issue.comment order (ticket needed for it).
  body_edit_event(stage, old_body, new_body) -> BODY_CHANGED (stage 1: the engine moves the ticket to 0, the next body is checked again) | BODY_CHANGED_IN_FLIGHT (stage 2, 3, 4, 4R: the engine
  escalates to Jarvis and Wanda, same state, no reset) | None (the five-item section did not change: lint.ready_hash is the only lock; or no transition row exists for that stage).
LIMITS: stages 0 and 5 and later have no body-change row in the file, so None (an edit at 0 is simply checked at the next Ready check); the Sonnet assessment is not part of this call (ready.assess,
still stubbed); the order is a request for Dum-E (op issue.comment, payload body), not sent by anything here, and its key makes a retry of the same failing body post once."""
import hashlib

from . import lint, ready

IN_FLIGHT = ("2", "3", "4", "4R")


def _comment(ticket, res):
    lines = ["Ready check FAILED for the five items (hash %s). Fix these, then the check runs again:" % res["hash"]]
    lines += ["- item %s [%s]: %s" % (f["item"], f["code"], f["text"]) for f in res["failures"]]
    body = "\n".join(lines)
    return {"op": "issue.comment", "target": str(ticket), "payload": {"body": body}, "key": "ready:%s:%s" % (ticket, hashlib.sha1(body.encode()).hexdigest()[:12])}


def check_events(body, ticket=None):
    res = ready.ready_lint(body or "")      # GitHub sends null for an empty body
    if res["ok"]:
        return {"type": "READY_CHECK_PASSED", "hash": res["hash"]}, None
    if ticket is None or not str(ticket).strip():
        raise ValueError("a failed check needs the ticket number for its comment")
    ev = {"type": "READY_CHECK_FAILED", "hash": res["hash"], "failing_items": [{"code": f["code"], "item": f["item"], "text": f["text"]} for f in res["failures"]]}
    return ev, _comment(ticket, res)


def body_edit_event(stage, old_body, new_body):
    old_body, new_body = old_body or "", new_body or ""
    if not ready.five_items_changed(old_body, new_body):
        return None
    stage = str(stage)
    if stage == "1":
        return {"type": "BODY_CHANGED"}
    if stage in IN_FLIGHT:
        return {"type": "BODY_CHANGED_IN_FLIGHT"}
    return None
