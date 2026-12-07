#!/usr/bin/env python3
"""sweep_events (row 1996, G11, N2a): the producer of the file tools/sweep_tick.py --events reads (the stage clocks), until now made by "the caller" and by nobody.

    python3 tools/sweep_events.py --out FILE [--write]
    python3 tools/sweep_events.py --print-cron --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR]

Sources (READ ONLY: no ledger move, no write to the stream, no GitHub call):
  the KV rows            kv_ledger.cli_open("sweep-events").rows(); the rows and their engine stage come from sweep_tick.tickets_from_rows (reused).
  the stage event log    the stream ENGINE_EVENTS through stage_events.read_events(stage_events_store.open_reader()): one event {ticket, from, to, ts, actor, ...} per KV stage change.
Entry per ticket at engine stage 1, 2, 3, 4 or 5: {ticket, event, ts}. event = the FIRST name of clocks[stage] in engine/rules/sweep.json (read from the file); ts = the time of the move INTO the engine stage (the first event of the last run of events in that stage, so a move inside a stage, KV 3 to 4 to 5 of numbering 1, does not restart it; a return from QA to Build and back is a new entry).
  Numbering: events are read with the KV numbers of the row's stage_numbering. Events of the actor stage-renumber are never a clock; the events before the first of them are read with numbering 1, the ones after with the row's numbering (no renumber event: the row's numbering).
  Stage 4R (sub_state rework): the clock is merge_failed_seen.at of the row (iso text WITH an offset), event MERGE_FAILED; a rework_job row has no such field and is NOT CHECKED. Stage 0 gives no entry and no line (its clock is the row field `entered`, no tool writes it). Stage 6 has no clock.
A clock this tool cannot read is a line `NOT CHECKED: ticket T: <why>` and NO entry, never a guessed time. A log and a row that disagree, a ticket with no stage event, a stage outside the map: NOT CHECKED for that ticket, the others are still done.
DRY is the default: prints the lines and the summary, writes nothing. --write writes the whole file at once (temp file in the same folder, then os.replace, mode 0600). An --out that exists and is a link, folder, FIFO or device is REFUSED (exit 2), dry too.
A log that cannot be read (the reader raises, a stored line is not an event) or a KV that cannot be opened: one NOT CHECKED line, exit 2, with --write an existing --out file is emptied to [] (row 2168: its clocks cannot be checked against the log, so none is kept; the sweep then says NOT CHECKED), dry it is left as it was. Each entry also carries `entered` (the stage entry its ts is) and `written` (when the file was made); sweep_tick ignores both. A dry run (no --write) writes no heartbeat beat. Events with a time below 1, two events with one ticket and source_rev but different content, and a row key that is not text are NOT CHECKED for that ticket only; a stored line over 8388608 bytes makes the whole log NOT CHECKED.
Last line: sweep_events tickets=<n> entries=<n> not_checked=<n> written=<path or ->. Exit 0 = nothing NOT CHECKED, 2 = anything NOT CHECKED or REFUSED or a bad argument. Every printed line is escaped (exit_tick.safe_line).
LIMIT: not run against the live KV or the stream: whether ENGINE_EVENTS exists on the tower and ledger_guard publishes to it, and the tower python with nats-py, are NOT CHECKED. Without the stream every ticket is NOT CHECKED and the sweep stays as it is today.
LIMIT: a ticket whose entry move happened before the log existed and was not imported has no event: NOT CHECKED, never guessed from the row ts."""
import argparse
import datetime
import json
import os
import shlex
import stat
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger, stage_events, stage_events_store, sweep_runner  # noqa: E402
import exit_tick  # noqa: E402
import sweep_tick  # noqa: E402

CRON_MINUTE = 12      # before the sweep at 17, off the feed's 3,8,13 and the merge tick's 7, the exit tick's 14
CRON_TIMEOUT = "timeout -k 10 300"
RENUMBER_ACTOR = "stage-renumber"
MAX_TS = 10 ** 11      # the same bound as stage_events._stamp: a larger number is no time
MAX_LINE = 8388608      # row 2168: the cap of the other readers (exit_tick.MAX_INPUT): a stored event line over it is no event, the whole log is NOT CHECKED


class NotChecked(Exception):
    pass


def engine_stage(to, numbering):
    """PURE. The engine stage of a KV stage number under a numbering (1 old 0..8, 2 new 0..6), or None outside the map."""
    if not isinstance(to, int) or isinstance(to, bool):
        return None
    if numbering == 2:
        return to if 0 <= to <= kv_ledger.NEW_MAX else None
    if 0 <= to <= kv_ledger.OLD_MAX:
        return {0: 0, 1: 1, 2: 2, 3: 3, 4: 3, 5: 3, 6: 4, 7: 5, 8: 6}[to]
    return None


