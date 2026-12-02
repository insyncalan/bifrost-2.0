"""P0 piece 2 (AP3, AP4): the board Team field and the Released Status value.
queue_team(): assigning a builder queues ONE BOARD_SET order {field: 'team', value: <builder>} (key BOARD_SET:<ticket>:team:<builder>, so the same assignment twice is one order). The Team option id comes from the caller's options ({'team': {text: option id}}), the field id from field_ids['team']; both NOT CHECKED against the live board: never guessed, never hard-coded; a missing one is a refused row with its reason (board_writer).
queue_team is NOT WIRED: no file of engine/bifrost or tools calls it, only tests do. The builder assignment that exists (tools/builder_assign_tick.py, bifrost/builder_assign.py) writes the row field `builder` in the KV and sends one notifier line; it queues no board order, and `board_apply --kv --apply` (the KV side of the board orders) is not built. So AP3 is met as a unit call only, and stays open until a row wires it.

Released: the Status text '6 Released' is already in the ledger's status list (drift.STATUS), so the stage-6 move queues it (board_queue). The board needs an option for it. missing_status_options(options) lists every Status text that has no option id; it is NOT WIRED: nothing calls it, only tests. What refuses today is board_writer: a row whose Status text has no option id in the options file is a failed pending row with its reason, nothing sent for it. Creating the option on the live board is NOT CHECKED (Dum-E, Alan's board)."""
from . import drift, ledger


def queue_team(con, ticket, builder, now):
    """-> True when a new order was put; False for an empty builder name or an order already there."""
    if not isinstance(builder, str) or not builder.strip():
        return False
    builder = builder.strip()
    before = con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
    ledger.outbox_put(con, ticket, "BOARD_SET", {"field": "team", "value": builder}, "BOARD_SET:%s:team:%s" % (ticket, builder), now)
    return con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] > before


def missing_status_options(status_options):
    """The Status texts of the ledger that have no option id in {text: option id}, in stage order."""
    have = status_options if isinstance(status_options, dict) else {}
    return [t for t in drift.STATUS.values() if not isinstance(have.get(t), str) or not have.get(t)]
