"""W9-1: the daily drift check, the board against the ledger (not hourly). Direction (design, "The ledger"): the ledger decides and GitHub follows.
A board that differs is FIXED by an order for Dum-E (outbox, one key per ticket, field and day, so a retry never doubles); a GitHub event the ledger never took in is put in the inbox and
alerted, never lost; the ledger is never overwritten. A read that failed (None) is "not checked", never a pass. This module reads the ledger tables (ticket_state, outbox, inbox, event_log) and writes only the outbox and the inbox, never event_log; it compares plain data, makes no GitHub call
and reads no clock (the caller gives the day and the time). It sends no message: for each GitHub event it takes in it returns an alert target (ALERT_TO, the roles to tell) and Dum-E sends it.
The board's Status and Release fields are compared. The ledger's release of a ticket is the tag in its last RELEASE_CHECK_PASSED / RELEASE_PUBLISHED event (key `evidence`, else `release`, else `tag`; NOT CHECKED which key the release check writes); a ticket not yet Released has none (None). A leading 'v' is dropped on both sides before the compare ('v1' = '1'). A release that cannot be read is listed under not_checked, never clean. Bad data never raises: a board entry or event that cannot be read, or a ticket in a stage the list does not know, is listed under "not_checked" and the run goes on (nothing is written for it)."""
import json
import re
from pathlib import Path

from . import ledger, regfile

STATUS = {k: v for k, v in json.loads((Path(__file__).resolve().parent.parent.parent / "rules" / "transitions.json").read_text())["states"].items() if k != "none"}      # "4R" -> "4 Rework"


ALERT_TO = ["Wanda"]      # the role told when GitHub holds an event the ledger never took in; the owner role is NOT CHECKED against the design


def ledger_status(con, bad=None):
    """{ticket: the board's Status text} from ticket_state (read only). A stage the list does not know is left out and, if `bad` is a list, listed there."""
    out = {}
    for r in con.execute("SELECT ticket, stage, sub_state FROM ticket_state ORDER BY ticket"):
        text = STATUS["4R"] if r["sub_state"] == "Rework" else STATUS.get(str(r["stage"]))
        if text is None:
            if bad is not None:
                bad.append({"ticket": r["ticket"], "why": f"unknown stage {r['stage']!r} in ticket_state"})
            continue
        out[r["ticket"]] = text
    return out


UNREAD = "unread"


def norm_release(x):
    """'v1.2' -> '1.2'; '' or None -> None; anything that is not text -> UNREAD (cannot be compared)."""
    if x is None:
        return None
    if not isinstance(x, str):
        return UNREAD
    x = x.strip()
    x = x[1:] if len(x) > 1 and x[0] in "vV" and x[1].isascii() and x[1].isdigit() else x
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)*) Bifrost 2\.0", x)  # Alan 06-12: board option 'v1.6 Bifrost 2.0' is the ledger release '1.6'
    x = m.group(1) if m else x
    return x or None


def ledger_release(con, bad=None):
    """{ticket: normalised release or None} for every ticket. A Released ticket (stage 6) whose tag cannot be read is left out and listed in `bad`."""
    out = {}
    for r in con.execute("SELECT ticket, stage FROM ticket_state ORDER BY ticket").fetchall():
        if r["stage"] != 6:
            out[r["ticket"]] = None
            continue
        tag = None
        for e in con.execute("SELECT body FROM event_log WHERE ticket = ? AND kind IN ('RELEASE_CHECK_PASSED', 'RELEASE_PUBLISHED') ORDER BY seq DESC", (r["ticket"],)).fetchall():
            try:
                b = json.loads(e["body"])
            except ValueError:
                continue
            tag = next((b[k] for k in ("evidence", "release", "tag") if isinstance(b, dict) and isinstance(b.get(k), str) and b[k].strip()), None)
            if tag:
                break
        if tag is None:
            if bad is not None:
                bad.append({"ticket": r["ticket"], "why": "no release tag in the ticket's release events"})
            continue
        out[r["ticket"]] = norm_release(tag)
    return out