def stage_clock(evs, row):
    """PURE. (engine stage the log ends in, ts of the move into it) from the events of one ticket (oldest first); raises NotChecked when the log cannot say."""
    first_renumber = next((i for i, e in enumerate(evs) if e.get("actor") == RENUMBER_ACTOR), None)
    row_n = kv_ledger.numbering_of(row)
    seq = []
    for i, e in enumerate(evs):
        if e.get("actor") == RENUMBER_ACTOR:
            continue
        n = 1 if first_renumber is not None and i < first_renumber else row_n
        st = engine_stage(e.get("to"), n)
        if st is None:
            raise NotChecked("an event has a stage outside the map")
        seq.append((st, e["ts"]))
    if not seq:
        raise NotChecked("no stage event")
    stage = seq[-1][0]
    i = len(seq) - 1
    while i > 0 and seq[i - 1][0] == stage:
        i -= 1
    return stage, seq[i][1]


def rework_clock(row):
    """PURE. The whole-second time of merge_failed_seen.at of a 4R row; raises NotChecked."""
    seen = row.get("merge_failed_seen")
    if seen is not None and row.get("rework_job") is not None:
        raise NotChecked("the row holds both rework_job and merge_failed_seen, the failure time is not known")
    at = seen.get("at") if isinstance(seen, dict) else None
    if at is None:
        raise NotChecked("no merge_failed_seen.at on the row")
    try:
        when = datetime.datetime.fromisoformat(at)
        if when.tzinfo is None or when.utcoffset() is None:
            raise ValueError("no offset")
        ts = int(when.timestamp())
    except (TypeError, ValueError, OverflowError, OSError):
        raise NotChecked("merge_failed_seen.at has no offset or does not parse") from None
    if not 0 <= ts < MAX_TS:
        raise NotChecked("merge_failed_seen.at has no offset or does not parse")
    return ts


class CheckedStore:
    """Row 2168. Wraps the event store: a stored line over MAX_LINE bytes raises (the log is then NOT CHECKED); a ticket + source_rev key seen twice with different content is recorded in .conflicts (stage_events.read_events keeps the first and drops the second silently)."""
    def __init__(self, store):
        self.store, self.conflicts = store, set()

    def read_all(self):
        raw = list(self.store.read_all())
        first = {}
        for _subj, b in raw:
            if len(b) > MAX_LINE:
                raise ValueError("a stored line is over %d bytes" % MAX_LINE)
            try:
                ev = json.loads(b)
            except Exception:      # noqa: BLE001  read_events says "not JSON" itself
                continue
            k = stage_events.key_of(ev)
            if k is None:
                continue
            if k not in first:
                first[k] = ev
            elif first[k] != ev:
                self.conflicts.add(ev["ticket"])
        return raw


def build(rows, events, sweep, conflicts=()):
    """PURE. (entries, [NOT CHECKED line], tickets) from {ticket: row} and the events oldest first."""
    lines = ["NOT CHECKED: ticket %s: the row key is not text" % repr(k) for k in rows if not isinstance(k, str)]      # row 2168: one bad key is that row only
    rows = {k: v for k, v in rows.items() if isinstance(k, str)}
    tickets, more = sweep_tick.tickets_from_rows(rows)
    lines += more
    by = {}
    for e in events:
        by.setdefault(e["ticket"], []).append(e)
    entries = []
    for t, d in tickets.items():
        stage = d["stage"]
        names = sweep["clocks"].get(str(stage))
        if stage in (0, 6) or names is None:
            continue
        try:
            if t in conflicts:
                raise NotChecked("two events with one source_rev differ")
            if any(not 1 <= e["ts"] < MAX_TS for e in by.get(t, [])):
                raise NotChecked("an event of the ticket has a time below 1")
            if not names:
                raise NotChecked("no clock event is named for stage %s in sweep.json" % stage)
            if stage == "4R":
                ts = rework_clock(rows[t])
            else:
                got, ts = stage_clock(by.get(t, []), rows[t])
                if got != stage:
                    raise NotChecked("the stage log says stage %s, the row says stage %s" % (got, stage))
            if not 1 <= ts < MAX_TS:
                raise NotChecked("the stage event time is not a time")
        except NotChecked as e:
            lines.append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        entries.append({"ticket": t, "event": names[0], "ts": ts})
    return entries, lines, tickets


def _out_ok(path):
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    except OSError:
        raise NotChecked("the output path could not be looked at") from None
    if not stat.S_ISREG(st.st_mode):
        raise NotChecked("the output path exists and is not a regular file")


