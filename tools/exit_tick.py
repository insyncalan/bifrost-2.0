#!/usr/bin/env python3
"""exit_tick: the caller of engine/bifrost/exit_driver.drive_exit (G11, plan row 1926). It reads the tickets at stage 2 that carry a Ready for QA signal from a file, the exit_check facts of each from a file, and the heads already checked from a done file,
and hands them to the driver. It decides nothing itself: the checks are exit_check's, the event and the job are the driver's.

    python3 tools/exit_tick.py --tickets FILE [--facts FILE] [--done FILE] [--apply]
    python3 tools/exit_tick.py --runlog FEED_RUN_LOG --db LEDGER [--facts FILE] [--done FILE] [--apply]
    python3 tools/exit_tick.py --kv --runlog FEED_RUN_LOG [--facts FILE] [--done FILE] [--outbox FILE] [--apply]

--tickets: {"<ticket>": {"stage": int, "ready_for_qa": {head, pr, ticket, actor, time}|null, "builder": str|null}}. Only a ticket at stage 2 with a Ready for QA signal is driven (the driver's own filter); the number of such tickets is the `tickets` count.
--facts: {"<ticket>": exit_check facts}. A ticket with no facts, or facts with no 40-hex sha head, is NOT CHECKED, never a pass. A facts file that cannot be read is NOT CHECKED (exit 2).
Every input (--tickets, --facts, --done) must be a regular file: checked with lstat, opened with O_NONBLOCK|O_NOFOLLOW, checked again with fstat (a FIFO cannot hang the run, a symlink or a folder is refused); read at most MAX_INPUT bytes; bad UTF-8 or json nested too deep is NOT CHECKED, never a traceback. A --done file that does not exist is empty; one that exists and is not a good file is NOT CHECKED.
--done: a json list of [ticket, head] pairs already checked (default: none). A pair in it is not checked again; --apply needs it (REFUSED without). Only a successful LIVE write adds a pair; a dry run never writes the file; a done file that cannot be read is NOT CHECKED (nothing is driven).
Dry is the default: nothing is written. With no writer named (no --db, no injected writer) `--apply` writes nothing and exits 2 with "REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named" (WRITER stays None).
--db LEDGER names the writer (row 1968): ledger_writer = the BUILD_EXIT_CHECKED event through ledger.submit (Dum-E, source exit_tick, source_id BUILD_EXIT_CHECKED:<ticket>:<head>, so once per ticket and head) and the builder job through outbox_job_writer (ledger outbox, one row per ticket and head, nothing sent). A run that names it prints `exit_tick writer=ledger-event+outbox-job` before the summary.
--runlog (with --db, instead of --tickets): the Ready for QA signal is the READY_FOR_QA event the Collector makes (collector.py _pr), kept by the feed in its run log (feed.run_once counter trigger_log: name, ticket, head_sha, actor, time, evidence, event_id; one json line per run, written by tools/feed_events.py --run-log). The
latest event of each ticket at stage 2 in the LEDGER (ticket_state) is its signal: {head, pr (the number in the event id github:pr:<n>:ready:..., cross-checked with the evidence PR url: a mismatch or no id is NOT CHECKED), ticket, actor, time}; the builder is the latest BOARD_SET team order of the ledger outbox, else None. No row field is read or added. A stage 2 ticket with no event, an event whose head is not 40-hex or whose evidence is not a PR url, is NOT CHECKED, never driven; a run log line that is not json or a log that cannot be read is NOT CHECKED (nothing driven).
--kv (row NEW-N1a, instead of --db and --tickets; tower python): the tickets at engine stage 2 and their builder (the row field `builder`, None when absent or not text) come from the live KV (the KV opener, by "exit-tick"); the signal stays the feed run log. A pass with --apply is ONE kvl.move(ticket, "3", cmd="exit-tick", if_rev=<the revision read>), then the pair goes to the done file; a move that did not happen (not applied, revision changed, guard refused) is NOT CHECKED and no done pair. A fail with --apply is its job row only (EXIT_CHECK_JOB, one per ticket and head) in the --outbox file; the row stays at 2. --kv --apply needs --outbox and --done; a flag mix that breaks this is REFUSED before the KV is opened. Dry opens no file and moves nothing.
Output: a NOT CHECKED line per ticket not checked, one line per event and job, then ONE summary line (the wrapper reads only stdout):
    exit_tick tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n>        ('-' for a count that cannot be read)
Exit 0 = ok (or nothing to do), 2 = anything NOT CHECKED, a bad argument or REFUSED.
LIMIT: not run against the live KV, GitHub, Dum-E, wo.py or the tower crontab (NOT CHECKED).
LIMIT: the facts file is hand-made input: a hand-made facts file that says pass writes a pass event, and nothing produces the facts file yet (its producer is a separate row).
"""
import argparse
import json
import os
import re
import sqlite3
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import db, exit_driver, ledger  # noqa: E402