def closed_by_hand(con, records=()):
    """{ticket: {"actor", "time", "evidence"}} of the plan issues closed by hand that are still open in the ledger (stage below 5, so a ticket merged or released later is not here). Two sources:
    ISSUE_CLOSED / ISSUE_REOPENED events in event_log (the last one of a ticket decides) (the feed submits them as a github_fact: recorded, no state change), and `records` (the feed's closed-by-hand.jsonl lines {ticket, actor, time, evidence}).
    A record that is not a dict with a ticket the ledger knows is left out. This is THE list the 4 h sweep must skip (engine/rules/sweep.json "skip") and drift only explains."""
    known = {r["ticket"]: r["stage"] for r in con.execute("SELECT ticket, stage FROM ticket_state")}
    last = {}      # the LAST close-or-reopen of a ticket decides: a reopen takes it off the list, a later close puts it back
    for r in con.execute("SELECT ticket, kind, actor, time_dubai, evidence FROM event_log WHERE kind IN ('ISSUE_CLOSED', 'ISSUE_REOPENED') ORDER BY seq"):
        last[r["ticket"]] = {"actor": r["actor"], "time": r["time_dubai"], "evidence": r["evidence"]} if r["kind"] == "ISSUE_CLOSED" else None
    out = {t: v for t, v in last.items() if v is not None}
    for rec in records or ():
        if isinstance(rec, dict) and isinstance(rec.get("ticket"), str) and rec["ticket"] not in last:      # the feed record only speaks for a ticket the ledger has no close/reopen for
            out[rec["ticket"]] = {"actor": rec.get("actor"), "time": rec.get("time"), "evidence": rec.get("evidence")}
    return {t: v for t, v in sorted(out.items()) if t in known and known[t] < 5}


def read_closed_log(path):
    """The feed's closed-by-hand.jsonl -> a list of its readable lines (a line that is not a JSON object is skipped), or None when the file cannot be read: None is 'not read', never 'no closes'."""
    try:
        lines = regfile.read_regular_text(path).splitlines()      # opened once: a FIFO is "not read", never a hang
    except (OSError, ValueError):
        return None
    out = []
    for ln in lines:
        try:
            rec = json.loads(ln)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def compare_release(want, board):
    """-> [{"ticket", "ledger", "board", "kind": "release_fix"}] for a ticket whose board Release (normalised) is not the ledger's. Entries without a readable release are the caller's not_checked."""
    return [{"ticket": t, "ledger": r, "board": norm_release(board[t].get("release")), "kind": "release_fix"} for t, r in sorted(want.items())
            if t in board and norm_release(board[t].get("release")) != r]


def compare(want, board):
    """-> the differences, in ticket order: a ticket whose board Status is not the ledger's (board None = the card is not on the board), and board-only tickets (listed, never ordered).
    A board entry that is not {"status": text} is left out of the differences."""
    def status(t):
        b = board.get(t)
        return b.get("status") if isinstance(b, dict) else None
    out = [{"ticket": t, "ledger": s, "board": status(t), "kind": "fix"} for t, s in sorted(want.items()) if status(t) != s]
    out += [{"ticket": t, "ledger": None, "board": status(t), "kind": "board_only"} for t in sorted(board) if t not in want and isinstance(board[t], dict)]
    return out


def run_daily(con, board, github_events, day, now, closed=None):
    """One run a day. closed: the feed's closed-by-hand lines (list) or None. board: {ticket: {"status": text}} or None; github_events: the envelopes GitHub holds (list) or None; day: 'YYYY-MM-DD' (Dubai).
    -> {"board": "checked"|"not checked", "diffs": [...], "orders": n, "github": "checked"|"not checked", "taken_in": [event ids], "alerts": [{"to": [roles], "event_id"}], "not_checked": [{"item", "why"}]}.
    The same day twice orders and takes in nothing twice."""
    out = {"board": "not checked", "diffs": [], "orders": 0, "github": "not checked", "taken_in": [], "alerts": [], "not_checked": []}
    if board is not None and not isinstance(board, dict):
        out["not_checked"].append({"item": "board", "why": "the board read is not a dict"})
        board = None
    if board is not None:
        bad = []
        want = ledger_status(con, bad)
        bad_rel = []
        want_rel = ledger_release(con, bad_rel)
        out["not_checked"] += [{"item": b["ticket"], "why": b["why"]} for b in bad + bad_rel]
        for t, b in sorted(board.items(), key=lambda kv: str(kv[0])):
            if not isinstance(b, dict) or not isinstance(b.get("status"), str):
                out["not_checked"].append({"item": str(t), "why": "the board entry has no status text"})
            elif "release" not in b or norm_release(b["release"]) == UNREAD:
                out["not_checked"].append({"item": str(t), "why": "the board entry has no readable Release"})
        skip = {x["item"] for x in out["not_checked"]}      # a not-checked ticket gets no order and no listing as a difference
        board = {t: b for t, b in board.items() if isinstance(b, dict) and isinstance(b.get("status"), str) and t not in skip}
        hand = {t: v for t, v in closed_by_hand(con, closed).items() if t not in skip}      # closed by hand: explained, never ordered
        board_c = {t: b for t, b in board.items() if t not in hand}
        out["board"], out["diffs"] = "checked", compare({t: v for t, v in want.items() if t not in skip and t not in hand}, board_c)
        out["diffs"] += compare_release({t: v for t, v in want_rel.items() if t not in skip and t not in hand}, board_c)
        out["diffs"] += [{"ticket": t, "ledger": want.get(t), "board": (board.get(t) or {}).get("status"), "kind": "closed_by_hand", **v} for t, v in hand.items()]
        for d in out["diffs"]:
            if d["kind"] in ("fix", "release_fix"):
                field = "status" if d["kind"] == "fix" else "release"
                key = f"BOARD_SET:{d['ticket']}:{field}:{day}"
                n = con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key = ?", (key,)).fetchone()[0]
                ledger.outbox_put(con, d["ticket"], "BOARD_SET", {"field": field, "value": d["ledger"]}, key, now)
                out["orders"] += 1 - n
    if github_events is not None and not isinstance(github_events, list):
        out["not_checked"].append({"item": "github", "why": "the GitHub read is not a list"})
        github_events = None
    if github_events is not None:
        out["github"] = "checked"
        for i, e in enumerate(github_events):
            if not (isinstance(e, dict) and isinstance(e.get("source"), str) and e["source"] and isinstance(e.get("source_id"), (str, int)) and str(e["source_id"])):
                out["not_checked"].append({"item": f"github event {i}", "why": "no source or source_id"})
                continue
            eid = f"{e['source']}:{e['source_id']}"
            if not con.execute("SELECT 1 FROM event_log WHERE event_id = ? UNION SELECT 1 FROM inbox WHERE event_id = ?", (eid, eid)).fetchone():
                ledger.inbox_put(con, eid, e, now)
                out["taken_in"].append(eid)
                out["alerts"].append({"to": list(ALERT_TO), "event_id": eid})
    return out


