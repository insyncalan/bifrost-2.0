"""1792 P0 C3 piece 1: the one send path for a rule flag.
notify() sends one message to the ticket's lead, writes one ledger note (an outbox row) and dedupes by ticket, lead, reason and Dubai day.
A failed send is escalated to Jarvis and Wanda (text marked 'send failed'); the original note stays 'pending' and the next call tries it again. A flag with no lead sends nothing (the digest is piece 2).
The sender is injected: sender(to, text, key) raises on failure. Message text = the reason and the ticket id (+ the caller's deadline text, no fixed words here).
piece 2: digest() sends Jarvis one message a day with the last day's escalations and the no-lead flags. LIMIT: a live sender is NOT CHECKED.
LIMIT: if the ledger is down for both the status UPDATE and the sent-marker row after a good send, nothing records the send and the lead gets the same message again on the next call."""
import datetime
import hashlib
import json
import re
from zoneinfo import ZoneInfo

from . import db, ledger

ESCALATE_TO = ("Jarvis", "Wanda")
SEND_WINDOW = 600      # row 2192: seconds. The cron run is killed at 540 s; a SENDING marker younger than this is a send that may still be going out (or was killed after it): not sent again inside it

# The notifier's own file holds the outbox and nothing else: the same columns, checks and index as migration 0002.
_OUTBOX_DDL = """
CREATE TABLE IF NOT EXISTS outbox (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket      TEXT    NOT NULL,
  kind        TEXT    NOT NULL,
  payload     TEXT    NOT NULL CHECK (json_valid(payload)),
  idem_key    TEXT    NOT NULL UNIQUE,
  status      TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'sent', 'failed')),
  attempts    INTEGER NOT NULL DEFAULT 0,
  created_ts  INTEGER NOT NULL,
  updated_ts  INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS outbox_status ON outbox (status, id);
"""


def open_outbox(path):
    """Open (or make) the notifier file with the outbox table only; safe to call again. A file made earlier by the full migrations keeps its extra empty tables and works the same."""
    con = db.connect(path)
    con.execute("BEGIN IMMEDIATE")
    try:
        for stmt in _OUTBOX_DDL.split(";"):
            if stmt.strip():
                con.execute(stmt)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        con.close()
        raise
    return con


def _day(now):
    return datetime.datetime.fromtimestamp(now, ZoneInfo("Asia/Dubai")).strftime("%Y-%m-%d")


def _put(con, ticket, kind, payload, key, now):
    """-> 'new' for a new row, else the status of the row that is there ('pending' or 'sent')."""
    r = con.execute("SELECT status FROM outbox WHERE idem_key = ?", (key,)).fetchone()
    ledger.outbox_put(con, ticket, kind, payload, key, now)
    if r is None:
        return "new"
    if r[0] == "pending" and con.execute("SELECT 1 FROM outbox WHERE idem_key = ?", (key + ":SENT",)).fetchone():
        return "sent"      # the send went out, only the status update failed: never send it again
    return r[0]


def _text(ticket, reason, deadline=None):
    return " ".join(x for x in (str(reason), str(ticket), deadline) if x)


def failed_result(r):
    """True when a sender's return value says the send failed: False, or a dict with status error/failed/not sent or ok False. None (a sender that only raises on failure) is not a failure here."""
    if r is False:
        return True
    if isinstance(r, dict):
        return r.get("ok") is False or str(r.get("status", "")).lower() in ("error", "failed", "failure", "not sent", "not_sent")
    return False


def _send(con, sender, to, text, key, now):
    """One attempt: attempts counts every try; the row turns 'sent' only when the sender did not raise and did not return a failure (False or an error status dict). A ledger failure after a good send does not undo it."""
    ok = True
    try:
        ok = not failed_result(sender(to, text, key))
    except Exception:      # any sender failure leaves the row pending
        ok = False
    try:
        con.execute("UPDATE outbox SET status = ?, attempts = attempts + 1, updated_ts = ? WHERE idem_key = ?", ("sent" if ok else "pending", now, key))
    except Exception:
        if ok:   # record the good send in its own row so the pending row is treated as sent
            try:
                ledger.outbox_put(con, "ledger", "NOTIFY_SENT_MARK", {"key": key}, key + ":SENT", now)
            except Exception:
                pass
    return ok