WRITER = None          # first PR: no BUILD_EXIT_CHECKED writer is named (Q1)
JOB_KIND = "EXIT_CHECK_JOB"
REFUSED_APPLY = "REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named"
ACTOR, ROLE, SOURCE = "dume", "Dum-E", "exit_tick"
WRITER_NAME = "ledger-event+outbox-job"
REFUSED_KV_FLAGS = "REFUSED: --kv needs --runlog and takes neither --db nor --tickets"
REFUSED_KV_APPLY = "REFUSED: --kv --apply needs --outbox and --done (the job rows and the checked heads must be kept)"
KV_PREFIX = "the event was not written: KvStop: "      # how drive() words a KvStop from kv_writer
SHA40 = re.compile(r"^[0-9a-f]{40}\Z")
PR_URL = re.compile(r"\Ahttps://github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/pull/([0-9]{1,15})/?\Z")
READY_ID = re.compile(r"^github:pr:([0-9]{1,15}):ready:")      # the READY_FOR_QA event id (collector.py:108): the PR number is in it
NO_COUNTS = "exit_tick tickets=- checked=- jobs=- written=- not_checked=-"
MAX_INPUT = 8 * 1024 * 1024      # an input file (tickets, facts, done) bigger than this is NOT CHECKED, never read whole


def safe_line(x):
    """one printable line: a lone surrogate or a control character (a newline could forge a summary line) is escaped, never raised on"""
    x = str(x).encode("utf-8", "backslashreplace").decode("utf-8")
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: "\\x%02x" % ord(m.group()), x)


def _signal_matches(tickets, facts):
    """-> (tickets, facts, not_checked) for the --runlog source: a ticket whose facts say another head, or another PR, than its READY_FOR_QA event is NOT CHECKED (taken out, nothing written); the check never runs on facts of a head that was not reported ready.
    A ticket with no facts yet stays in (the driver lists it as not gathered)."""
    keep, bad = {}, []
    for t, v in tickets.items():
        sig, f = (v.get("ready_for_qa") if isinstance(v, dict) else None), facts.get(t)
        if isinstance(sig, dict) and isinstance(f, dict):
            fsig = f.get("ready_for_qa")
            fpr = fsig.get("pr") if isinstance(fsig, dict) else None
            if f.get("head") != sig.get("head"):
                bad.append({"ticket": t, "why": "the facts are for head %s, the READY_FOR_QA event is for head %s" % (str(f.get("head"))[:8], str(sig.get("head"))[:8])})
                continue
            if fpr is None or str(fpr) != str(sig.get("pr")):
                bad.append({"ticket": t, "why": "the facts name PR %s, the READY_FOR_QA event names PR %s" % (fpr, sig.get("pr"))})
                continue
        keep[t] = v
    return keep, facts, bad


