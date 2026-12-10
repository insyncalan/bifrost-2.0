#!/usr/bin/env python3
"""sweep_comments (row 2144): the producer of the file tools/sweep_tick.py --comments reads for the done-check rung (STATE/issue-comments.json), until now made by nobody.

    python3 tools/sweep_comments.py --out FILE [--write]
    python3 tools/sweep_comments.py --print-cron --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR]

Tickets: the ones the sweep visits, the KV rows (sweep_tick.tickets_from_rows, reused), nothing else.
Source: the stored Dum-E copy of each ticket, read by the Dum-E document reader of tools/pickup_inputs.py (Live.doc). No GitHub call, no process of its own, no write to GitHub, no write to the KV.
File (row 2157, format version 2): {"version": 2, "comments": {ticket: [{"author": login or null, "created_at": UTC text, "body": text}, ...]}} sorted oldest first by the created_at of each stored comment (stable for equal times; the stored order is not trusted), at most 8 MiB. The author is the stored comment's login (`user` as text, or `user.login`, or `author`); none readable = null, and the reader does not count that comment. A file in the old form {ticket: [body, ...]} is NOT CHECKED by the reader.
Each ticket is capped on its own (row 2160): an entry over 1 MiB as written (after JSON escaping) is omitted with `NOT CHECKED: ticket T: ...` and the others are still written; if the file is still over 8 MiB the largest entries are omitted the same way until it fits.
Ticket keys are normalised once to str digits (a whole number 0 or more, or digits as text), duplicates read once; any other key is NOT CHECKED for that ticket.
A comment with no created_at or one that does not parse (ISO text with an offset or Z, or a number of seconds) makes that ticket NOT CHECKED; so does a created_at outside 1970 to the year 5138 (the bound of the numeric form).
A ticket whose stored copy cannot be read (no copy, the reader raises, comments that are not a list of texts) has NO key and one line `NOT CHECKED: ticket T: <why>`.
DRY is the default: prints the lines and the summary, writes nothing. --write writes the whole file at once (temp file in the same folder, then os.replace, mode 0600): a failed run leaves the old file exactly as it was.
A run that reads no ticket at all (the KV cannot be opened or read, no ticket rows, or every ticket is NOT CHECKED) writes nothing and keeps the old file, exit 2. An --out that exists and is not a regular file is REFUSED (exit 2), dry too.
Last line: sweep_comments tickets=<n> entries=<n> not_checked=<n> written=<path or ->. Exit 0 = nothing NOT CHECKED, 2 = anything NOT CHECKED or REFUSED or a bad argument.
LIMIT: order read oldest-first for 3 comments of ticket 2128 only; not checked for every swept ticket; not checked for more than 30 comments (paging NOT CHECKED).
LIMIT: time bound: worst case is N tickets x 120 s (the read timeout of Live.doc) if every read hangs; measured healthy on the tower 0.37 s per row (3 rows), so N=28 is about 11 s. The cron timeout 300 kills a run of many hung reads; the old file then stays (it is replaced only at the end) and goes stale.
LIMIT: not run against the live KV or the live Dum-E store: whether the store holds the comments of every ticket the sweep visits is NOT CHECKED. A ticket the store lacks stays NOT CHECKED and the done-check rung stays NOT CHECKED for it."""
import argparse
import datetime
import json
import os
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
import exit_tick  # noqa: E402
import pickup_inputs  # noqa: E402
import sweep_events  # noqa: E402
import sweep_tick  # noqa: E402

CRON_MINUTE = 41      # off the pickup live slots :15 :35 :55 and the sweep events at :12
CRON_TIMEOUT = "timeout -k 10 300"
FORMAT_VERSION = 2      # the file format the done-check reader (sweep_readers.donecheck_data) accepts
MAX_BYTES = 8 * 1024 * 1024      # the size tools/sweep_tick.py --comments accepts
MAX_TICKET_BYTES = 1024 * 1024      # the largest entry of one ticket as written (row 2160)


def when(c):
    """PURE. The time of a stored comment as seconds; raises sweep_events.NotChecked."""
    v = c.get("created_at") if isinstance(c, dict) else None
    if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < sweep_events.MAX_TS:
        return float(v)
    if isinstance(v, str):
        try:
            d = datetime.datetime.fromisoformat(v.strip().replace("Z", "+00:00"))
            if d.tzinfo is not None:
                ts = d.timestamp()
                if 0 <= ts < sweep_events.MAX_TS:      # the same window as the numeric form
                    return ts
        except (ValueError, OverflowError, OSError):
            pass
    raise sweep_events.NotChecked("a stored comment has no created_at that can be read")


def author_of(c):
    """PURE. The login of a stored comment, or None (not readable)."""
    for k in ("user", "author"):
        v = c.get(k)
        if isinstance(v, dict):
            v = v.get("login")
        if isinstance(v, str) and v:
            return v
    return None


def entries_of(d):
    """PURE. The comments of a stored issue document as [{author, created_at, body}], oldest first by created_at (stable); raises sweep_events.NotChecked."""
    cs = d.get("comments") if isinstance(d, dict) else None
    if not isinstance(cs, list):
        raise sweep_events.NotChecked("the stored copy has no comment list")
    keyed = []
    for c in cs:
        b = c.get("body") if isinstance(c, dict) else None
        if not isinstance(b, str):
            raise sweep_events.NotChecked("a stored comment has no text")
        ts = when(c)
        at = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        keyed.append((ts, {"author": author_of(c), "created_at": at, "body": b}))
    keyed.sort(key=lambda x: x[0])
    return [e for _, e in keyed]