def _escalate(con, sender, ticket, key, text, now, why, lead=None, reason=None):
    """Both ESCALATE_TO get the text with a failure marker; a ledger error never stops the send. -> (sent to, failed to)."""
    done, bad = [], []
    for to in ESCALATE_TO:
        ekey = f"{key}:ESC:{to}"
        try:
            st = _put(con, ticket, "NOTIFY_ESCALATION", {"to": to, "lead": lead, "reason": reason if reason is not None else why}, ekey, now)
        except Exception:
            st = "new"
        if st == "sent":
            done.append(to)
            continue
        (done if _send(con, sender, to, f"send failed ({why}): {text}", ekey, now) else bad).append(to)
    return done, bad


def _blank(x):
    return x is None or not str(x).strip()


def notify(con, flag, now, sender, deadline=None, key=None, once=False):
    """flag = {ticket, reason, lead}; deadline is required; key (optional) replaces the reason hash in the dedupe key, so one ticket and day sends once whatever the reason text. -> {status: sent|duplicate|sending|failed|no_lead|invalid}. A pending row (an earlier failed send) is tried again; a sent row is a duplicate.
    once=True (row 2192, at least once and not twice): the key carries NO Dubai day, and a SENDING marker (its own row, kind NOTIFY_SENDING, written BEFORE the send) turns sent/failed after it; a pending row whose marker is still SENDING and younger than SEND_WINDOW is not sent again
    (status 'sending': the send may have gone out before a kill); an older one is sent ONCE more. A send that failed (the sender raised or answered a failure) clears the marker: it is tried again at once, as before."""
    ticket, reason, lead = str(flag.get("ticket")), flag.get("reason"), flag.get("lead")
    day = _day(now)
    if _blank(flag.get("ticket")) or _blank(reason) or _blank(deadline):
        h = hashlib.sha256(repr((ticket, reason, deadline)).encode()).hexdigest()[:12]
        done, bad = _escalate(con, sender, ticket, f"INVALID:{ticket}:{h}:{day}", f"{ticket} {reason or ''} {deadline or ''}".strip(), now, "flag without ticket, reason or deadline")
        return {"status": "invalid", "escalated": done, "escalation_failed": bad}
    h = hashlib.sha256(str(reason).encode()).hexdigest()[:12]
    if _blank(lead):   # Q1: no owner -> no message to a lead; the daily digest to Jarvis lists it
        try:
            _put(con, ticket, "NOTIFY_NOLEAD", {"reason": reason}, f"NOLEAD:{ticket}:{h}:{day}", now)
        except Exception:
            pass
        return {"status": "no_lead"}
    lead = str(lead).strip()
    key = f"NOTIFY:{ticket}:{lead}:{key or h}" + ("" if once else f":{day}")
    text = _text(ticket, reason, deadline)
    try:
        st = _put(con, ticket, "NOTIFY", {"lead": lead, "reason": reason, "deadline": deadline}, key, now)
    except Exception:      # ledger write failed: nothing was sent to the lead; the flag is escalated, not lost
        done, bad = _escalate(con, sender, ticket, key, text, now, f"{lead}, ledger write failed", lead, reason)
        return {"status": "failed", "escalated": done, "escalation_failed": bad}
    if st == "sent":
        return {"status": "duplicate"}
    if once:
        mkey = key + ":SENDING"
        m = con.execute("SELECT status, updated_ts FROM outbox WHERE idem_key = ?", (mkey,)).fetchone()
        if m is not None and m[0] == "pending" and now - m[1] < SEND_WINDOW:
            return {"status": "sending"}
        _put(con, ticket, "NOTIFY_SENDING", {"lead": lead, "deadline": deadline}, mkey, now)
        con.execute("UPDATE outbox SET status = 'pending', attempts = attempts + 1, updated_ts = ? WHERE idem_key = ?", (now, mkey))      # the marker, BEFORE the send
        ok = _send(con, sender, lead, text, key, now)      # a kill inside the sender (BaseException) leaves the marker pending
        con.execute("UPDATE outbox SET status = ?, updated_ts = ? WHERE idem_key = ?", ("sent" if ok else "failed", now, mkey))
        if ok:
            return {"status": "sent"}
    elif _send(con, sender, lead, text, key, now):
        return {"status": "sent"}
    done, bad = _escalate(con, sender, ticket, key, text, now, lead, lead, reason)
    return {"status": "failed", "escalated": done, "escalation_failed": bad}


