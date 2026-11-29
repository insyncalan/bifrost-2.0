"""P0 (plan R8, goal G11, ticket 1796): the red marker. A ticket sent back at Build hour 5 gets BUILD_STOPPED with a `red` {hour, reason} in its body (the ledger), a BOARD_SET order
{field: marker, value: red} in the outbox (the board, sent by board_writer) and a chip on the Pipeline page (panel.chip). A passing BUILD_ENTRY_CHECKED after it clears all three:
red is never stored apart from the ledger, it is read from it (the last BUILD_STOPPED with `red` that no later passing BUILD_ENTRY_CHECKED follows), and the board gets {marker: clear}.
Shadow first (plan O8): this only writes the ledger and the outbox; sending is board_writer's. NOT CHECKED: the real board field and option ids."""
from . import build_progress, ledger

ROLE = "Engine"


def _env(ticket, sid, event, ts):
    return {"ticket": ticket, "source": "red-marker", "source_id": sid, "event": event, "actor": "engine", "role": ROLE, "ts": ts}


def _order(con, ticket, value, seq, now):
    ledger.outbox_put(con, ticket, "BOARD_SET", {"field": "marker", "value": value}, "BOARD_SET:%s:marker:%s:%s" % (ticket, value, seq), now)


def send_back(con, ticket, hour, got, ts, now):
    """The sweep sends a ticket back (got = build_progress.step result). -> None when got is not a stop; else the ledger.submit result of BUILD_STOPPED. At RED_HOUR the event carries `red`
    and the board order is queued in the same call."""
    if not isinstance(got, dict) or got.get("action") != "stop":
        return None
    red = build_progress.red_flag(hour, got)
    ev = {"type": "BUILD_STOPPED", "result": "fail"}
    if red:
        ev["red"] = red
    out = ledger.submit(con, _env(str(ticket), "stop:%s:%s:%s" % (ticket, hour, ts), ev, ts), now)
    if red and out["status"] == "accepted":
        _order(con, str(ticket), "red", out["seq"], now)
    return out


def enter_build(con, ticket, ts, now, result="pass"):
    """The ticket re-enters Build: BUILD_ENTRY_CHECKED with `result`. A pass clears a red flag (board order {marker: clear} queued when it was red)."""
    ticket = str(ticket)
    was = is_red(con, ticket)
    out = ledger.submit(con, _env(ticket, "enter:%s:%s" % (ticket, ts), {"type": "BUILD_ENTRY_CHECKED", "result": result}, ts), now)
    if was and result == "pass" and out["status"] == "accepted":
        _order(con, ticket, "clear", out["seq"], now)
    return out


def red_tickets(con):
    """The tickets that are red now, sorted, read from event_log."""
    import json
    state = {}
    for r in con.execute("SELECT ticket, kind, body, result FROM event_log WHERE kind IN ('BUILD_STOPPED', 'BUILD_ENTRY_CHECKED') ORDER BY ticket, seq"):
        if r["kind"] == "BUILD_STOPPED":
            try:
                body = json.loads(r["body"])
            except (TypeError, ValueError):
                body = None
            state[r["ticket"]] = isinstance(body, dict) and isinstance(body.get("red"), dict)
        elif r["result"] == "pass":
            state[r["ticket"]] = False
    return sorted(t for t, red in state.items() if red)


def is_red(con, ticket):
    return str(ticket) in red_tickets(con)