def _stale_heads(tickets, facts):
    """-> (tickets, bad) for the --tickets source (Row 2177): a ticket whose facts (full sha head) say another head than the ticket's own ready_for_qa signal is NOT CHECKED (taken out, nothing written),
    the same signal source as the --runlog check. A ticket with no signal dict, no facts or facts with no full sha head stays in (the driver lists it)."""
    keep, bad = {}, []
    for t, v in tickets.items():
        sig, f = (v.get("ready_for_qa") if isinstance(v, dict) else None), facts.get(t)
        fh = f.get("head") if isinstance(f, dict) else None
        if isinstance(sig, dict) and isinstance(fh, str) and SHA40.match(fh) and fh != sig.get("head"):
            bad.append({"ticket": t, "why": "the facts are for head %s, the ticket's ready_for_qa is for head %s" % (fh[:8], str(sig.get("head"))[:8])})
            continue
        keep[t] = v
    return keep, bad


def driven(tickets):
    """the tickets the driver will look at: stage 2 with a Ready for QA signal (the driver's own filter)"""
    return [t for t, v in tickets.items() if isinstance(v, dict) and v.get("stage") == exit_driver.STAGE and v.get("ready_for_qa")]


def drive(tickets, facts_of, apply=False, writer=None, done=()):
    """drive_exit, dry unless apply is exactly True; the report also holds `tickets`, the count handed to the driver.
    The driver is called once per ticket: one that raises (malformed facts) is NOT CHECKED for that ticket, the others still run."""
    rep = {"shadow": apply is not True, "writes": 0, "events": [], "jobs": [], "checked": [], "not_checked": []}
    if apply is True and not callable(writer):
        return exit_driver.drive_exit(tickets, facts_of, live=True, write=writer, done=done)      # the driver's own refusal
    for t in sorted(tickets, key=str):
        try:
            r = exit_driver.drive_exit({t: tickets[t]}, facts_of, live=apply is True, write=writer, done=done)
        except Exception as e:      # noqa: BLE001
            if t in driven(tickets):
                rep["not_checked"].append({"ticket": t, "why": "the exit check failed on this ticket's data (%s), it was not checked" % type(e).__name__})
            continue
        rep["writes"] += r["writes"]
        for k in ("events", "jobs", "checked", "not_checked"):
            rep[k].extend(r[k])
    rep["tickets"] = len(driven(tickets))
    return rep


def outbox_job_writer(con, now):
    """-> write(item): the builder job goes to the ledger outbox, ONE row per ticket and head (INSERT OR IGNORE on the key), as rework_tick records its job; nothing is sent.
    item: {ticket, event, job|None}; the head is the one in the event. An item with no job writes no row (the event writer is not named yet). A junk item raises ValueError."""
    def write(item):
        if not isinstance(item, dict) or not isinstance(item.get("event"), dict):
            raise ValueError("not an item")
        job, t, head = item.get("job"), item.get("ticket"), item["event"].get("head")
        if not job:
            return
        if not (isinstance(t, str) and t.strip()) or not (isinstance(head, str) and len(head) >= 8):
            raise ValueError("item needs a ticket and a head")
        ledger.outbox_put(con, t, JOB_KIND, job, "%s:%s:%s" % (JOB_KIND, t, head[:8]), now)
        con.commit()
    return write


