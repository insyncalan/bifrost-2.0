"""G11 (row 2065): a failed QA gate orders the PR back to draft and a ticket comment (two outbox rows, one key each); BUILD_STOPPED plans a bundle path under the state folder.
Orders only: nothing is sent to GitHub, no process is started. LIMIT: the Dum-E op that carries out PR_SET_DRAFT is not built here (AP7); the QA_FAILED event does not name the failing
checks, so the caller passes them; running `git bundle` and deleting the branch are not done here."""
import os
import re

from . import ledger

SET_DRAFT, COMMENT = "PR_SET_DRAFT", "TICKET_COMMENT"
_HEAD = re.compile(r"[0-9a-f]{40}\Z", re.ASCII)
_TICKET = re.compile(r"[0-9]{1,9}\Z", re.ASCII)
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}\Z", re.ASCII)
_MAX = 600
_MAX_PR, _MAX_TS, _MAX_CHECKS, _MAX_CHECK_LEN = 10 ** 9, 10 ** 12, 50, 100


def _ticket(t):
    if not isinstance(t, str) or not _TICKET.match(t):
        raise ValueError("junk ticket")
    return t


def _head8(h):
    if not isinstance(h, str) or not _HEAD.match(h):
        raise ValueError("junk head")
    return h[:8]


def _checks(c):
    if c is None:
        return []
    if not isinstance(c, (list, tuple)) or len(c) > _MAX_CHECKS:
        raise ValueError("junk checks")
    for x in c:
        if not isinstance(x, str) or not 1 <= len(x) <= _MAX_CHECK_LEN or not x.isprintable():
            raise ValueError("junk check name")
    return list(c)


def _branch(b):
    if not isinstance(b, str) or not _BRANCH.match(b) or ".." in b or b.endswith(".lock"):
        raise ValueError("junk branch")
    return b


def _int(v, hi, lo, what):
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v < hi:
        raise ValueError("junk " + what)
    return v


def order_failed_gate(con, event, pr, checks, now):
    """event QA_FAILED -> writes PR_SET_DRAFT and TICKET_COMMENT outbox rows (INSERT OR IGNORE, so the same event again adds nothing) and returns the two payloads.
    Any other event or None, or a missing/None ticket or head_sha -> [] and nothing written. Present but junk ticket, head, PR, checks or now (non-bool int, 0 <= now < 10**12) -> ValueError, nothing written.
    Needs a connection with no open transaction: inside one, BEGIN IMMEDIATE raises sqlite3.OperationalError, nothing written, the caller's transaction untouched."""
    if not isinstance(event, dict) or event.get("type") != "QA_FAILED":
        return []
    if event.get("ticket") is None or event.get("head_sha") is None:
        return []
    t, h = _ticket(event["ticket"]), _head8(event["head_sha"])
    _int(pr, _MAX_PR, 1, "PR number")
    _int(now, _MAX_TS, 0, "now")
    names = ", ".join(_checks(checks))
    body = ("Gate failed on %s: %s. PR set back to draft." % (h, names or "no check named"))
    if len(body) > _MAX:
        tail = ". PR set back to draft."
        body = body[:_MAX - len(tail) - 3] + "..." + tail
    orders = [{"pr": pr, "head": event["head_sha"]}, {"body": body}]
    con.execute("BEGIN IMMEDIATE")
    try:
        ledger.outbox_put(con, t, SET_DRAFT, orders[0], "%s:%s:%s" % (SET_DRAFT, t, h), now)
        ledger.outbox_put(con, t, COMMENT, orders[1], "%s:%s:%s:QA_FAILED" % (COMMENT, t, h), now)
        con.execute("COMMIT")
    except BaseException:
        if con.in_transaction:
            con.execute("ROLLBACK")
        raise
    return orders


def plan_bundle(event, state_dir, branch, stopped_ts):
    """event BUILD_STOPPED -> {path, argv}: the `git bundle create` argument list, not run. Any other event or a missing/None ticket -> None. Present but junk ticket, state dir, branch or stopped_ts -> ValueError."""
    if not isinstance(event, dict) or event.get("type") != "BUILD_STOPPED":
        return None
    if event.get("ticket") is None:
        return None
    t = _ticket(event["ticket"])
    if not isinstance(state_dir, str) or not state_dir or "\0" in state_dir:
        raise ValueError("junk state dir")
    _branch(branch)
    _int(stopped_ts, _MAX_TS, 0, "stopped_ts")
    path = os.path.join(state_dir, "build-stop-%s-%s.bundle" % (t, stopped_ts))
    return {"path": path, "argv": ["git", "bundle", "create", path, branch]}
