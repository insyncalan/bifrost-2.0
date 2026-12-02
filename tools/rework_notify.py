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
            if why or not len(head) == 8:
                raise ValueError(why or "no head in the key")
        except (ValueError, AttributeError, IndexError):
            bad.append("NOT CHECKED: the job row of ticket %s cannot be read" % safe_line(t))
            continue
        if state == "open":
            failing = ", ".join(str(x) for x in p.get("failing") or []) or "no step named"
            jobs.append((t, head, p.get("lead"), failing))
    return jobs, sent, bad


def _done(sent, t, lead, head):
    prefix = "NOTIFY:%s:%s:%s:" % (t, str(lead).strip(), head)
    return any(st == t and k.startswith(prefix) for st, k in sent)


def main(argv=None, sender=None, con=None, now=None):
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
    n = 0
    for t, head, lead, failing in jobs:
        if _done(sent, t, lead, head):
            continue
        reason = MESSAGE % failing
        if not a.apply:
            print("would send to %s: %s" % (safe_line(lead), safe_line(notifier._text(t, reason, head))))
            n += 1
            continue
        st = notifier.notify(con, {"ticket": t, "reason": reason, "lead": lead}, now, sender, deadline=head, key=head)["status"]
        if st in ("sent", "duplicate"):
            n += st == "sent"
        else:
            failed += 1
            print("NOT CHECKED: ticket %s head %s not sent (%s)" % (safe_line(t), head, st), file=sys.stderr)
    print("rework_notify: %d %s, %d not checked" % (n, "to send (dry)" if not a.apply else "sent", failed))
    return 2 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
