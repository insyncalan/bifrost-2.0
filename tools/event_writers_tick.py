#!/usr/bin/env python3
"""Row 2025 (G11, N7f): the scheduled caller of bifrost/event_writers.tick (BUILD_ROUND_LIMIT_HIT and QA_TIMEOUT). DRY by default.

    python3 tools/event_writers_tick.py --kv [--apply --live-file FILE]
    python3 tools/event_writers_tick.py --db LEDGER.db
    python3 tools/event_writers_tick.py --print-cron --db LEDGER.db [--python PATH] [--checkout DIR] [--logs-dir DIR]

Dry: the ledger is opened read-only, tick(live=False) runs, one `would write <EVENT> <ticket>` line per due event, then ONE summary line
    event_writers_tick live=<0|1> round_limit=<n> qa_timeout=<n> not_written=<n>
and the file is not changed. --apply needs --live-file FILE, a regular file a person made (no symlink, FIFO or folder); without it REFUSED, exit 2, nothing opened for writing.
With it the ledger (it must exist) is opened with db.migrate and tick(live=True) writes each event once (`wrote <EVENT> <ticket>`); a second run writes 0.
Exit 0 = done or nothing due, 2 = anything NOT CHECKED (a not_written entry, a --db that is missing, a FIFO, a folder, a symlink, not sqlite or not a ledger), REFUSED or a usage error. Never a traceback.
ONE LEDGER (ruling 30-11, row 2031): --kv reads the KV rows and the stage moves of the stream ENGINE_EVENTS and writes each due event as a typed record on ENGINE_EVENTS.event.<ticket> (msg id event-writers:<sid>, basis event_writers_tick; a rerun is a duplicate; dry writes nothing).
--db is the legacy DRY reader of a sqlite file: `--db --apply` and `--kv` with `--db` are REFUSED, the sqlite ledger is never written. LIMIT (Romanoff PM 03-12): --kv counts round_limit from QA_FAILED moves (3 -> 2) only, build-exit fails are not in ENGINE_EVENTS and the exit run log is not read.
--print-cron only PRINTS two lines (the mkdir comment and the dry crontab line at minute 49 under flock and `timeout -k 10 600`); it installs nothing and never carries --apply.
NOT CHECKED: the tower python and the tower ledger path; no real KV, GitHub, wo.py, crontab or clock is used in the tests."""
import argparse
import json
import os
import shlex
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (open_regular, safe_line: the one copy)
import shadow_daily  # noqa: E402  (open_ledger: the read-only opener of a ledger file)
from bifrost import db, event_writers, kv_ledger, stage_events  # noqa: E402

CRON_MINUTE = 49      # not 7, 11, 14, 17, 20, 31, 37, 43
CRON_TIMEOUT = "timeout -k 10 600"
REFUSED_APPLY_DB = "REFUSED: --db --apply writes no sqlite ledger; use --kv"
REFUSED_BOTH = "REFUSED: --kv and --db together"
REFUSED_NONE = "REFUSED: needs --kv or --db LEDGER"
KV_BY = "event-writers-tick"
BASIS = "event_writers_tick"
STAGE_PREFIX = "ENGINE_EVENTS.stage."
EVENT_SUBJECT = "ENGINE_EVENTS.event.%s"
SWITCH_REFUSED = "REFUSED: --apply needs --live-file FILE and that file must exist"
EVENTS = (("round_limit", "BUILD_ROUND_LIMIT_HIT"), ("qa_timeout", "QA_TIMEOUT"))


def check_regular(path):
    """-> None, or the reason a --db or --live-file path is not a regular file (opened and closed at once: a FIFO cannot hang this)"""
    try:
        os.close(exit_tick.open_regular(path, os.O_RDONLY))
    except OSError as e:
        return "not a regular file that can be read (%s)" % (type(e).__name__)
    return None


def cron_lines(a):
    logs = a.logs_dir or os.path.join(os.path.dirname(os.path.abspath(a.db)), "logs")
    lock = os.path.join(os.path.dirname(os.path.abspath(a.db)), "event-writers-tick.cron.lock")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "event_writers_tick.py")
    cmd = "%s %s --db %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.db))
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs),
            "%d * * * * %s flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, CRON_TIMEOUT, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "event-writers-tick.out")))]


class StageOnly:
    """the stage moves of a raw stream read: read_all() -> the stage subjects only (stage_events.read_events refuses any other line)"""
    def __init__(self, raw):
        self.raw = raw

    def read_all(self):
        return [m for m in self.raw if m[0].startswith(STAGE_PREFIX)]