STALE_AFTER = 3600      # a BOARD_SET still pending after an hour is told


def run_hourly(con, board, now, stale_after=STALE_AFTER):
    """The hourly board=ledger check (C11). READ ONLY: it writes nothing (the daily run orders the repairs). board: {ticket: {"status", "release"}} or None (not read = "not checked", never a pass).
    -> {"board": "checked"|"not checked", "diffs": [...], "stale": [pending BOARD_SET older than stale_after], "alerts": [{"to": [roles], "why"}], "not_checked": [{"item", "why"}]}.
    An alert is put for: any difference (Status or Release), any BOARD_SET pending over an hour, any pending BOARD_ALERT (a stage with no Status text). Nothing is sent here: Dum-E sends."""
    out = {"board": "not checked", "diffs": [], "stale": [], "alerts": [], "not_checked": []}
    if board is not None and not isinstance(board, dict):
        out["not_checked"].append({"item": "board", "why": "the board read is not a dict"})
        board = None
    if board is None:
        out["not_checked"].append({"item": "board", "why": "the board could not be read"})
    else:
        bad, bad_rel = [], []
        want, want_rel = ledger_status(con, bad), ledger_release(con, bad_rel)
        out["not_checked"] += [{"item": b["ticket"], "why": b["why"]} for b in bad + bad_rel]
        for t, b in sorted(board.items(), key=lambda kv: str(kv[0])):
            if not isinstance(b, dict) or not isinstance(b.get("status"), str):
                out["not_checked"].append({"item": str(t), "why": "the board entry has no status text"})
            elif "release" not in b or norm_release(b["release"]) == UNREAD:
                out["not_checked"].append({"item": str(t), "why": "the board entry has no readable Release"})
        skip = {x["item"] for x in out["not_checked"]}
        board = {t: b for t, b in board.items() if isinstance(b, dict) and isinstance(b.get("status"), str) and t not in skip}
        out["board"] = "checked"
        out["diffs"] = compare({t: v for t, v in want.items() if t not in skip}, board) + compare_release({t: v for t, v in want_rel.items() if t not in skip}, board)
        for d in out["diffs"]:
            if d["kind"] == "board_only":
                continue      # on the board, not in the ledger: the daily run lists it; not a Status difference of a ledger ticket
            field = "Release" if d["kind"] == "release_fix" else "Status"
            out["alerts"].append({"to": list(ALERT_TO), "why": "board differs from ledger: ticket %s %s board %r ledger %r" % (d["ticket"], field, d["board"], d["ledger"])})
    out["stale"] = [{"ticket": r["ticket"], "idem_key": r["idem_key"], "age": now - r["created_ts"]} for r in
                    con.execute("SELECT ticket, idem_key, created_ts FROM outbox WHERE kind = 'BOARD_SET' AND status = 'pending' AND created_ts < ? ORDER BY id", (now - stale_after,))]
    if out["stale"]:
        out["alerts"].append({"to": list(ALERT_TO), "why": "%d BOARD_SET order(s) pending older than an hour (oldest: %s, %ds)" % (len(out["stale"]), out["stale"][0]["ticket"], max(s["age"] for s in out["stale"]))})
    for r in con.execute("SELECT ticket, payload FROM outbox WHERE kind = 'BOARD_ALERT' AND status = 'pending' ORDER BY id"):
        out["alerts"].append({"to": list(ALERT_TO), "why": "unknown Status for ticket %s: %s" % (r["ticket"], json.loads(r["payload"]).get("why"))})
    return out
