"""W9-1: the daily drift check, the board against the ledger (not hourly). Direction (design, "The ledger"): the ledger decides and GitHub follows.
A board that differs is FIXED by an order for Dum-E (outbox, one key per ticket, field and day, so a retry never doubles); a GitHub event the ledger never took in is put in the inbox and
alerted, never lost; the ledger is never overwritten. A read that failed (None) is "not checked", never a pass. This module reads the ledger and compares plain data: it makes no GitHub call
and reads no clock (the caller gives the day and the time)."""
import json
from pathlib import Path

from . import ledger

STATUS = {k: v for k, v in json.loads((Path(__file__).resolve().parent.parent.parent / "rules" / "transitions.json").read_text())["states"].items() if k != "none"}      # "4R" -> "4 Rework"


def ledger_status(con):
    """{ticket: the board's Status text} from ticket_state (read only)."""
    out = {}
    for r in con.execute("SELECT ticket, stage, sub_state FROM ticket_state ORDER BY ticket"):
        out[r["ticket"]] = STATUS["4R"] if r["sub_state"] == "Rework" else STATUS[str(r["stage"])]
    return out


def compare(want, board):
    """-> the differences, in ticket order: a ticket whose board Status is not the ledger's (board None = the card is not on the board), and board-only tickets (listed, never ordered)."""
    out = [{"ticket": t, "ledger": s, "board": board.get(t, {}).get("status"), "kind": "fix"} for t, s in sorted(want.items()) if board.get(t, {}).get("status") != s]
    out += [{"ticket": t, "ledger": None, "board": b.get("status"), "kind": "board_only"} for t, b in sorted(board.items()) if t not in want]
    return out


def run_daily(con, board, github_events, day, now):
    """One run a day. board: {ticket: {"status": text}} or None; github_events: the envelopes GitHub holds (list) or None; day: 'YYYY-MM-DD' (Dubai).
    -> {"board": "checked"|"not checked", "diffs": [...], "orders": n, "github": "checked"|"not checked", "taken_in": [event ids]}. The same day twice orders and takes in nothing twice."""
    out = {"board": "not checked", "diffs": [], "orders": 0, "github": "not checked", "taken_in": []}
    if board is not None:
        out["board"], out["diffs"] = "checked", compare(ledger_status(con), board)
        for d in out["diffs"]:
            if d["kind"] == "fix":
                n = con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key = ?", (f"BOARD_SET:{d['ticket']}:status:{day}",)).fetchone()[0]
                ledger.outbox_put(con, d["ticket"], "BOARD_SET", {"field": "status", "value": d["ledger"]}, f"BOARD_SET:{d['ticket']}:status:{day}", now)
                out["orders"] += 1 - n
    if github_events is not None:
        out["github"] = "checked"
        for e in github_events:
            eid = f"{e['source']}:{e['source_id']}"
            if not con.execute("SELECT 1 FROM event_log WHERE event_id = ? UNION SELECT 1 FROM inbox WHERE event_id = ?", (eid, eid)).fetchone():
                ledger.inbox_put(con, eid, e, now)
                out["taken_in"].append(eid)
    return out