def _write_atomic(path, text):
    _out_ok(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", prefix=".sweep_events.")      # mkstemp makes the file 0600
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "sweep_events.py")
    q = shlex.quote
    line = "%d * * * * %s flock -n %s %s %s --out %s --write >> %s 2>&1" % (
        CRON_MINUTE, CRON_TIMEOUT, q(os.path.join(a.state_dir, "sweep-events.cron.lock")), q(a.python), q(tool), q(os.path.join(a.state_dir, "sweep-events.json")), q(os.path.join(logs, "sweep-events.out")))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % q(logs), line]


def main(argv=None, out=print, opener=None, reader=None, clock=time.time):
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))      # a lone surrogate or a newline in a ticket never reaches print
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
        _out_ok(path)
    except NotChecked:      # refused in dry too: the same command with --write would be refused
        out("REFUSED: --out %s exists and is not a regular file" % a.out)
        return 2

    def stop(why, n=0):
        out(why)
        if a.write:      # row 2168: an old file holds clocks the ticket may have left since; with the log down they cannot be told apart, so none stays (no entry = NOT CHECKED in the sweep)
            try:
                _write_atomic(path, "[]\n")
                out("the old clock file was emptied: no clock is kept that cannot be checked")
            except (NotChecked, OSError):
                out("NOT CHECKED: the old clock file could not be emptied")
        out("sweep_events tickets=%d entries=0 not_checked=%d written=-" % (n, 1))
        return 2
    try:
        kv = (opener or kv_ledger.cli_open)("sweep-events")
    except Exception:      # noqa: BLE001  an opener that raises is NOT CHECKED, never a traceback
        kv = None
    if kv is None:
        return stop("NOT CHECKED: the KV could not be opened, nothing written")
    try:
        try:
            rows = kv.rows()
            failed = list(kv.failed_lines())
            if not isinstance(rows, dict):
                raise ValueError("the rows are not a table")
        except Exception as e:      # noqa: BLE001
            return stop("NOT CHECKED: the KV rows could not be read (%s), nothing written" % type(e).__name__)
        try:
            checked = CheckedStore(reader() if reader else stage_events_store.open_reader())
            events, why = stage_events.read_events(checked)
        except Exception as e:      # noqa: BLE001  a reader that cannot be made (no nats-py) is the same as a log that cannot be read
            events, why = None, "the event log reader could not be made: %s" % type(e).__name__
        if events is None:
            return stop("NOT CHECKED: the stage event log could not be read (%s), nothing written" % why, len(rows))
        try:
            entries, lines, tickets = build(rows, events, sweep_runner.load(), checked.conflicts)
        except Exception as e:      # noqa: BLE001
            return stop("NOT CHECKED: the clocks could not be made (%s), nothing written" % type(e).__name__, len(rows))
    finally:
        try:
            kv.close()
        except Exception:      # noqa: BLE001
            pass
    lines = failed + lines
    for ln in lines:
        out(ln)
    nc = len(lines)
    written = "-"
    stamp = int(clock())
    entries = [dict(e, entered=e["ts"], written=stamp) for e in entries]      # row 2168: the file carries when it was made and the stage entry each clock was computed from
    text = json.dumps(entries, indent=1, allow_nan=False) + "\n"
    if len(text.encode()) > sweep_tick.MAX_EVENTS_BYTES:
        out("NOT CHECKED: the file would be over %d bytes, nothing written" % sweep_tick.MAX_EVENTS_BYTES)
        nc += 1
    elif a.write:
        try:
            _write_atomic(path, text)
            written = path
        except (NotChecked, OSError) as e:
            out("NOT CHECKED: the file was not written (%s)" % (e if isinstance(e, NotChecked) else type(e).__name__))
            nc += 1
    out("sweep_events tickets=%d entries=%d not_checked=%d written=%s" % (len(rows), len(entries), nc, written))
    return 2 if nc else 0


def is_write_run(argv):
    """True only for a real write run: only that is the cron's liveness (row 2168); a dry run, --print-cron, a bad line or no --out is not."""
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--out")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--print-cron", action="store_true")
    try:
        a, _ = ap.parse_known_args(argv)
    except SystemExit:
        return None
    return bool(a.write and a.out and not a.print_cron)


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    if not is_write_run(sys.argv[1:]):
        os.environ.pop("BIFROST_HEARTBEATS", None)      # no heartbeat file is set: heartbeat.run_exit1_ok writes nothing (path None)
    sys.exit(heartbeat.run_exit1_ok("sweep_events", main, os.environ.get("BIFROST_HEARTBEATS")))
