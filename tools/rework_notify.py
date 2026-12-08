#!/usr/bin/env python3
"""G11 row 1971 piece (c): the consumer of the REWORK_JOB rows that tools/rework_tick.py writes to the outbox-only file. Each open job (payload closed_at empty or absent) reaches its lead ONCE per ticket and head,
as one notifier.notify message; a repeat run, on the same day or a later one, tells nobody twice (a sent NOTIFY row for the ticket, lead and head is the record).

  python3 tools/rework_notify.py --outbox FILE [--apply]     (no --apply: dry, prints `would send to <lead>: <text>`, writes nothing, sends nothing)

The file is read read-only (exit_tick.open_regular first). --apply sends only through an injected sender and connection: main(argv, sender=, con=); with neither it writes nothing, exit 2 NOT CHECKED.
Exit: 0 done (or nothing to do), 2 NOT CHECKED: the outbox cannot be read, a job row cannot be read, a send failed, or --apply has no sender and connection (a failed send is tried again next run).
LIMIT: a live sender and the cron line are NOT CHECKED, nothing here is installed."""
import argparse
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import notifier  # noqa: E402
from exit_tick import open_regular, safe_line  # noqa: E402
import rework_tick  # noqa: E402

MESSAGE = "rework job, the checks failed on: %s. Fix it and push a new head."      # the message text; the notifier appends the ticket id and the failed head (8 characters)
LEAD_NOTE = " Lead: %s."      # row 2192: the notice names its lead (every notice goes to one person), after the message
HEAD = re.compile(r"[0-9a-f]{8}\Z")
LEAD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
MAX_SEND_CALLS = 12      # sender calls of ONE run: at most 12 x 30 s = 360 s, under the cron timeout of 540 s (a failed send is 3 calls: the lead, Jarvis, Wanda)
UNREAD = "unread"      # tickets= this: the ticket state could not be read; a dry run goes on, --apply sends nothing
STAGE_DONE = 5      # a ticket at this engine stage or later has no rework to tell about


def _read(path):
    """([(ticket, head8, lead, failing)], {(ticket, lead, head8) already sent}, [NOT CHECKED lines]) of the open REWORK_JOB rows, read only. A file that cannot be read raises OSError or sqlite3.Error."""
    os.close(open_regular(path, os.O_RDONLY))
    con = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve(), uri=True)
    try:
        rows = con.execute("SELECT ticket, idem_key, payload FROM outbox WHERE kind = ? ORDER BY id", (rework_tick.JOB_KIND,)).fetchall()
        sent = {(t, k) for t, k in con.execute("SELECT ticket, idem_key FROM outbox WHERE kind = 'NOTIFY' AND status = 'sent'").fetchall()}
    finally:
        con.close()
    jobs, bad = [], []
    for t, key, payload in rows:
        try:
            p = json.loads(payload)
            head = key.rsplit(":", 1)[1]
            state, why = rework_tick.job_state(p, t)
            if why or not HEAD.match(head):
                raise ValueError(why or "no head in the key")
        except (ValueError, AttributeError, IndexError, RecursionError):
            bad.append("NOT CHECKED: the job row of ticket %s cannot be read" % safe_line(t))
            continue
        if state != "open":
            continue
        # row 2192: ONE bad row is NOT CHECKED for ITS row and the others still go (dry and apply read the same rows)
        lead, fl = p.get("lead"), p.get("failing")
        why = None
        if not (isinstance(lead, str) and LEAD.match(lead.strip())):
            why = "no usable lead name"
        elif not (fl is None or (isinstance(fl, list) and all(isinstance(x, str) for x in fl))):
            why = "the failing steps are not a list of text"
        elif p.get("head") is not None and not (isinstance(p["head"], str) and p["head"][:8] == head):
            why = "the head of the job differs from its key"
        elif p.get("ticket") is not None and p["ticket"] != t:
            why = "the ticket of the job differs from its key"
        if why:
            bad.append("NOT CHECKED: the job row of ticket %s head %s: %s" % (safe_line(t), safe_line(head), why))
            continue
        jobs.append((t, head, lead.strip(), "".join(c if c.isprintable() else " " for c in ", ".join(fl or [])) or "no step named"))      # an ESC, NUL or newline in a step is a blank in the notice, never raw
    return jobs, sent, bad


SEND_WINDOW = 600      # seconds: the cron run is killed at 540 s; a SENDING marker younger than this belongs to a send that may still be going out, or was killed just after it


