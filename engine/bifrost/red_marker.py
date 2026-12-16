"""P0 (plan R8, goal G11, ticket 1796): the red marker. A ticket sent back at Build hour 5 gets BUILD_STOPPED with a `red` {hour, reason} in its body (the ledger), a BOARD_SET order
{field: marker, value: red} in the outbox (the board, sent by board_writer) and a chip on the Pipeline page (panel.chip). A passing BUILD_ENTRY_CHECKED after it clears all three:
red is never stored apart from the ledger, it is read from it (the last BUILD_STOPPED with `red` that no later passing BUILD_ENTRY_CHECKED follows), and the board gets {marker: clear}.
Shadow first (plan O8): this only writes the ledger and the outbox; sending is board_writer's. NOT CHECKED: the real board field and option ids."""
from . import ledger, notifier

ROLE = "Engine"


def _env(ticket, sid, event, ts):
    return {"ticket": ticket, "source": "red-marker", "source_id": sid, "event": event, "actor": "engine", "role": ROLE, "ts": ts}


def queue_order(con, ticket, value, seq, now):
    """Queue ONE board order {field: marker, value: red|clear} with the key BOARD_SET:<ticket>:marker:<value>:<seq>. Any other value raises ValueError. -> True for a new row, False when the key is already there (INSERT OR IGNORE)."""
    if value not in ("red", "clear"):
        raise ValueError("marker value %r is not red or clear" % (value,))
    key = "BOARD_SET:%s:marker:%s:%s" % (ticket, value, seq)
    new = con.execute("SELECT 1 FROM outbox WHERE idem_key = ?", (key,)).fetchone() is None
    ledger.outbox_put(con, ticket, "BOARD_SET", {"field": "marker", "value": value}, key, now)
    return new


_order = queue_order


def open_box(path):
    """Open (or make) the outbox-only file of notifier.open_outbox that holds the marker orders (the file the sweep tick queues into and board_apply sends from)."""
    return notifier.open_outbox(path)


def box_rows(con):
    """The BOARD_SET rows of an outbox file, oldest first, as [{id, ticket, kind, payload}] (read only)."""
    return [dict(r) for r in con.execute("SELECT id, ticket, kind, payload FROM outbox WHERE kind = 'BOARD_SET' ORDER BY id")]


def red_tickets(con, before=None):
    """The tickets that are red now, sorted, read from event_log. before: only the events of a ticket with seq below this number (the state just before that event)."""
    import json
    state = {}
    for r in con.execute("SELECT ticket, seq, kind, body, result FROM event_log WHERE kind IN ('BUILD_STOPPED', 'BUILD_ENTRY_CHECKED') ORDER BY ticket, seq"):
        if before is not None and r["seq"] >= before:
            continue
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


def stopped_tickets(con):
    """Row 1812 (plan C12, read only): the tickets whose last BUILD_STOPPED has no later passing BUILD_ENTRY_CHECKED, as [(ticket, time of that stop)], oldest stop first (ties by ticket).
    A failed entry check does not re-enter a ticket, so it stays listed. A ledger that could not be read gives "not checked", never an empty list (an empty list means: read, nothing stopped)."""
    try:
        state = {}
        for r in con.execute("SELECT ticket, kind, ts, result FROM event_log WHERE kind IN ('BUILD_STOPPED', 'BUILD_ENTRY_CHECKED') ORDER BY ticket, seq"):
            if r["kind"] == "BUILD_STOPPED":
                state[r["ticket"]] = r["ts"]
            elif r["result"] == "pass":
                state.pop(r["ticket"], None)
        return sorted(state.items(), key=lambda kv: (kv[1], kv[0]))
    except Exception:
        return "not checked"
