#!/usr/bin/env python3
"""pickup_queue (row 1962): the read-only producer of the pickup queue file that tools/pickup_tick_run.py --queue reads.

    python3 tools/pickup_queue.py                  # dry (the default): prints the list and the summary line, writes nothing
    python3 tools/pickup_queue.py --write FILE     # also writes the list to FILE (one json list of ticket texts)
    python3 tools/pickup_queue.py --plan-write FILE  # also writes the pickup plan {entries, shortfall} to FILE (row 2009, N6a)

The list = the tickets of the KV rows that are ready to be picked, in the order the pickup uses. Ready = bifrost.kv_ledger.engine_view(row) says engine stage 1 (Ready for Build); there is no second rule here.
Order = kv_pickup_plan.order (row 2045): a ticket with a well-formed `stopped` field first (oldest stop first), then the others by the row field `p` (P0 first), then the row field `rank` (lower first), then ticket number. A row with no (or a bad) p sorts after P3 and its own line `NOT CHECKED: ticket <t> has no p, sorted after P3` is printed (the exit code does not change). Rows with no p and no rank are in today's order: stopped first, then ticket number.
The KV is only READ (the one call kvl.rows(), through kv_ledger.open_live; run with the tower python). Nothing is written to the KV, no Dum-E, no wo.py, no process is started, no crontab is touched.
No Ready row after a successful read (row 2173): with --write the queue file is replaced by [] (atomic) before the NOT CHECKED line and exit 2; with a failed key the old file stays. --write and --plan-write with the same path: REFUSED (NOT CHECKED line, exit 2, nothing written). A present p that is not P0..P3 is "has an invalid p (<value>)", not "no p". A stopped.at that is not an int (text, float, bool) is not listed first and has its own NOT CHECKED line.
A key whose read failed (kvl.failed_lines()) is NOT CHECKED (ticket AP4): it is named in its own NOT CHECKED line and the run exits 2. The keys that read fine are still listed (printed). With --write and a failed key NOTHING is written: an existing queue file stays byte for byte, the good tickets are only printed. All keys failed: exit 2, nothing listed.

Output: line 1 the json list, line 2  pickup-queue <ts Dubai> mode=<dry|write> ready=<n> listed=<n> written=<path|no>.
--plan-write FILE (row 2009): the Build rows (engine stage 2, the same engine_view) are counted per lead of pickup_path.BUILD_LEADS by the row field LEAD_FIELD; plan_of makes {"entries": [], "shortfall": [[lead, have, short, why], ...]} (a lead below pickup_path.PER_LEAD_BUILD_TARGET; entries stay empty: picking is pickup_path --kv) and one json line is written to FILE, atomically, with the same file guards as --write. Third output line:
  pickup-plan <ts Dubai> mode=write leads=<n> short=<n> written=<path>
The plan is written even when no row is Ready (the empty queue is the shortfall case; the NOT CHECKED line and exit 2 still follow). With a failed key NO plan is written (the unreadable key may hold a Build row of any lead). Without --plan-write nothing changes. Nothing is sent: the file is what pickup_tick_run --plan reads.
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
from bifrost import kv_ledger, kv_pickup_plan, pickup, pickup_path  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
READY_STAGE = 1
KV_USER = "pickup-queue"
LEAD_FIELD = "owner"      # the KV row field that holds the lead of a Build ticket (kv_ledger row fields; builder_assign writes `builder`, never `owner`): one line to change
BUILD_STAGE = 2
BUILD_LEADS = pickup_path.BUILD_LEADS
PER_LEAD_BUILD_TARGET = pickup_path.PER_LEAD_BUILD_TARGET
NOT_READ = pickup.NC + ": the Build count of this lead was not read"      # the text of pickup.pickup_plan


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


def ready_tickets(rows, nc=None):
    """PURE. rows {ticket: KV row dict} -> (the ready tickets in pickup order, how many are ready). A key that is not a plain number or a row that is not a dict is no ticket.
    A row engine_view refuses (old numbering) is never ready; one 'NOT CHECKED: ticket T: <why>' line is appended to nc (when given) for it."""
    ready, stopped = [], []
    for t, r in rows.items():
        if not (isinstance(t, str) and t.isascii() and t.isdigit() and isinstance(r, dict)):
            continue
        try:
            if kv_ledger.engine_view(r)[0] != READY_STAGE:
                continue
        except kv_ledger.NotChecked as e:      # row 1878 step 6b: an old-numbering row is refused by engine_view: never ready, and said
            if nc is not None:
                nc.append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        ready.append(t)
        if kv_pickup_plan.stop_state(r) == "ok" and stop_at_is_int(r):      # row 2173: a text or float `at` is not a stop time
            stopped.append((t, int(r["stopped"]["at"])))
    ready.sort(key=int)
    p = {t: rows[t].get("p") for t in ready}
    rank = {t: rows[t].get("rank") for t in ready}
    return kv_pickup_plan.order(ready, None, stopped, p=p, rank=rank), len(ready)


def stop_at_is_int(row):
    """PURE. True when the well-formed `stopped` of the row has an `at` that is an int (not a bool, not text, not a float). Row 2173."""
    s = kv_ledger.stopped_of(row)
    return s is not None and type(s["at"]) is int


def bad_stop_lines(rows, tickets):
    """PURE. Row 2173: one 'NOT CHECKED: ticket <t> stopped.at is not an int, not listed first' line per listed ticket whose row has a well-formed stop with an `at` that is not an int, in list order."""
    return ["NOT CHECKED: ticket %s stopped.at is not an int, not listed first" % t for t in tickets
            if kv_pickup_plan.stop_state(rows[t]) == "ok" and not stop_at_is_int(rows[t])]


def no_p_lines(rows, tickets):
    """PURE. One line per listed ticket whose row has no valid p, in list order: 'NOT CHECKED: ticket <t> has no p, sorted after P3' when p is missing or null, 'NOT CHECKED: ticket <t> has an invalid p (<value>), sorted after P3' when p is present but not one of P0..P3 (row 2173)."""
    out = []
    for t in tickets:
        p = rows[t].get("p")
        if isinstance(p, str) and p in kv_ledger.P_VALUES:
            continue
        if p is None:
            out.append("NOT CHECKED: ticket %s has no p, sorted after P3" % t)
        else:
            out.append("NOT CHECKED: ticket %s has an invalid p (%s), sorted after P3" % (t, safe_line(str(p))[:60]))
    return out


def lead_counts(rows, leads=BUILD_LEADS, field=LEAD_FIELD, nc=None):
    """PURE. rows {ticket: KV row dict} -> {lead: number of rows in Build (engine stage 2) whose `field` is exactly that lead text}. A lead with no row has 0. A key that is not a plain number, a row that is not a dict, a stage outside the rules or an owner that is not text count for nobody. A row engine_view refuses (old numbering) counts for nobody and is skipped, never stops the tick: one 'NOT CHECKED: ticket T: <why>' line is appended to nc (when given)."""
    counts = {lead: 0 for lead in leads}
    for t, r in rows.items():
        if not (isinstance(t, str) and t.isascii() and t.isdigit() and isinstance(r, dict)):
            continue
        try:
            if kv_ledger.engine_view(r)[0] != BUILD_STAGE:
                continue
        except kv_ledger.NotChecked as e:
            if nc is not None:
                nc.append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        who = r.get(field)
        if isinstance(who, str) and who in counts:
            counts[who] += 1
    return counts


def plan_of(counts, n_ready, leads=BUILD_LEADS, target=PER_LEAD_BUILD_TARGET):
    """PURE. -> {"entries": [], "shortfall": [[lead, have, short, why], ...]} in lead order, one row per lead below the target. A count that is not a whole number (None, missing) is [lead, None, None, NOT_READ], never a shortfall of the whole target. A lead at or over the target has no row."""
    why = "%d Ready ticket(s) wait for pickup" % n_ready if n_ready > 0 else "the queue is empty"
    short = []
    for lead in leads:
        have = counts.get(lead) if isinstance(counts, dict) else None
        need = pickup_path.shortfall(have, target)
        if need is None:
            short.append([lead, None, None, NOT_READ])
        elif need > 0:
            short.append([lead, have, need, why])
    return {"entries": [], "shortfall": short}


def fail(out, reason):
    out("NOT CHECKED: pickup_queue did not run (%s)" % safe_line(reason))
    return 2


def main(argv=None, reader=None, now=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", metavar="FILE", help="write the list to FILE (default: dry, nothing is written)")
    ap.add_argument("--plan-write", metavar="FILE", help="write the pickup plan {entries, shortfall} to FILE")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    target = os.path.abspath(a.write) if a.write else None
    plan_target = os.path.abspath(a.plan_write) if a.plan_write else None
    if target and plan_target and os.path.realpath(target) == os.path.realpath(plan_target):
        return fail(out, "REFUSED: --write and --plan-write are the same path")      # row 2173: the second write would replace the first
    for t in (target, plan_target):
        try:
            if t:
                check_target(t)
        except OSError as e:
            return fail(out, "target %s not usable: %s" % (t, type(e).__name__))
    try:
        got = (reader or live_reader)()
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and isinstance(got[0], dict) and isinstance(got[1], list)):
            return fail(out, "KV answered a wrong shape")
        rows, notes = got
        skipped = []      # rows outside the numbering: printed as NOT CHECKED, exit 2; a Build row among them may belong to a lead, so no lead plan is written
        tickets, n_ready = ready_tickets(rows, skipped)
        plan = plan_of(lead_counts(rows, nc=[]), n_ready) if plan_target else None      # the same rows are already in `skipped`
    except kv_ledger.NotChecked as e:
        out(safe_line(str(e)[:300]))
        return 2
    except Exception as e:      # noqa: BLE001  (a reader that raises, RecursionError and bad UTF-8 included, is NOT CHECKED, never a traceback or "no change")
        return fail(out, "KV not read: %s" % type(e).__name__)
    for n in notes:
        out(safe_line(n)[:300])
    for n in skipped:
        out(safe_line(n)[:300])
    ts = (now or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
    plan_line = None
    plan_skip = None
    if plan_target and (notes or skipped):      # a failed key or a row outside the numbering may hold a Build row of any lead: no lead count is trusted, the old file stays, and it is said
        plan_skip = "NOT CHECKED: plan not written (%s)" % ("a key could not be read" if notes else "a row is outside the numbering")
        out(plan_skip)
    elif plan_target:
        try:
            write_list(plan_target, json.dumps(plan) + "\n")
        except OSError as e:
            return fail(out, "file %s not written: %s" % (plan_target, type(e).__name__))
        plan_line = "pickup-plan %s mode=write leads=%d short=%d written=%s" % (ts, len(BUILD_LEADS), len(plan["shortfall"]), safe_line(plan_target))
    if not tickets:
        if plan_line:
            out(plan_line)
        if target and not notes:      # row 2173: the KV was read, nothing is Ready: the old list would be read as fresh, so it is replaced by []
            try:
                write_list(target, "[]\n")
            except OSError as e:
                return fail(out, "file %s not written: %s" % (target, type(e).__name__))
        return fail(out, "no ready row in the KV")
    text = json.dumps(tickets)
    if target and not notes:
        try:
            write_list(target, text + "\n")
        except OSError as e:
            return fail(out, "file %s not written: %s" % (target, type(e).__name__))
    out(text)
    for n in no_p_lines(rows, tickets):
        out(n)
    for n in bad_stop_lines(rows, tickets):
        out(n)
    out("pickup-queue %s mode=%s ready=%d listed=%d written=%s" % (ts, "write" if target else "dry", n_ready, len(tickets), safe_line(target) if target and not notes else "no"))
    if plan_line:
        out(plan_line)
    return 2 if (notes or plan_skip) else 0      # the skipped rows are said above as NOT CHECKED lines; the exit stays as the tests pinned it (old rows were never ready: exit 0)


if __name__ == "__main__":
    sys.exit(main())