def key_of(t):
    """PURE. The ticket as str digits, or None: a whole number 0 or more (not a bool) or text of ASCII digits."""
    if isinstance(t, int) and not isinstance(t, bool) and t >= 0:
        return str(t)
    if isinstance(t, str) and t.isascii() and t.isdigit():
        return t
    return None


def build(tickets, doc):
    """PURE but for the reader `doc(ticket)`. ({ticket: [entries]}, [NOT CHECKED line]). Keys are normalised once and read once; a bad key is NOT CHECKED, never a traceback."""
    got, lines, seen = {}, [], set()
    for raw in tickets:
        t = key_of(raw)
        if t is None:
            lines.append("NOT CHECKED: ticket %s: the ticket key is not a whole number" % repr(raw)[:40])
            continue
        if t in seen:
            continue
        seen.add(t)
        try:
            d = doc(t)
            if d is None:
                raise sweep_events.NotChecked("no stored copy of the ticket")
            got[t] = entries_of(d)
        except sweep_events.NotChecked as e:
            lines.append("NOT CHECKED: ticket %s: %s" % (t, e))
        except Exception as e:      # noqa: BLE001  a reader that raises is that ticket only
            lines.append("NOT CHECKED: ticket %s: the stored copy was not read (%s)" % (t, type(e).__name__))
    return got, lines


def entry_size(t, bodies):
    """PURE. The bytes of one ticket entry as written (after JSON escaping)."""
    return len(json.dumps({t: bodies}, indent=1, allow_nan=False).encode())


def cap(got):
    """PURE. (the entries that fit, [NOT CHECKED line]): an entry over MAX_TICKET_BYTES is omitted; then the largest are omitted until the file is under MAX_BYTES."""
    sizes = {t: entry_size(t, b) for t, b in got.items()}
    keep, lines = dict(got), []
    for t in sorted(got, key=lambda x: (-sizes[x], x)):
        if sizes[t] > MAX_TICKET_BYTES or sum(sizes[k] for k in keep) + 4 > MAX_BYTES:
            del keep[t]
            lines.append("NOT CHECKED: ticket %s: the entry is %d bytes as written, over the cap, omitted" % (t, sizes[t]))
    return keep, lines


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "sweep_comments.py")
    q = shlex.quote
    line = "%d * * * * %s flock -n %s %s %s --out %s --write >> %s 2>&1" % (
        CRON_MINUTE, CRON_TIMEOUT, q(os.path.join(a.state_dir, "sweep-comments.cron.lock")), q(a.python), q(tool), q(os.path.join(a.state_dir, "issue-comments.json")), q(os.path.join(logs, "sweep-comments.out")))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % q(logs), line]


def main(argv=None, out=print, opener=None, reader=None, now=None):
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--state-dir")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.print_cron:
        if not a.state_dir:
            out("REFUSED: --print-cron needs --state-dir")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    if not a.out:
        out("REFUSED: --out is needed")
        return 2
    path = os.path.abspath(a.out)
    try:
        sweep_events._out_ok(path)
    except sweep_events.NotChecked:
        out("REFUSED: --out %s exists and is not a regular file" % a.out)
        return 2

    def stop(why, n=0):
        out(why)
        out("sweep_comments tickets=%d entries=0 not_checked=1 written=-" % n)
        return 2
    try:
        kv = (opener or kv_ledger.cli_open)("sweep-comments")
    except Exception:      # noqa: BLE001
        kv = None
    if kv is None:
        return stop("NOT CHECKED: the KV could not be opened, nothing written")
    try:
        rows = kv.rows()
        if not isinstance(rows, dict):
            raise ValueError("the rows are not a table")
    except Exception as e:      # noqa: BLE001
        return stop("NOT CHECKED: the KV rows could not be read (%s), nothing written" % type(e).__name__)
    finally:
        try:
            kv.close()
        except Exception:      # noqa: BLE001
            pass
    tickets, lines = sweep_tick.tickets_from_rows(rows)
    got, more = build(list(tickets), reader or pickup_inputs.Live().doc)
    lines += more
    for ln in lines:
        out(ln)
    nc, written = len(lines), "-"
    got, capped = cap(got)
    for ln in capped:
        out(ln)
    nc += len(capped)
    text = json.dumps({"version": FORMAT_VERSION, "comments": got, "written": int(time.time()) if now is None else now}, indent=1, sort_keys=True, allow_nan=False) + "\n"
    if not got:
        out("NOT CHECKED: no ticket could be read, nothing written")
        nc += 1
    elif len(text.encode()) > MAX_BYTES:
        out("NOT CHECKED: the file would be over %d bytes, nothing written" % MAX_BYTES)
        nc += 1
    elif a.write:
        try:
            sweep_events._write_atomic(path, text)
            written = path
        except (sweep_events.NotChecked, OSError) as e:
            out("NOT CHECKED: the file was not written (%s)" % (e if isinstance(e, sweep_events.NotChecked) else type(e).__name__))
            nc += 1
    out("sweep_comments tickets=%d entries=%d not_checked=%d written=%s" % (len(rows), len(got), nc, written))
    return 2 if nc else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("sweep_comments", main, os.environ.get("BIFROST_HEARTBEATS")))      # row 2315: the beat of its JOBS entry
