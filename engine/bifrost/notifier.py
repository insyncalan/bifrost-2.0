"""1792 P0 C3 piece 1: the one send path for a rule flag.
notify() sends one message to the ticket's lead, writes one ledger note (an outbox row) and dedupes by ticket, lead, reason and Dubai day.
A failed send is escalated to Jarvis and Wanda; the original note stays 'pending'. A flag with no lead sends nothing (the digest is piece 2).
The sender is injected: sender(to, text, key) raises on failure. Message text = the reason and the ticket id (+ the caller's deadline text, no fixed words here).
LIMIT: a live sender is NOT CHECKED; piece 2 (rework notice, daily cut, digest) is not here."""
import datetime
import hashlib
import json
from zoneinfo import ZoneInfo

from . import ledger

ESCALATE_TO = ("Jarvis", "Wanda")


def _day(now):
    return datetime.datetime.fromtimestamp(now, ZoneInfo("Asia/Dubai")).strftime("%Y-%m-%d")


def _put(con, ticket, kind, payload, key, now):
    """-> True when the row is new."""
    n = con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key = ?", (key,)).fetchone()[0]
    ledger.outbox_put(con, ticket, kind, payload, key, now)
    return n == 0


def _text(ticket, reason, deadline=None):
    return " ".join(x for x in (str(reason), str(ticket), deadline) if x)


def _send(con, sender, to, text, key, now):
    try:
        sender(to, text, key)
    except Exception:      # any sender failure leaves the row pending
        return False
    con.execute("UPDATE outbox SET status = 'sent', attempts = attempts + 1, updated_ts = ? WHERE idem_key = ?", (now, key))
    return True


def notify(con, flag, now, sender, deadline=None):
    """flag = {ticket, reason, lead}. -> {status: sent|duplicate|failed|no_lead}."""
    ticket, reason, lead = str(flag["ticket"]), flag["reason"], flag.get("lead")
    if not lead:
        return {"status": "no_lead"}
    h = hashlib.sha256(str(reason).encode()).hexdigest()[:12]
    key = f"NOTIFY:{ticket}:{lead}:{h}:{_day(now)}"
    if not _put(con, ticket, "NOTIFY", {"lead": lead, "reason": reason, "deadline": deadline}, key, now):
        return {"status": "duplicate"}
    text = _text(ticket, reason, deadline)
    if _send(con, sender, lead, text, key, now):
        return {"status": "sent"}
    for to in ESCALATE_TO:
        ekey = f"{key}:ESC:{to}"
        _put(con, ticket, "NOTIFY_ESCALATION", {"to": to, "lead": lead, "reason": reason}, ekey, now)
        _send(con, sender, to, text, ekey, now)
    return {"status": "failed"}