def ledger_writer(con, now):
    """-> write(item): the BUILD_EXIT_CHECKED event goes to the ledger through ledger.submit (Dum-E, id exit_tick:BUILD_EXIT_CHECKED:<ticket>:<head>: the same ticket and head twice is a duplicate, no new event), then the builder job through
    outbox_job_writer. Submit first, as rework_tick does: a rejected event raises, so it is not a done check and no job is left behind. item: {ticket, event, job|None}. A junk item raises ValueError."""
    put = outbox_job_writer(con, now)

    def write(item):
        if not isinstance(item, dict) or not isinstance(item.get("event"), dict):
            raise ValueError("not an item")
        t, ev = item.get("ticket"), item["event"]
        head = ev.get("head")
        if not (isinstance(t, str) and t.strip()) or not (isinstance(head, str) and SHA40.match(head)):
            raise ValueError("item needs a ticket and a 40-hex head")
        sid = "BUILD_EXIT_CHECKED:%s:%s" % (t, head)
        if con.execute("SELECT 1 FROM event_log WHERE event_id = ?", ("%s:%s" % (SOURCE, sid),)).fetchone() is None:      # a re-run after a lost done-file save: the event is in, ts is the wall clock and is part of the content hash, so a second submit would be REJECTED and the fail job lost
            got = ledger.submit(con, {"ticket": t, "source": SOURCE, "source_id": sid, "event": ev, "actor": ACTOR, "role": ROLE, "ts": now}, now=now)
            if got["status"] == "rejected":
                raise ValueError("the ledger refused the event: %s" % got.get("reason"))
        put(item)
    return write


def _runlog_events(path):
    """{ticket: the latest READY_FOR_QA entry of the feed run log's trigger_log}: later line wins, later entry in a line wins. Reads at most the last MAX_INPUT bytes (a cut first line is dropped); a line that is not json, or a line that is not an object, raises ValueError."""
    fd = open_regular(path, os.O_RDONLY)
    try:
        size = os.fstat(fd).st_size
        start = max(0, size - MAX_INPUT)
        os.lseek(fd, start, os.SEEK_SET)
        data = b""
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    lines = data.split(b"\n")
    if start:
        lines = lines[1:]
    latest = {}
    for raw in lines:
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as e:
            raise ValueError("a run log line is not json (%s)" % type(e).__name__) from None
        if not isinstance(rec, dict):
            raise ValueError("a run log line is not an object")
        log = rec.get("trigger_log") or []
        if not isinstance(log, list):
            raise ValueError("trigger_log is not a list")
        for e in log:
            if isinstance(e, dict) and e.get("name") == "READY_FOR_QA" and e.get("ticket") is not None:
                latest[str(e["ticket"])] = e
    return latest


def _signal_of(e, t):
    """-> (signal {head, pr, ticket, actor, time} | None, why | None) from the latest READY_FOR_QA run log entry `e` of ticket t (None = no entry): the one set of checks the --db and the --kv sources share"""
    if e is None:
        return None, "no READY_FOR_QA event in the feed run log, the exit check was not run"
    if not (isinstance(e.get("head_sha"), str) and SHA40.match(e["head_sha"])):
        return None, "the READY_FOR_QA event has no 40-hex head, the exit check was not run"
    if not (isinstance(e.get("event_id"), str) and READY_ID.match(e["event_id"])):
        return None, "the READY_FOR_QA event has no pr:<n>:ready id, the exit check was not run"
    if not (isinstance(e.get("evidence"), str) and PR_URL.search(e["evidence"])):
        return None, "the READY_FOR_QA event names no PR (evidence is not a PR url), the exit check was not run"
    if int(PR_URL.search(e["evidence"]).group(1)) != int(READY_ID.match(e["event_id"]).group(1)):
        return None, "the READY_FOR_QA event id and its evidence url name different PRs, the exit check was not run"
    return {"head": e["head_sha"], "pr": int(READY_ID.match(e["event_id"]).group(1)), "ticket": t, "actor": e.get("actor"), "time": e.get("time")}, None