def default_source():
    """-> (rows, failed lines, store) of the live KV and ENGINE_EVENTS; raises kv_ledger.NotChecked. NOT CHECKED: never run against the live tower (no NATS here)."""
    import asyncio
    from bifrost import stage_events_store
    kvl = kv_ledger.open_live(KV_BY)
    try:
        rows, failed = kvl.rows(), kvl.failed_lines()
    finally:
        kvl.close()
    reader, app = stage_events_store.open_reader(), stage_events_store.LazyAppender()

    class Live:
        def read_all(self):
            return reader.read_all()

        def append(self, subject, payload, msg_id):
            return asyncio.run(app.append(subject, payload, msg_id))
    return rows, failed, Live()


def due_events(rows, evs, written, now, hours, nc=None):
    """PURE. -> [(key, name, ticket, sid, event, ts)] of the events due now, in ticket order. evs: stage events oldest first; written: the set of source ids already on the trail.
    round_limit: the row is at Build and its current cycle (the latest move into stage 2 from another stage that is not a QA_FAILED, 3 -> 2) holds ROUND_LIMIT QA_FAILED moves; the id holds the cycle's source_rev.
    qa_timeout: the row is at QA and the latest move into stage 3 is `hours` old or more."""
    limit, out = event_writers.ROUND_LIMIT, []
    for t in sorted(rows):
        try:
            stage, _ = kv_ledger.engine_view(rows[t])
        except kv_ledger.NotChecked as e:      # row 1878 step 6b: an old-numbered row is skipped, never stops the tick; said as a line
            if nc is not None:
                nc.append("NOT CHECKED: ticket %s: %s" % (t, e))
            continue
        if not evs and stage in (2, 3):      # row 2193: a purged or lost stream reads as nothing due, so it is said (rc 2), never a pass
            if nc is not None:
                nc.append("NOT CHECKED: ticket %s: the ENGINE_EVENTS stream holds no stage move, a due event cannot be told" % t)
            continue
        mine = [e for e in evs if e["ticket"] == t]
        if evs and stage in (2, 3) and not any(e["to"] == stage for e in mine):      # row 2193 item 10: a row at Build or QA with no move-in event of its own
            if nc is not None:
                nc.append("NOT CHECKED: ticket %s: no move into stage %d on the ENGINE_EVENTS stream, a due event cannot be told" % (t, stage))
            continue
        if stage == 2:
            start, fails = None, []
            for e in mine:
                failed = e["from"] == 3 and e["to"] == 2
                if e["to"] == 2 and e["from"] != 2 and not failed:
                    start, fails = e, []
                elif failed and start is not None:
                    fails.append(e)
            sid = "round-limit:%s:c%s:%d" % (t, start["source_rev"] if start else None, limit)
            if start is not None and len(fails) >= limit and sid not in written:
                out.append(("round_limit", "BUILD_ROUND_LIMIT_HIT", t, sid, {"type": "BUILD_ROUND_LIMIT_HIT", "limit": limit}, fails[-1]["ts"]))
        elif stage == 3:
            ins = [e["ts"] for e in mine if e["to"] == 3]
            sid = "qa-timeout:%s:%s" % (t, ins[-1] if ins else None)
            if ins and now - ins[-1] >= hours * event_writers.HOUR and sid not in written:
                out.append(("qa_timeout", "QA_TIMEOUT", t, sid, {"type": "QA_TIMEOUT", "wait_s": hours * event_writers.HOUR}, ins[-1] + hours * event_writers.HOUR))
    return out


def written_ids(raw):
    """-> the source ids of the typed records on ENGINE_EVENTS.event.*; raises ValueError when one is not JSON"""
    got = set()
    for s, b in raw:
        if s.startswith("ENGINE_EVENTS.event."):
            sid = json.loads(b).get("source_id")
            if isinstance(sid, str):
                got.add(sid)
    return got


