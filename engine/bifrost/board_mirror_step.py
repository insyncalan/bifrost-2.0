"""P10 D7, the board mirror executor. run(ledger, transport, now): for each ticket and board field the newest BOARD_SET order (drift.py) whose value is not already the one in state.board
is sent once as project.field.set (requester ledger_sync, gh_dume.DumeGh.field_set); on ok it is recorded as BOARD_MIRRORED(field, value, written_ts = the transport reply time).
An order whose item_id is not PVTI_ and letters, digits, - or _ is never sent either. An order without item_id (drift.py makes none: the board read must add it) is never sent: 'not mirrored: no item_id for <ticket>'; the item id is never the ticket number.
A failed send records nothing (the next run sends again); an unknown field is never sent. The only board write is that op. The network is the transport's part (a fake in tests)."""
import json
import re

from . import dume, gh_dume, sweep


ITEM_ID = re.compile(r"PVTI_[A-Za-z0-9_-]+")      # a Projects v2 item id; anything else is never sent


def _orders(ledger):
    """-> [(ticket, field, value, item_id or None)] of the newest BOARD_SET per (ticket, field), in event order. Read-only."""
    con = sweep.open_read_only(ledger)
    try:
        newest = {}
        for t, b in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'BOARD_SET' ORDER BY id"):
            e = json.loads(b)
            newest[(t, e.get("field"))] = e
        return [(t, f, e.get("value"), e.get("item_id")) for (t, f), e in newest.items()]
    finally:
        con.close()


def run(ledger, transport, now, repo=next(iter(gh_dume.REPOS))):
    said, sent = [], 0
    gw, gh = dume.Gateway(ledger, now=lambda: now), gh_dume.DumeGh(transport)
    try:
        for t, field, value, item in _orders(ledger):
            if field not in dume.BOARD_FIELDS:
                said.append("ticket %s: field %r is not one the mirror writes: not sent" % (t, str(field)[:40]))
                continue
            if not isinstance(item, str) or not item.strip():
                said.append("not mirrored: no item_id for %s" % (t,))
                continue
            if not ITEM_ID.fullmatch(item):
                said.append("not mirrored: item_id is not a project item id (PVTI_...) for %s" % (t,))
                continue
            if ((gw.state(t) or {}).get("board") or {}).get(field, {}).get("value") == value:
                continue
            try:
                ts = gh.field_set(repo, str(item), field, value)
            except gh_dume.DumeGhError as e:
                said.append("ticket %s %s: %s" % (t, field, str(e)[:150]))
                continue
            got = gw.append({"ticket": t, "seq": gw.last_seq(t) + 1, "source": "engine", "source_id": "mirror:%s:%s:%s:%d" % (t, field, value, ts),
                             "event": {"kind": "BOARD_MIRRORED", "field": field, "value": value, "written_ts": ts}, "actor": "dume-bot", "role": "Engine", "ts": now})
            sent += 1
            if got["status"] not in ("accepted", "duplicate"):
                said.append("ticket %s %s: sent, not recorded: %s" % (t, field, str(got.get("reason"))[:150]))
    finally:
        gw.close()
    return {"exit": 2 if said else 0, "sent": sent, **({"said": "; ".join(said)[:500]} if said else {})}
