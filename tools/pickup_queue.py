#!/usr/bin/env python3
"""pickup_queue (row 1962): the read-only producer of the pickup queue file that tools/pickup_tick_run.py --queue reads.

    python3 tools/pickup_queue.py                  # dry (the default): prints the list and the summary line, writes nothing
    python3 tools/pickup_queue.py --write FILE     # also writes the list to FILE (one json list of ticket texts)

The list = the tickets of the KV rows that are ready to be picked, in the order the pickup uses. Ready = bifrost.kv_ledger.engine_view(row) says engine stage 1 (Ready for Build); there is no second rule here.
Order = kv_pickup_plan.order: a ticket with a well-formed `stopped` field first (oldest stop first), then the others by ticket number. The KV holds no rank, so the number is the only order it can give.
The KV is only READ (the one call kvl.rows(), through kv_ledger.open_live; run with the tower python). Nothing is written to the KV, no Dum-E, no wo.py, no process is started, no crontab is touched.
A key whose read failed (kvl.failed_lines()) is NOT CHECKED (ticket AP4): it is named in its own NOT CHECKED line and the run exits 2. The keys that read fine are still listed (printed). With --write and a failed key NOTHING is written: an existing queue file stays byte for byte, the good tickets are only printed. All keys failed: exit 2, nothing listed.

Output: line 1 the json list, line 2  pickup-queue <ts Dubai> mode=<dry|write> ready=<n> listed=<n> written=<path|no>.
Errors (a line "NOT CHECKED: pickup_queue did not run (<reason>)", exit 2, nothing written, an existing file left byte for byte): the KV cannot be read or answers a wrong shape, no ready row (an empty queue file is refused by the tick), the target is not a plain file, the write fails.
--write: a relative path is made absolute (os.path.abspath). The target is lstat-checked and opened with O_NONBLOCK|O_NOFOLLOW plus S_ISREG on the fd (a link, FIFO, folder, device or dangling link is refused: it never hangs). The write is atomic: a temp file in the same folder
(opened O_EXCL|O_NOFOLLOW), fsync, os.replace; the temp file is removed on failure. A write that fails is NOT CHECKED, never swallowed.
Reused, not copied: exit_tick.open_regular and exit_tick.safe_line (tools/exit_tick.py). Exit: 0 ok (no failed key), 2 NOT CHECKED (a failed key included) or REFUSED.
LIMIT: not run against the live KV (NOT CHECKED); which KV stage the live engine_view calls ready is NOT CHECKED here; who runs it on the tower is NOT CHECKED."""
import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (the one copy of open_regular and safe_line)
from exit_tick import safe_line  # noqa: E402
from bifrost import kv_ledger, kv_pickup_plan  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
READY_STAGE = 1
KV_USER = "pickup-queue"


def live_reader():
    """-> (rows {ticket: row dict}, [NOT CHECKED lines of the keys that could not be read]). The only KV calls: open_live, rows, failed_lines, close. Raises kv_ledger.NotChecked."""
    kvl = kv_ledger.open_live(by=KV_USER)
    try:
        rows = kvl.rows()
        return rows, kvl.failed_lines()
    finally:
        kvl.close()


def temp_name(target):
    return os.path.join(os.path.dirname(target), ".%s.%d.tmp" % (os.path.basename(target), os.getpid()))


def check_target(target):
    """Raises OSError unless target is missing or a plain file (lstat, then open O_NONBLOCK|O_NOFOLLOW, then S_ISREG on the fd)."""
    try:
        fd = exit_tick.open_regular(target, os.O_RDONLY)
    except FileNotFoundError:
        return
    os.close(fd)


def write_list(target, text):
    """Atomic: temp file in the same folder (O_EXCL|O_NOFOLLOW), fsync, os.replace. The temp file is removed on any failure, but only a temp file this call made. Raises OSError."""
    tmp, fd, made = temp_name(target), None, False
    try:
        fd = exit_tick.open_regular(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        made = True
        data = text.encode("utf-8")
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
        os.close(fd)
        fd = None
        os.replace(tmp, target)
    except BaseException:
        if fd is not None:
            os.close(fd)
        if made:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        raise


def ready_tickets(rows):
    """PURE. rows {ticket: KV row dict} -> (the ready tickets in pickup order, how many are ready). A key that is not a plain number or a row that is not a dict is no ticket."""
    ready, stopped = [], []
    for t, r in rows.items():
        if not (isinstance(t, str) and t.isascii() and t.isdigit() and isinstance(r, dict)):
            continue
        if kv_ledger.engine_view(r)[0] != READY_STAGE:
            continue
        ready.append(t)
        if kv_pickup_plan.stop_state(r) == "ok":
            stopped.append((t, int(r["stopped"]["at"])))
    ready.sort(key=int)
    return kv_pickup_plan.order(ready, None, stopped), len(ready)


def fail(out, reason):
    out("NOT CHECKED: pickup_queue did not run (%s)" % safe_line(reason))
    return 2


def main(argv=None, reader=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", metavar="FILE", help="write the list to FILE (default: dry, nothing is written)")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    target = os.path.abspath(a.write) if a.write else None
    try:
        if target:
            check_target(target)
    except OSError as e:
        return fail(out, "target %s not usable: %s" % (target, type(e).__name__))
    try:
        got = (reader or live_reader)()
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and isinstance(got[0], dict) and isinstance(got[1], list)):
            return fail(out, "KV answered a wrong shape")
        rows, notes = got
        tickets, n_ready = ready_tickets(rows)
    except kv_ledger.NotChecked as e:
        out(safe_line(str(e)[:300]))
        return 2
    except Exception as e:      # noqa: BLE001  (a reader that raises, RecursionError and bad UTF-8 included, is NOT CHECKED, never a traceback or "no change")
        return fail(out, "KV not read: %s" % type(e).__name__)
    for n in notes:
        out(safe_line(n)[:300])
    if not tickets:
        return fail(out, "no ready row in the KV")
    text = json.dumps(tickets)
    ts = (now or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
    if target and not notes:
        try:
            write_list(target, text + "\n")
        except OSError as e:
            return fail(out, "file %s not written: %s" % (target, type(e).__name__))
    out(text)
    out("pickup-queue %s mode=%s ready=%d listed=%d written=%s" % (ts, "write" if target else "dry", n_ready, len(tickets), safe_line(target) if target and not notes else "no"))
    return 2 if notes else 0


if __name__ == "__main__":
    sys.exit(main())