def notify_once(con, flag, now, sender, head):
    """Row 2192 AP4 (at least once, not twice). A SENDING marker row (kind NOTIFY_SENDING, key NOTIFY:<ticket>:<lead>:<head>:SENDING, no Dubai day) is written BEFORE notifier.notify and turned sent or failed after it.
    A kill after the send leaves it pending: a pending marker younger than SEND_WINDOW sends nothing ('sending'); an older one allows ONE more send (the marker is then rewritten). A day change cannot send twice: the marker key has no day.
    -> the notifier result, or {'status': 'sending'}."""
    mkey = "NOTIFY:%s:%s:%s:SENDING" % (flag["ticket"], str(flag["lead"]).strip(), head)
    m = con.execute("SELECT status, updated_ts FROM outbox WHERE idem_key = ?", (mkey,)).fetchone()
    if m is not None and m[0] == "pending" and now - m[1] < SEND_WINDOW:
        return {"status": "sending"}
    if m is not None and m[0] == "sent":
        return {"status": "duplicate"}
    if m is None:
        con.execute("INSERT OR IGNORE INTO outbox (ticket, kind, payload, idem_key, created_ts, updated_ts) VALUES (?, 'NOTIFY_SENDING', '{}', ?, ?, ?)", (str(flag["ticket"]), mkey, now, now))
    con.execute("UPDATE outbox SET status = 'pending', updated_ts = ? WHERE idem_key = ?", (now, mkey))
    con.commit()      # the marker is on disk BEFORE the send
    got = notifier.notify(con, flag, now, sender, deadline=head, key=head)
    con.execute("UPDATE outbox SET status = ?, updated_ts = ? WHERE idem_key = ?", ("sent" if got["status"] in ("sent", "duplicate") else "failed", now, mkey))
    con.commit()
    return got


def _done(sent, t, lead, head):
    prefix = "NOTIFY:%s:%s:%s" % (t, str(lead).strip(), head)
    return any(st == t and (k == prefix or k.startswith(prefix + ":")) for st, k in sent)      # the key has no Dubai day now; an older sent row still carries one


def _stage(tickets, t):
    """the engine stage of the ticket from `tickets` (a dict or a function), or None when it is not known"""
    try:
        s = tickets(t) if callable(tickets) else tickets.get(t)
    except Exception:      # noqa: BLE001  (a state read that fails is not a stage)
        return None
    return s if isinstance(s, int) and not isinstance(s, bool) else None


def main(argv=None, sender=None, con=None, now=None, tickets=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--outbox", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    now = int(time.time()) if now is None else now
    try:
        jobs, sent, bad = _read(a.outbox)
    except (OSError, sqlite3.Error) as e:
        print("NOT CHECKED: the outbox cannot be read (%s)" % safe_line(type(e).__name__), file=sys.stderr)
        return 2
    for line in bad:
        print(line, file=sys.stderr)
    failed = len(bad)
    if a.apply and (con is None or sender is None):
        print("NOT CHECKED: --apply needs a sender and a connection, nothing sent", file=sys.stderr)
        return 2
    if a.apply and tickets == UNREAD:
        print("NOT CHECKED: the ticket state could not be read, nothing sent", file=sys.stderr)
        return 2
    n, calls = 0, [0]

    def counted(to, text, key):
        calls[0] += 1
        return sender(to, text, key)
    for t, head, lead, failing in jobs:
        if _done(sent, t, lead, head):
            continue
        if tickets is not None and tickets != UNREAD:
            stage = _stage(tickets, t)
            if stage is None:
                failed += 1
                print("NOT CHECKED: ticket %s: its state is not known, no notice" % safe_line(t), file=sys.stderr)
                continue
            if stage >= STAGE_DONE:
                continue      # Merged or later: no notice for a ticket whose rework is over (a job left open by a crash)
        reason = MESSAGE % failing + LEAD_NOTE % lead
        if not a.apply:
            print("would send to %s: %s" % (safe_line(lead), safe_line(notifier._text(t, reason, head))))
            n += 1
            continue
        if calls[0] + len(notifier.ESCALATE_TO) + 1 > MAX_SEND_CALLS:
            failed += 1
            print("NOT CHECKED: ticket %s head %s not sent in this run (send budget used up, the next run goes on)" % (safe_line(t), head), file=sys.stderr)
            continue
        st = notify_once(con, {"ticket": t, "reason": reason, "lead": lead}, now, counted, head)["status"]
        if st in ("sent", "duplicate"):
            n += st == "sent"
        elif st == "sending":
            continue      # an earlier run may have sent it just before it was killed: not again inside the run window
        else:
            failed += 1
            print("NOT CHECKED: ticket %s head %s not sent (%s)" % (safe_line(t), head, st), file=sys.stderr)
    print("rework_notify: %d %s, %d not checked" % (n, "to send (dry)" if not a.apply else "sent", failed))
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