_SHA_TAIL = re.compile(r" Original body kept \(sha [0-9a-f]{8}\)\.\Z")


def escalate_ready_fix(con, ticket, text, now, sender, key=None):
    """Row 1884 AP7: the same text to EACH of ESCALATE_TO, once per (ticket, key, Dubai day) and recipient; key defaults to a hash of the text without its body sha, so one ticket, one code list and one day send once. A sent row is a duplicate (no resend); a failed send leaves its row pending and the next call tries only that recipient again.
    -> {status: sent|duplicate|failed, sent: [to ...], pending: [to ...]}; sent = every recipient has the note (now or before), 'duplicate' = nothing went out this call, 'failed' = at least one recipient is still pending. A ledger error counts as pending and sends nothing."""
    day = _day(now)
    k = key or hashlib.sha256(_SHA_TAIL.sub(".", str(text)).encode()).hexdigest()[:12]      # the body sha of the FAILED text is left out: a changed body with the same codes is the same note
    done, bad, went = [], [], 0
    for to in ESCALATE_TO:
        ekey = f"READYFIX:{ticket}:{to}:{k}:{day}"
        try:
            st = _put(con, str(ticket), "NOTIFY_READY_FIX", {"to": to, "reason": text}, ekey, now)
        except Exception:
            bad.append(to)
            continue
        if st == "sent":
            done.append(to)
        elif _send(con, sender, to, text, ekey, now):
            done.append(to)
            went += 1
        else:
            bad.append(to)
    return {"status": "failed" if bad else ("sent" if went else "duplicate"), "sent": done, "pending": bad}


def digest(con, now, sender):
    """One message a day to Jarvis: the escalations and no-lead flags of the last 24 h, one line each (ticket, reason). -> {status: sent|duplicate|failed|empty}."""
    rows = con.execute("SELECT ticket, kind, payload FROM outbox WHERE kind IN ('NOTIFY_ESCALATION', 'NOTIFY_NOLEAD') AND created_ts > ? AND created_ts <= ? ORDER BY id",
                       (now - 86400, now)).fetchall()
    seen, lines = set(), []
    for r in rows:
        line = _text(r["ticket"], json.loads(r["payload"])["reason"])
        if line not in seen:
            seen.add(line)
            lines.append(line)
    if not lines:
        return {"status": "empty"}
    key = f"DIGEST:{_day(now)}"
    text = "\n".join(lines)
    try:
        st = _put(con, "digest", "NOTIFY_DIGEST", {"lines": lines}, key, now)
    except Exception:
        st = "new"
    if st == "sent":
        return {"status": "duplicate"}
    if _send(con, sender, "Jarvis", text, key, now):
        return {"status": "sent"}
    # a failed digest stays pending (tried again by the next call); Wanda gets one escalation, kept under its own kind so no digest line is made of it
    ekey = f"{key}:ESC:Wanda"
    try:
        est = _put(con, "digest", "NOTIFY_DIGEST_ESC", {"to": "Wanda", "reason": "digest"}, ekey, now)
    except Exception:
        est = "new"
    if est == "sent":
        return {"status": "failed", "escalated": ["Wanda"], "escalation_failed": []}
    ok = _send(con, sender, "Wanda", f"send failed (Jarvis digest): {text}", ekey, now)
    return {"status": "failed", "escalated": ["Wanda"] if ok else [], "escalation_failed": [] if ok else ["Wanda"]}
