"""P0 (C11): a ledger move queues its board order in the SAME step (the same transaction as the event). Piece 1.
queue_move() is called by ledger.submit inside its transaction after the ticket_state row is written. It puts ONE BOARD_SET order {field: 'status', value: <board text>} in the outbox when the board Status text of the ticket changed.
The idempotency key is BOARD_SET:<ticket>:status:seq<N> (N = the ledger sequence of the move), so the same move twice (a duplicate event, a replay) is one order. Nothing is sent here: board_writer.send_pending sends, behind its injected client (shadow first: a dry run calls nothing).
The daily drift check stays as the check that alerts and repairs (its own key per day). No clock: the caller gives `now`."""
from . import drift, ledger


def status_text(stage, sub_state):
    return drift.STATUS["4R"] if sub_state == "Rework" else drift.STATUS.get(str(stage))


def queue_move(con, ticket, seq, prev_text, stage, sub_state, now):
    """-> True when an order was put (a new one), False when the Status text did not change or the order is already there, "alert" when the stage has NO Status text (unknown or missing): never silent, a BOARD_ALERT record is put (key BOARD_ALERT:<ticket>:status:seq<N>, once) and the hourly check tells it.
    The ledger move itself stands (the ledger decides); prev_text None = the first move of a new ticket, its Status order is queued in the same transaction."""
    text = status_text(stage, sub_state)
    if text is None:
        ledger.outbox_put(con, ticket, "BOARD_ALERT", {"field": "status", "why": "no board Status text for stage %r sub_state %r" % (stage, sub_state), "seq": seq}, "BOARD_ALERT:%s:status:seq%d" % (ticket, seq), now)
        return "alert"
    if text == prev_text:
        return False
    before = con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    ledger.outbox_put(con, ticket, "BOARD_SET", {"field": "status", "value": text}, "BOARD_SET:%s:status:seq%d" % (ticket, seq), now)
    return con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] > before