def tickets_from_runlog(path, con):
    """-> (tickets, not_checked): the --tickets input made from the READY_FOR_QA events of the feed run log (the Collector's event, no row field) and the ledger `con` (read only: ticket_state for the stage, the outbox BOARD_SET team order for the builder).
    One entry per ticket at stage exit_driver.STAGE; ready_for_qa is {head, pr, ticket, actor, time} from the event, or None. not_checked: [{ticket, why}] for a stage 2 ticket with no event, no 40-hex head, or no PR number in the event id and the evidence url that agree."""
    events = _runlog_events(path)
    tickets, nc = {}, []
    for r in con.execute("SELECT ticket FROM ticket_state WHERE stage = ? ORDER BY ticket", (exit_driver.STAGE,)).fetchall():
        t = str(r[0])
        b = con.execute("SELECT payload FROM outbox WHERE ticket = ? AND kind = 'BOARD_SET' ORDER BY id DESC", (t,)).fetchall()
        builder = None
        for (payload,) in b:
            try:
                p = json.loads(payload)
            except ValueError:
                continue
            if isinstance(p, dict) and p.get("field") == "team" and isinstance(p.get("value"), str) and p["value"].strip():
                builder = p["value"]
                break
        sig, why = _signal_of(events.get(t), t)
        tickets[t] = {"stage": exit_driver.STAGE, "ready_for_qa": sig, "builder": builder}
        if why:
            nc.append({"ticket": t, "why": why})
    return tickets, nc


