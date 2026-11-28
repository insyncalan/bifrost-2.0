"""W9-1: the daily drift check, the board against the ledger (not hourly). Direction (design, "The ledger"): the ledger decides and GitHub follows.
A board that differs is FIXED by an order for Dum-E (outbox, one key per ticket, field and day, so a retry never doubles); a GitHub event the ledger never took in is put in the inbox and
alerted, never lost; the ledger is never overwritten. A read that failed (None) is "not checked", never a pass. This module reads the ledger tables (ticket_state, outbox, inbox, event_log) and writes only the outbox and the inbox, never event_log; it compares plain data, makes no GitHub call
and reads no clock (the caller gives the day and the time). It sends no message: for each GitHub event it takes in it returns an alert target (ALERT_TO, the roles to tell) and Dum-E sends it.
Only the Status field is compared; the board's Release field is NOT compared here. Bad data never raises: a board entry or event that cannot be read, or a ticket in a stage the list does not know, is listed under "not_checked" and the run goes on (nothing is written for it)."""
import json
from pathlib import Path

from . import ledger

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


def compare(want, board):
    """-> the differences, in ticket order: a ticket whose board Status is not the ledger's (board None = the card is not on the board), and board-only tickets (listed, never ordered).
    A board entry that is not {"status": text} is left out of the differences."""
    def status(t):
        b = board.get(t)
        return b.get("status") if isinstance(b, dict) else None
    out = [{"ticket": t, "ledger": s, "board": status(t), "kind": "fix"} for t, s in sorted(want.items()) if status(t) != s]
    out += [{"ticket": t, "ledger": None, "board": status(t), "kind": "board_only"} for t in sorted(board) if t not in want and isinstance(board[t], dict)]
    return out


def run_daily(con, board, github_events, day, now):
    """One run a day. board: {ticket: {"status": text}} or None; github_events: the envelopes GitHub holds (list) or None; day: 'YYYY-MM-DD' (Dubai).
    -> {"board": "checked"|"not checked", "diffs": [...], "orders": n, "github": "checked"|"not checked", "taken_in": [event ids], "alerts": [{"to": [roles], "event_id"}], "not_checked": [{"item", "why"}]}.
    The same day twice orders and takes in nothing twice."""
    out = {"board": "not checked", "diffs": [], "orders": 0, "github": "not checked", "taken_in": [], "alerts": [], "not_checked": []}
    if board is not None and not isinstance(board, dict):
        out["not_checked"].append({"item": "board", "why": "the board read is not a dict"})
        board = None
    if board is not None:
        bad = []
        want = ledger_status(con, bad)
        out["not_checked"] += [{"item": b["ticket"], "why": b["why"]} for b in bad]
        for t, b in sorted(board.items(), key=lambda kv: str(kv[0])):
            if not isinstance(b, dict) or not isinstance(b.get("status"), str):
                out["not_checked"].append({"item": str(t), "why": "the board entry has no status text"})
        skip = {x["item"] for x in out["not_checked"]}      # a not-checked ticket gets no order and no listing as a difference
        board = {t: b for t, b in board.items() if isinstance(b, dict) and isinstance(b.get("status"), str)}
        out["board"], out["diffs"] = "checked", compare({t: v for t, v in want.items() if t not in skip}, board)
        for d in out["diffs"]:
            if d["kind"] == "fix":
                key = f"BOARD_SET:{d['ticket']}:status:{day}"
                n = con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key = ?", (key,)).fetchone()[0]
                ledger.outbox_put(con, d["ticket"], "BOARD_SET", {"field": "status", "value": d["ledger"]}, key, now)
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