def main_kv(a, out, now, hours, source):
    try:
        rows, failed, store = (source or default_source)()
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: --kv source: %s" % type(e).__name__)
        return 2
    hours = hours if hours is not None else event_writers.qa_timeout_hours()
    if not event_writers._hour(hours):
        out("NOT CHECKED: the QA_TIMEOUT hour is not a whole number above 0")
        return 2
    try:
        raw = store.read_all()
        evs, why = stage_events.read_events(StageOnly(raw))
        if evs is None:
            raise ValueError(why)
        done = written_ids(raw)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the ENGINE_EVENTS read: %s" % (str(e)[:120] or type(e).__name__))
        return 2
    try:      # row 2037: the whole due list is built here, before the first line or write; a source that is not a table of dict rows is NOT CHECKED
        if not isinstance(rows, dict):
            raise TypeError("the rows are a %s, not a table" % type(rows).__name__)
        skipped = []
        due = due_events(rows, evs, done, now, hours, nc=skipped)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the due events could not be made: %s" % (str(e)[:120] or type(e).__name__))
        return 2
    for ln in list(failed or ()) + skipped:
        out(ln)
    rep = {"live": a.apply, "round_limit": [], "qa_timeout": [], "not_written": []}
    for key, name, t, sid, ev, ts in due:
        if a.apply:
            rec = {"ticket": t, "source": "event-writers", "source_id": sid, "event": ev, "actor": "engine", "role": event_writers.ROLE, "ts": ts, "basis": BASIS}
            try:
                if store.append(EVENT_SUBJECT % t, json.dumps(rec, sort_keys=True).encode(), "event-writers:" + sid) is False:      # row 2193: False = not written (a held msg id): not counted, said
                    rep["not_written"].append({"ticket": t, "event": key, "why": "the append returned False (the message id is already held)"})
                    continue
            except Exception as e:      # noqa: BLE001
                rep["not_written"].append({"ticket": t, "event": key, "why": "%s: %s" % (type(e).__name__, str(e)[:200])})
                continue
        rep[key].append(t)
        out("%s %s %s" % ("wrote" if a.apply else "would write", name, t))
    for n in rep["not_written"]:
        out("NOT CHECKED: %s: %s: %s" % (n["ticket"], n["event"], n["why"]))
    out("event_writers_tick live=%d round_limit=%d qa_timeout=%d not_written=%d" % (1 if a.apply else 0, len(rep["round_limit"]), len(rep["qa_timeout"]), len(rep["not_written"])))
    return 2 if rep["not_written"] or failed or skipped else 0


def main(argv=None, out=print, now=None, hours=None, source=None):
    """a crash that is not a named case is NOT CHECKED, exit 2: never a traceback (KeyboardInterrupt and SystemExit pass)"""
    raw, out = out, (lambda x: raw(exit_tick.safe_line(x)))
    args = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--live-file")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--checkout")
    ap.add_argument("--logs-dir")
    try:
        a = ap.parse_args(args)
    except SystemExit:
        return 2
    if a.print_cron and a.apply:
        out("REFUSED: --print-cron never takes --apply")
        return 2
    if a.kv and a.db:
        out(REFUSED_BOTH)
        return 2
    if a.db and a.apply:
        out(REFUSED_APPLY_DB)
        return 2
    if not a.kv and not a.db:
        out(REFUSED_NONE)
        return 2
    if a.print_cron and a.kv:
        out("REFUSED: --print-cron takes --db, not --kv")
        return 2
    if a.print_cron:
        if a.apply:
            out("REFUSED: --print-cron never takes --apply")
            return 2
        for ln in cron_lines(a):
            out(ln)
        return 0
    if a.apply and not (a.live_file and check_regular(a.live_file) is None):
        out(SWITCH_REFUSED)
        return 2
    if a.kv:
        return main_kv(a, out, int(now if now is not None else time.time()), hours, source)
    why = check_regular(a.db)
    if why:
        out("NOT CHECKED: --db %s: %s" % (a.db, why))
        return 2
    con = None
    try:
        con = shadow_daily.open_ledger(a.db)
        if con is None:
            out("NOT CHECKED: --db %s: not a sqlite ledger file" % a.db)
            return 2
        rep = event_writers.tick(con, int(now if now is not None else time.time()), live=False)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: --db %s: %s" % (a.db, type(e).__name__))
        return 2
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:      # noqa: BLE001
                pass
    verb = "wrote" if rep["live"] else "would write"
    for key, name in EVENTS:
        for t in rep[key]:
            out("%s %s %s" % (verb, name, t))
    for n in rep["not_written"]:
        out("NOT CHECKED: %s: %s: %s" % (n["ticket"], n["event"], str(n["why"]).replace("NOT CHECKED: ", "", 1)))
    out("event_writers_tick live=%d round_limit=%d qa_timeout=%d not_written=%d" % (1 if rep["live"] else 0, len(rep["round_limit"]), len(rep["qa_timeout"]), len(rep["not_written"])))
    return 2 if rep["not_written"] else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("event_writers_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
