"""W8-1: the ticket panel is the event list of the ticket: one row per ledger event, in ledger order: event, head, result, time (Dubai).
The old sections are not rebuilt (design, Logging). Reads the ledger table event_log only; writes nothing."""
import json
import sqlite3

from . import db

NC = "not checked"


def build_events(rows):
    """[{event, head, result, time}] for rows in ledger order, or "no events". A row that is not a record, or has no event name, shows event and result "not checked"; this never raises."""
    out = []
    for r in rows:
        try:
            kind = r["kind"]
            if not isinstance(kind, str) or not kind:
                raise ValueError
            res = r["result"]
            if res is None:
                body = json.loads(r["body"]) if isinstance(r["body"], str) else r["body"]
                res = body.get("result") if isinstance(body, dict) else None
            out.append(dict(event=kind, head=r["head"], result=res or None, time=r["time_dubai"]))
        except (TypeError, KeyError, ValueError, IndexError):
            out.append(dict(event=NC, head=None, result=NC, time=None))
    return out or "no events"


def ticket_panel(source, ticket):
    """The events of one ticket from the ledger (event_log), in the ticket's sequence order. `source` is a connection or a database path."""
    con = source if isinstance(source, sqlite3.Connection) else db.connect(str(source))
    con.row_factory = sqlite3.Row
    return build_events(con.execute("SELECT kind, body, head, result, time_dubai FROM event_log WHERE ticket = ? ORDER BY seq", (str(ticket),)).fetchall())
