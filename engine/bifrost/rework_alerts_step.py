"""P7-08 / P7-09 tick step: the Rework rows of ticket_state go through rework.alerts and each alert key is sent to the recipient rework.alerts names ONCE.
Rework row = ticket_state sub_state 'rework' (the same test as tick.queue_again_orders). hold_since = the epoch second the ledger stores in the row's hold, read as UTC.
The message is one envelope queued for Dum-E (dume.queue_out); its event id (source 'rework-alerts' + the key) makes a second tick with the same state a 'duplicate': nothing new.
The key holds what the alert is about: ticket + hold_since (24 h), count + the set of tickets (over the limit). A changed state is a new key and is sent again."""
import datetime
import hashlib
import json

from . import dume, rework, sweep


def rework_rows(ledger):
    con = sweep.open_read_only(ledger)
    try:
        out = []
        for t, work, b in con.execute("SELECT ticket, work_state, state FROM ticket_state WHERE sub_state = 'rework' ORDER BY ticket").fetchall():
            st = json.loads(b)
            row = {"ticket": t, "work": work}
            if work == "hold":
                since = (st.get("hold") or st.get("held") or {}).get("since")
                row["hold_since"] = datetime.datetime.fromtimestamp(since, datetime.timezone.utc).isoformat() if isinstance(since, (int, float)) else str(since)
            out.append(row)
        return out
    finally:
        con.close()


def key_of(alert, rows):
    if alert["event"] == "REWORK_QUEUE_OVER_LIMIT":
        tickets = ",".join(r["ticket"] for r in rows)
        return "%s:%d:%s" % (alert["event"], alert["count"], hashlib.sha256(tickets.encode()).hexdigest()[:8])
    since = next((r.get("hold_since") for r in rows if r["ticket"] == alert["ticket"]), None)
    return "%s:%s:%s" % (alert["event"], alert["ticket"], since)


def rework_alerts_step(ledger, now):
    """-> None when nothing new was queued, else {"exit", "queued": n}."""
    rows = rework_rows(ledger)
    alerts = rework.alerts(rows, datetime.datetime.fromtimestamp(now, datetime.timezone.utc)) if rows else []
    queued = 0
    for a in alerts:
        ticket = a.get("ticket") or rows[0]["ticket"]               # the over-limit alert names no ticket: the first Rework ticket carries it (OPEN QUESTION)
        env = {"ticket": ticket, "source": "rework-alerts", "source_id": key_of(a, rows), "event": dict(a, kind=a["event"]), "stage": 4, "actor": "rework-alerts", "role": "Sweep", "ts": now}
        queued += dume.queue_out(ledger, env, now) == "queued"
    return {"exit": 0, "queued": queued} if queued else None
