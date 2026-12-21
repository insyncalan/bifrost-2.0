"""Row 2392: the route of a `no-code` ticket (no code change, no PR) through stages 3 to 5. A ticket is marked by the issue label `no-code` (Romanoff 18-12) and released by the first line of the tower file
state/donechecks-23-11/<row>.md: `APPROVE-DONECHECK <head8> by Romanoff` (lowercase 8 hex, exactly that text, nothing else on the line). Any other line, another name or a missing file is no done-check.
The 2 -> 3 move is in exit_tick_kv (kv_tickets, kv_nocode_moves). Here: qa_done_check (QA at 3 is the done-check, 3 -> 4) and close_to_5 (4 -> 5 on a CLOSED issue, no merged_pr_evidence).
A row without the label is never touched (every function returns applied False, writes nothing).
KNOWN BLOCKER: the live tower ledger_guard (rule MERGED_PR_FIRST, row 2298) refuses a stage 5 write with no PR under stage_numbering 2, even with a disposition. close_to_5 builds the write and reports the guard's refusal as NOT CHECKED; it bypasses nothing. A tower-patch is needed (not in this repo).
Dry unless apply is exactly True. Raises nothing for a refusal: -> dict(ticket, applied, notes, rev, new)."""
import os
import re
import stat
import sys
from pathlib import Path

HERE = str(Path(__file__).resolve().parent)
sys.path.insert(0, str(Path(HERE).parent / "engine"))
from bifrost import kv_ledger  # noqa: E402

LABEL = "no-code"
DEFAULT_DIR = os.path.expanduser("~/wo/state/donechecks-23-11")      # the tower directory; may not exist on this box: callers pass the directory
DONE_LINE = re.compile(r"APPROVE-DONECHECK ([0-9a-f]{8}) by Romanoff\Z")
ROW_ID = re.compile(r"[0-9]{1,9}\Z")
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
NC = "NOT CHECKED: "
MAX_BYTES = 65536
BY, CMD = "nocode-route", "nocode-route"


def is_marked(labels):
    """True when the issue labels (names, or objects with a name) hold exactly `no-code`"""
    if not isinstance(labels, (list, tuple)):
        return False
    return any((x if isinstance(x, str) else (x.get("name") if isinstance(x, dict) else None)) == LABEL for x in labels)


def donecheck_head8(row_id, directory=DEFAULT_DIR):
    """-> the head8 of line 1 of <directory>/<row_id>.md when it is `APPROVE-DONECHECK <head8> by Romanoff`, else None (no file, not a regular file or a symlink, unreadable, another line, another name)."""
    if not isinstance(directory, str) or not ROW_ID.match(str(row_id)):
        return None
    path = os.path.join(directory, "%s.md" % row_id)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with open(path, "rb") as f:
            first = f.read(MAX_BYTES).split(b"\n", 1)[0].decode("utf-8")
    except (OSError, ValueError):
        return None
    m = DONE_LINE.match(first)
    return m.group(1) if m else None


def head_agrees(row, head8):
    """a row that records a 40-hex head must agree with the done-check head8; a row with no head (no code) has nothing to disagree with"""
    g = row.get("gh_state") if isinstance(row, dict) else None
    h = g.get("head_sha") if isinstance(g, dict) else None
    return not (isinstance(h, str) and SHA40.match(h)) or h[:8] == head8


def marked_done(ticket, row, labels, directory):
    """-> (head8, None) for a marked row with a valid done-check line, else (None, why)"""
    if not is_marked(labels):
        return None, "the ticket has no %s label" % LABEL
    h8 = donecheck_head8(ticket, directory)
    if h8 is None:
        return None, "no APPROVE-DONECHECK line by Romanoff for ticket %s" % ticket
    if not head_agrees(row, h8):
        return None, "the done-check head %s is not the row head" % h8
    return h8, None


def _res(ticket, why=None):
    return {"ticket": str(ticket), "applied": False, "notes": [NC + "ticket %s: %s, nothing written" % (ticket, why)] if why else [], "rev": None, "new": None}


def _write(kvl, ticket, res, new, got, reason, apply):
    res["new"] = new
    if apply is not True:
        res["notes"].append("dry: would write")
        return res
    try:
        res["rev"] = kvl.write_row(ticket, new, got[1], got[0], CMD, reason, by=BY)
    except Exception as e:      # noqa: BLE001  (the guard's refusal is listed as it came, never bypassed)
        res["notes"].append(NC + "ticket %s: the guard refused or the write failed (%s: %s), nothing written" % (ticket, type(e).__name__, str(e)[:200]))
        return res
    res["applied"] = True
    return res


def _read(kvl, ticket, want_stage, labels, directory):
    """-> (res, got, head8): res is set (refusing) when the row cannot go on"""
    got = kvl.get(ticket)
    if got is None or not isinstance(got[0], dict):
        return _res(ticket, "no row in the KV"), None, None
    h8, why = marked_done(ticket, got[0], labels, directory)
    if h8 is None:
        return _res(ticket, why), None, None
    try:
        st = kv_ledger.row_engine_stage(got[0], ticket)[0]
    except kv_ledger.NotChecked as e:
        return _res(ticket, str(e)), None, None
    if st != want_stage:
        return _res(ticket, "the row is at engine stage %s, not %s" % (st, want_stage)), None, None
    return None, got, h8


def qa_done_check(kvl, ticket, labels, directory=DEFAULT_DIR, now=None, apply=False):
    """QA at 3 for a marked ticket IS the done-check: the Romanoff line passes it, ONE write 3 -> 4 with a QA_PASSED entry (cause donecheck) in qa_events, as qa_record does for a server pass."""
    res, got, h8 = _read(kvl, ticket, 3, labels, directory)
    if res is not None:
        return res
    if isinstance(now, bool) or not isinstance(now, int) or now <= 0:
        return _res(ticket, "the clock gave %r, not a whole number of seconds above 0" % (now,))
    old = got[0]
    new = kv_ledger.plan_move(old, ticket, "4")["new"]
    new["entered"] = now
    entry = {"type": "QA_PASSED", "head8": h8, "ts": now, "results": [], "cause": "donecheck"}
    new["qa_events"] = (list(old.get("qa_events") or []) + [entry])[-10:]
    return _write(kvl, ticket, _res(ticket), new, got, "QA done-check %s" % h8, apply)


def close_to_5(kvl, ticket, labels, issue_closed, directory=DEFAULT_DIR, now=None, apply=False):
    """4 -> 5 for a marked ticket on: the label, the done-check line and a CLOSED issue (issue_closed is exactly True). No merged PR is asked (merged_pr_evidence is not used); the row gets a disposition (kind shipped, a stated reason).
    The write goes to kvl.write_row, the guard; its refusal (the live MERGED_PR_FIRST rule) comes back in notes as NOT CHECKED."""
    res, got, h8 = _read(kvl, ticket, 4, labels, directory)
    if res is not None:
        return res
    if issue_closed is not True:
        return _res(ticket, "the issue is not closed")
    if isinstance(now, bool) or not isinstance(now, int) or now <= 0:
        return _res(ticket, "the clock gave %r, not a whole number of seconds above 0" % (now,))
    new = kv_ledger.plan_move(got[0], ticket, "5")["new"]
    new["entered"] = now
    new["disposition"] = {"kind": "shipped", "reason": "no-code ticket: issue closed, APPROVE-DONECHECK %s by Romanoff" % h8, "ts": now, "by": BY}
    return _write(kvl, ticket, _res(ticket), new, got, "no-code close %s" % h8, apply)