def open_regular(path, flags, mode=0o666):
    """lstat, then open without ever blocking and never through a symlink, then fstat: only a regular file is opened (a FIFO would hang, a symlink or a folder is refused). Raises OSError."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode):
            raise OSError("%s is not a regular file" % os.path.basename(path))
    except FileNotFoundError:
        if not flags & os.O_CREAT:
            raise
    fd = os.open(path, flags | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, mode)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("%s is not a regular file" % os.path.basename(path))
    except BaseException:
        os.close(fd)
        raise
    return fd


def _load(path):
    """the json in a regular file of at most MAX_INPUT bytes; a FIFO, a symlink, a folder, bad UTF-8, nesting too deep for json: ValueError or OSError (the caller says NOT CHECKED)"""
    fd = open_regular(path, os.O_RDONLY)
    try:
        data = b""
        while len(data) <= MAX_INPUT:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > MAX_INPUT:
        raise ValueError("file too big (over %d bytes)" % MAX_INPUT)
    try:
        return json.loads(data.decode("utf-8"))
    except RecursionError:
        raise ValueError("json nested too deep") from None


def _tickets_from_ledger(runlog, dbpath):
    """tickets_from_runlog over a read-only open of the ledger file (never made here; a missing file raises sqlite3.OperationalError, the caller says NOT CHECKED)"""
    con = sqlite3.connect("file:%s?mode=ro" % Path(dbpath).resolve(), uri=True)
    con.row_factory = sqlite3.Row
    try:
        return tickets_from_runlog(runlog, con)
    finally:
        con.close()


def _pairs(v):
    if not isinstance(v, list) or not all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x) for x in v):
        raise ValueError("the done file must be a list of [ticket, head] pairs")
    return {(a, b) for a, b in v}


def _save(path, pairs):
    tmp = path + ".tmp"
    try:
        os.remove(tmp)      # a leftover or planted temp name is never written through
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o666)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(sorted([a, b] for a, b in pairs), f)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, path)


def main(argv=None, out=print, writer=None):
    """a crash that is not one of the named cases is NOT CHECKED, exit 2, with the summary line: never a traceback; every printed line is escaped (safe_line)"""
    raw, out = out, (lambda x: raw(safe_line(x)))
    try:
        return _main(argv, out, writer)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: exit_tick crashed (%s), nothing more done" % type(e).__name__)
        out(NO_COUNTS)
        return 2


def _main(argv, out, writer):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tickets")
    ap.add_argument("--runlog", help="the feed run log (json lines with trigger_log): the READY_FOR_QA events; needs --db, replaces --tickets")
    ap.add_argument("--db", help="the ledger file: the stage of each ticket, the builder, and (with --apply) the writer of the event and the job")
    ap.add_argument("--facts")
    ap.add_argument("--done")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db and --tickets; needs --runlog; --apply needs --outbox and --done; tower python only")
    ap.add_argument("--outbox", help="--kv --apply: the outbox-only file for the job rows")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.kv:
        import exit_tick_kv      # the --kv code lives in tools/exit_tick_kv.py
        return exit_tick_kv.main_kv(a, out)
    if bool(a.tickets) == bool(a.runlog) or (a.runlog and not a.db) or (a.db and not a.runlog):
        ap.print_usage(sys.stderr)      # exactly one of --tickets or --runlog; --runlog and --db go together
        return 2
    writer = writer or WRITER
    if a.apply and not callable(writer) and not a.db:
        out(REFUSED_APPLY)
        out(NO_COUNTS)
        return 2
    if a.apply and not a.done:
        out("REFUSED: --apply needs --done (the checked heads must be kept)")
        out(NO_COUNTS)
        return 2
    pre_nc = []
    try:
        if a.runlog:
            tickets, pre_nc = _tickets_from_ledger(a.runlog, a.db)
        else:
            tickets = _load(a.tickets)
        if not isinstance(tickets, dict):
            raise ValueError("the tickets file must hold a json object")
        done = _pairs(_load(a.done)) if a.done and os.path.lexists(a.done) else set()
    except (OSError, ValueError, RecursionError, sqlite3.Error) as e:
        out("NOT CHECKED: tickets or done file not read (%s: %s), nothing driven" % (type(e).__name__, e))
        out(NO_COUNTS)
        return 2
    facts, rc = {}, 0
    try:
        facts = _load(a.facts) if a.facts else {}
        if not isinstance(facts, dict):
            raise ValueError("the facts file must hold a json object")
    except (OSError, ValueError, RecursionError) as e:
        out("NOT CHECKED: facts file not read (%s: %s), no ticket can be checked" % (type(e).__name__, e))
        facts, rc = {}, 2
    if a.runlog:
        tickets, facts, bad = _signal_matches(tickets, facts)
        pre_nc = pre_nc + bad
    if not a.runlog:
        tickets, bad = _stale_heads(tickets, facts)
        pre_nc = pre_nc + bad
    con = None
    try:
        if a.apply and a.db and not callable(writer):
            con = db.migrate(db.connect(a.db))
            writer = ledger_writer(con, int(time.time()))
            out("exit_tick writer=" + WRITER_NAME)
        rep = drive(tickets, lambda t: facts.get(t), apply=a.apply, writer=writer, done=done)
    finally:
        if con is not None:
            con.close()
    return _report(rep, pre_nc, [], a, done, out, rc)


def _report(rep, pre_nc, raw_lines, a, done, out, rc):
    """print the NOT CHECKED, event and job lines and the one summary line; with --apply save the done pairs. raw_lines are whole NOT CHECKED lines (the --kv source). -> exit code"""
    rep["not_checked"] = pre_nc + rep["not_checked"]
    for l in raw_lines:
        out(l)
    for n in rep["not_checked"]:
        out("NOT CHECKED: ticket %s: %s" % (n["ticket"], n["why"][len(KV_PREFIX):] if n["why"].startswith(KV_PREFIX) else n["why"]))
    for e in rep["events"]:
        out("%s: ticket %s BUILD_EXIT_CHECKED %s head %s" % ("written" if a.apply else "would write", e["ticket"], e["event"]["result"], str(e["event"]["head"])[:8]))
    for j in rep["jobs"]:
        out("%s: ticket %s job %s to %s, failing %s" % ("written" if a.apply else "would write", j["ticket"], j["kind"], j["lead"], ",".join(x["check"] for x in j["failing"])))
    if a.apply and rep["checked"]:
        try:
            _save(a.done, done | set(rep["checked"]))
        except (OSError, ValueError) as e:
            out("NOT CHECKED: done file not written (%s: %s), these heads are taken again next run" % (type(e).__name__, e))
            rc = 2
    if rep["not_checked"] or raw_lines:
        rc = 2
    out("exit_tick tickets=%d checked=%d jobs=%d written=%d not_checked=%d" % (rep["tickets"], len(rep["checked"]), len(rep["jobs"]), rep["writes"], len(rep["not_checked"]) + len(raw_lines)))
    return rc




if __name__ == "__main__":
    sys.exit(main())
