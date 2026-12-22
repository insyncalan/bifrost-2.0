"""Row 2392: the route of a `no-code` ticket (no code change, no PR) through stages 3 to 5. A ticket is marked by the issue label `no-code` (Romanoff 18-12; the label only feeds the 2 -> 3 move) and the move writes the ROW field no_code: true (guard #1428, row 2408: the guard reads the row field, refuses to set or change it at stage 4 or higher). It is released by the first line of the tower file
state/donechecks-23-11/<row>.md: exactly `APPROVE-DONECHECK nocode by Romanoff` (the guard's own text, the word `nocode`). Any other line, another name or a missing file is no done-check. QA at 3 and the close read the ROW field, not the label.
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
DONE_WORDS = ["APPROVE-DONECHECK", "nocode", "by", "Romanoff"]      # ledger_guard.nocode_donecheck (tower-patch/ledger_guard_no_code_close.patch) compares the split words
MARK = "nocode"
ROW_ID = re.compile(r"[0-9]{1,9}\Z")
NC = "NOT CHECKED: "
MAX_BYTES = 65536
BY, CMD = "nocode-route", "nocode-route"


def is_marked(labels):
    """True when the issue labels (names, or objects with a name) hold exactly `no-code`"""
    if not isinstance(labels, (list, tuple)):
        return False
    return any((x if isinstance(x, str) else (x.get("name") if isinstance(x, dict) else None)) == LABEL for x in labels)


def donecheck_ok(row_id, directory=DEFAULT_DIR):
    """-> True when line 1 of <directory>/<row_id>.md is exactly `APPROVE-DONECHECK nocode by Romanoff` (the words, one space each as the guard splits them), else False (no file, not a regular file or a symlink, unreadable, another line, another name)."""
    if not isinstance(directory, str) or not ROW_ID.match(str(row_id)):
        return False
    path = os.path.join(directory, "%s.md" % row_id)
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            return False
        with open(path, "rb") as f:
            first = f.read(MAX_BYTES).split(b"\n", 1)[0].decode("utf-8")
    except (OSError, ValueError):
        return False
    return first.split() == DONE_WORDS and first == " ".join(DONE_WORDS)


def row_marked(row):
    """the row field no_code is exactly True (the marker the 2 -> 3 move wrote; the guard reads it)"""
    return isinstance(row, dict) and row.get("no_code") is True


def marked_done(ticket, labels, directory):
    """-> (MARK, None) for a ticket with the no-code label and a valid done-check line (the 2 -> 3 move), else (None, why)"""
    if not is_marked(labels):
        return None, "the ticket has no %s label" % LABEL
    if not donecheck_ok(ticket, directory):
        return None, "no `APPROVE-DONECHECK nocode by Romanoff` line for ticket %s" % ticket
    return MARK, None


def _res(ticket, why=None):
    return {"ticket": str(ticket), "applied": False, "notes": [NC + "ticket %s: %s, nothing written" % (ticket, why)] if why else [], "rev": None, "new": None}


def _write(kvl, ticket, res, new, got, reason, apply):
    """a STAGE change leaves as ONE Dum-E queue request through kvl.send_stage (row 2276: no in-process guard.write for a stage change), the fields it changes riding along as stage_queue.diff_fields does; a refusal of any kind is a NOT CHECKED note, nothing else is tried"""
    res["new"] = new
    if apply is not True:
        res["notes"].append("dry: would write")
        return res
    from bifrost import stage_queue
    old = got[0]
    try:
        kvl.send_stage(ticket, new.get("stage"), new.get("sub_state"), stage_queue.with_sub_state_clear(old, new, stage_queue.diff_fields(old, new)), got[1], CMD, reason, by=BY)
    except Exception as e:      # noqa: BLE001  (NotChecked, Refused, QueueUnreachable, the queue's or the guard's refusal: listed as it came, never bypassed)
        res["notes"].append(NC + "ticket %s: the stage request was refused or failed (%s: %s), nothing written" % (ticket, type(e).__name__, str(e)[:200]))
        return res
    res["applied"] = True
    return res


def _write_direct(kvl, ticket, res, new, got, reason, apply):
    """the 3 -> 4 write, as bifrost.qa_record.apply does it LIVE: ONE compare-and-set guard.write (kvl.write_row) of the whole row, because the live Dum-E consumer drops every ledger.correct field but entry_head, entered, qa_assignee, stopped, rework (dume_consumer.py:1354, Jarvis 22-12 04:15), so qa_events would never arrive through the queue"""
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


def set_no_code(kvl, ticket, apply=False):
    """Row 2392: set the ROW field no_code true on a stage 2 row, in ONE same-stage guard.write (compare-and-set, like set_p_rank), BEFORE the 2 -> 3 move: the Dum-E stage request and kvl.move carry only their own field list (kv_ledger.MOVE_FIELDS has no no_code), and the guard (#1428) refuses to set or change it at stage 4 or higher, so it is set here at stage 2. -> (rev or None, [NOT CHECKED lines]); the rev is the row's revision after the write (the old one when the field was already true or nothing is written)."""
    got = kvl.get(ticket)
    if got is None or not isinstance(got[0], dict):
        return None, [NC + "ticket %s: no row in the KV, no_code not set" % ticket]
    if got[0].get("no_code") is True:
        return got[1], []
    if apply is not True:
        return got[1], []
    try:
        rev = kvl.write_row(ticket, dict(got[0], no_code=True), got[1], got[0], CMD, "no-code ticket: row field no_code", by=BY)
    except Exception as e:      # noqa: BLE001
        return None, [NC + "ticket %s: no_code was not written (%s: %s), nothing moved" % (ticket, type(e).__name__, str(e)[:200])]
    return rev, []


def _read(kvl, ticket, want_stage, directory):
    """-> (res, got): res is set (refusing) when the row cannot go on. The row must carry no_code true (set by the 2 -> 3 move) and the done-check line must be there."""
    got = kvl.get(ticket)
    if got is None or not isinstance(got[0], dict):
        return _res(ticket, "no row in the KV"), None
    if not row_marked(got[0]):
        return _res(ticket, "the row has no no_code true"), None
    if not donecheck_ok(ticket, directory):
        return _res(ticket, "no `APPROVE-DONECHECK nocode by Romanoff` line for ticket %s" % ticket), None
    try:
        st = kv_ledger.row_engine_stage(got[0], ticket)[0]
    except kv_ledger.NotChecked as e:
        return _res(ticket, str(e)), None
    if st != want_stage:
        return _res(ticket, "the row is at engine stage %s, not %s" % (st, want_stage)), None
    return None, got


def qa_done_check(kvl, ticket, directory=DEFAULT_DIR, now=None, apply=False):
    """QA at 3 for a marked ticket IS the done-check: the Romanoff line passes it, ONE write 3 -> 4 with a QA_PASSED entry (cause donecheck) in qa_events, as qa_record does for a server pass."""
    res, got = _read(kvl, ticket, 3, directory)
    if res is not None:
        return res
    if isinstance(now, bool) or not isinstance(now, int) or now <= 0:
        return _res(ticket, "the clock gave %r, not a whole number of seconds above 0" % (now,))
    old = got[0]
    new = kv_ledger.plan_move(old, ticket, "4")["new"]
    new["entered"] = now
    entry = {"type": "QA_PASSED", "head8": MARK, "ts": now, "results": [], "cause": "donecheck"}
    new["qa_events"] = (list(old.get("qa_events") or []) + [entry])[-10:]
    return _write_direct(kvl, ticket, _res(ticket), new, got, "QA done-check", apply)


def close_to_5(kvl, ticket, issue_closed, directory=DEFAULT_DIR, now=None, apply=False):
    """4 -> 5 for a marked ticket on: the label, the done-check line and a CLOSED issue (issue_closed is exactly True). No merged PR is asked (merged_pr_evidence is not used); the guard (#1428) takes the signed done-check as the evidence and needs no disposition (a ledger.correct payload could not carry one: the live consumer drops it). (was: the row gets a disposition, a stated reason).
    The write is ONE stage request through kvl.send_stage (as merge_event does); a refusal of the queue or the guard comes back in notes as NOT CHECKED."""
    res, got = _read(kvl, ticket, 4, directory)
    if res is not None:
        return res
    if issue_closed is not True:
        return _res(ticket, "the issue is not closed")
    if isinstance(now, bool) or not isinstance(now, int) or now <= 0:
        return _res(ticket, "the clock gave %r, not a whole number of seconds above 0" % (now,))
    new = kv_ledger.plan_move(got[0], ticket, "5")["new"]
    new["entered"] = now
    return _write(kvl, ticket, _res(ticket), new, got, "no-code close", apply)
