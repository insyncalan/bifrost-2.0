#!/usr/bin/env python3
"""G13 (forward row T22): the caller of rework_driver.drive_rework. It reads the tickets at 4R from the ledger and the rework facts of each from a json file (nothing is read from GitHub),
builds each REWORK_SUBMITTED with rework.submit, and hands them to the driver. Only with --apply (live) is a PASS written to the ledger (feed.envelope -> ledger.submit, role Dum-E, source_id
REWORK_SUBMITTED:<fixed head 8>), which moves the ticket 4R -> 4 (T22). With --apply the fail job (T21 keeps the ticket in 4R) goes to the ledger outbox (outbox_writer, one row per ticket and head); a pass writes no outbox row: the `queue` label comes from tools/queue_tick.py, which reads the KV rows at stage 4. The outbox is a table of the sqlite ledger file and nothing is sent from here.
A write that fails is NOT CHECKED and listed; the ticket is still 4R, so the next run takes it again. A ticket with no facts in the file is NOT CHECKED, never a pass.

  python3 tools/rework_tick.py --db ledger.sqlite --prs prs.json [--apply]     (no --apply: dry, nothing is written)
--prs: {"<ticket>": {"lead": str|null, "failed_head", "fixed_head", "pr_files": [..], "fix_files": [..], "proofs": {"honesty","named_tests","affected_tests": sha}, "read_head"}}   (a key open_job is REFUSED, NOT CHECKED exit 2: the open jobs come from a record, see below)
Open jobs: --db: an outbox row of kind REWORK_JOB for the ticket (idem key REWORK_JOB:<ticket>:<head8>) whose payload has no closed_at (empty or absent) is an open job; a fail of that ticket goes to held (no second job).
  A closed job (closed_at set) does not hold: a new head makes a new job. An outbox that cannot be read, or a job payload that cannot be read, is NOT CHECKED, never 'no open job'. Nothing here sets closed_at.
  --kv: the row field rework_job {head, lead, opened_at, closed_at}; same rule as --db (one function): closed_at absent, None or "" = open; a non-empty string = closed; any other value (0, false, [], {}, a number) = that ticket NOT CHECKED. A rework_job that is not an object is NOT CHECKED too.
--kv (instead of --db): the tickets at 4R are the KV rows with sub_state 'rework' (kv_ledger.engine_view gives engine 4), read once from the live KV (kv_ledger.cli_open('rework_tick')); the rework facts still come from --prs.
  A row with a `stopped` field or work == 'hold' is held (not chased); the KV holds no other work state. --kv with --db is REFUSED (exit 2).
  --kv --apply --outbox FILE: a PASS is ONE guarded KVLedger.move 4R -> 4 (sub_state ready_to_merge) and nothing else is written for it; a fail writes the job row only (the ticket stays 4R). The rows are the same as on --db (outbox_writer) and go to FILE,
  an outbox-only sqlite file (an open REWORK_JOB row in FILE holds a ticket like the row field rework_job); nothing is sent. --apply without --outbox writes nothing, exit 2. A move that is refused or fails, is NOT CHECKED (exit 2): after a failed move the ticket is still 4R and taken again next run.
  A key whose read failed, a stage outside 0..8 and a (stage, sub_state) pair outside the rules are NOT CHECKED (exit 2).
Exit: 0 done (or nothing to do), 1 the ledger refused a write, 2 not checked: the input or ledger could not be read, a ticket had no facts, or a write failed (taken again next run).
Cron (every 10 minutes, dry until the shadow check is read): */10 * * * * cd <repo> && python3 tools/rework_tick.py --db <ledger.sqlite> --prs <prs.json> >> <rework_tick.log> 2>&1"""
import argparse
import json
import os
import sqlite3
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import controls as ctl_mod, db, feed, held_row, kv_ledger, ledger, notifier, rework, rework_driver  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402

ACTOR, ROLE, SOURCE = "dume", "Dum-E", "rework_tick"
# QUEUE_KIND: retired (row N8d). No tick path writes it and no tool reads it; outbox_writer still accepts a queue item. The label comes from queue_tick over the stage-4 KV rows.
JOB_KIND, QUEUE_KIND = "REWORK_JOB", "MERGE_QUEUED_REQUEST"
OPEN_JOBS_SOURCE = "ledger outbox rows of kind REWORK_JOB, open = payload closed_at empty or absent"
OPEN_JOBS_SOURCE_KV = "KV row field rework_job {head, lead, opened_at, closed_at}, open = closed_at empty"
FLAG_REFUSED = "not checked: the key open_job in the --prs file is refused (a job is read from a record, not a flag); open_jobs_source: %s"
KEYS = ("failed_head", "fixed_head", "pr_files", "fix_files", "proofs", "read_head")


def _tickets_checked(path):
    """({ticket: {stage, work, lead}} of every ticket at 4R, [NOT CHECKED lines]) read from the ledger file read-only. Row 2192: a state that is not an object (or not json) is NOT CHECKED for THAT row, the others go on."""
    con = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve(), uri=True)
    try:
        rows = con.execute("SELECT ticket, state FROM ticket_state").fetchall()
    finally:
        con.close()
    out, bad = {}, []
    for t, s in rows:
        try:
            st = json.loads(s)
        except (ValueError, TypeError, RecursionError):
            st = None
        if not isinstance(st, dict):
            bad.append({"ticket": t, "why": "NOT CHECKED: the ledger row of ticket %s is not an object" % t})
            continue
        if st.get("state") == rework_driver.STAGE:
            out[t] = {"stage": rework_driver.STAGE, "work": st.get("work")}
    return out, bad


def _tickets(path):
    """{ticket: {stage, work, lead}} of every ticket at 4R, read from the ledger file read-only."""
    return _tickets_checked(path)[0]


def refuse_flag(prs):
    """The json flag open_job is no source of open jobs: a --prs entry that carries it is refused (ValueError, NOT CHECKED), the message names the source."""
    if not isinstance(prs, dict) or not all(isinstance(v, dict) for v in prs.values()):
        raise ValueError("not checked: the rework file must be an object of ticket -> facts (an object)")
    if any("open_job" in v for v in prs.values()):
        raise ValueError(FLAG_REFUSED % OPEN_JOBS_SOURCE)


def _empty(x):
    return x is None or (isinstance(x, str) and not x.strip())


def job_state(rec, t):
    """ONE rule for both sources. rec is the job record (an object). Returns (state, why): closed_at absent / None / '' = ('open', None); a non-empty string = ('closed', None);
    anything else (0, false, [], {}, a number, a list) = (None, why): that ticket is NOT CHECKED, never 'closed', never 'open'."""
    c = rec.get("closed_at")
    if c is not None and not isinstance(c, str):
        return None, "closed_at of the job record is not a string (ticket %s)" % t
    return ("open" if _empty(c) else "closed"), None


def open_jobs_db(con):
    """(open tickets, {ticket: why unreadable}) over the outbox rows of kind REWORK_JOB, read only. A payload that is not an object, or whose closed_at is not a string, is unreadable for its ticket;
    an unreadable ticket is never counted as 'no open job'. A read error of the outbox itself raises sqlite3.Error (the caller says NOT CHECKED)."""
    opened, bad = set(), {}
    for t, payload in con.execute("SELECT ticket, payload FROM outbox WHERE kind = ? ORDER BY id", (JOB_KIND,)).fetchall():
        try:
            p = json.loads(payload)
        except ValueError:
            p = None
        if not isinstance(p, dict):
            bad[t] = "the job row of ticket %s cannot be read" % t
            continue
        state, why = job_state(p, t)
        if why:
            bad[t] = why
        elif state == "open":
            opened.add(t)
    return opened, bad


def open_jobs_kv(rows):
    """PURE. (open tickets, {ticket: why unreadable}) over KV rows {ticket: row dict}: rework_job absent or None = no job; an object is judged by job_state; anything else is unreadable."""
    opened, bad = set(), {}
    for t, r in rows.items():
        j = r.get("rework_job") if isinstance(r, dict) else None
        if j is None:
            continue
        if not isinstance(j, dict):
            bad[str(t)] = "the rework_job of ticket %s cannot be read" % t
            continue
        state, why = job_state(j, t)
        if why:
            bad[str(t)] = why
        elif state == "open":
            opened.add(str(t))
    return opened, bad


class _OpenForHead:
    """Row 2192 AP2: open_jobs for drive_rework that holds a ticket only when its open job is for the head of the fail it is judging (a new head makes a new job). `heads` {ticket: {head8}} (empty = the head is unknown: the ticket holds as before)."""
    def __init__(self, opened, heads, events):
        self.opened, self.heads, self.events = set(opened), heads, events

    def __contains__(self, t):
        if t not in self.opened:
            return False
        hs, ev = self.heads.get(t), self.events.get(t)
        return not (hs and isinstance(ev, dict) and isinstance(ev.get("head_sha"), str) and ev["head_sha"][:8] not in hs)


def job_heads_kv(rows):
    """PURE. {ticket: {head8}} of the OPEN rework_job of each KV row (the job's head field)."""
    out = {}
    for t, r in rows.items():
        j = r.get("rework_job") if isinstance(r, dict) else None
        if isinstance(j, dict) and isinstance(j.get("head"), str) and j["head"].strip() and job_state(j, t)[0] == "open":
            out.setdefault(str(t), set()).add(j["head"][:8])
    return out


def job_heads_db(con):
    """{ticket: {head8}} of the open REWORK_JOB outbox rows (the head is the end of the idem key REWORK_JOB:<ticket>:<head8>)."""
    out = {}
    for t, key, payload in con.execute("SELECT ticket, idem_key, payload FROM outbox WHERE kind = ?", (JOB_KIND,)).fetchall():
        try:
            p = json.loads(payload)
            if isinstance(p, dict) and job_state(p, t)[0] == "open":
                out.setdefault(t, set()).add(key.rsplit(":", 1)[1][:8])
        except (ValueError, IndexError, RecursionError):
            continue
    return out


def _drive(tickets, rework_of, opened, bad, heads=None, events=None, **kw):
    """drive_rework over the tickets whose job record could be read; a ticket whose record could not be read is NOT CHECKED (no job, no queue, nothing decided)."""
    if heads is not None:
        opened = _OpenForHead(opened, heads, events if events is not None else {})
    rep = rework_driver.drive_rework({t: v for t, v in tickets.items() if t not in bad}, rework_of, open_jobs=opened, **kw)
    unread = [{"ticket": t, "why": "NOT CHECKED: %s" % bad[t]} for t in sorted(tickets, key=str) if t in bad]
    rep["not_checked"] = unread + rep["not_checked"]
    return rep


def _event(ev, now):
    """The REWORK_SUBMITTED event -> a Collector-shaped event -> feed.envelope, then made a Dum-E write (not a GitHub fact)."""
    head = ev["head_sha"]
    iso = datetime.fromtimestamp(now, timezone.utc).isoformat()
    e = {"name": "REWORK_SUBMITTED", "ticket": ev["ticket"], "source": SOURCE, "source_id": "REWORK_SUBMITTED:%s" % head[:8], "head_sha": head, "actor": ACTOR,
         "time": iso, "result": ev["result"], "evidence": None, "reasons": ev["reasons"]}
    env = feed.envelope(e)
    env["role"] = ROLE
    env["event"].pop("github_fact", None)
    return env


def outbox_writer(con, now):
    """-> write(item): an item goes to the ledger outbox, one row per ticket and head (INSERT OR IGNORE on the key, so a rerun adds nothing). The two tick paths pass a fail job only; a pass is not written here (the label comes from queue_tick).
    item: {ticket, job|None, queue|None, head}. A junk item raises ValueError, nothing is written. Only the live path calls it; the caller decides live."""
    def write(item):
        if not isinstance(item, dict):
            raise ValueError("not an item")
        job, queue = item.get("job"), item.get("queue")
        t, head = item.get("ticket"), item.get("head") or (job.get("head") if isinstance(job, dict) else None)
        if not (isinstance(t, str) and t.strip()) or not (isinstance(head, str) and len(head) >= 8) or (bool(job) == bool(queue)):
            raise ValueError("item needs a ticket, a head and exactly one of job or queue")
        kind, payload = (JOB_KIND, job) if job else (QUEUE_KIND, queue)
        ledger.outbox_put(con, t, kind, payload, "%s:%s:%s" % (kind, t, head[:8]), now)
    return write


def closed_at(now):
    return datetime.fromtimestamp(now, timezone.utc).isoformat()


def close_jobs(con, ticket, now):
    """Row 2192 AP2: set closed_at on every OPEN REWORK_JOB outbox row of the ticket (a pass closes the job; nothing else set closed_at). A row that cannot be read is left as it is."""
    for rid, payload in con.execute("SELECT id, payload FROM outbox WHERE kind = ? AND ticket = ?", (JOB_KIND, ticket)).fetchall():
        try:
            p = json.loads(payload)
        except (ValueError, RecursionError):
            continue
        if isinstance(p, dict) and job_state(p, ticket)[0] == "open":
            con.execute("UPDATE outbox SET payload = ?, updated_ts = ? WHERE id = ?", (db.canon(dict(p, closed_at=closed_at(now))), now, rid))


def run(path, prs, apply=False, now=None, submit=None):
    now = int(time.time()) if now is None else now
    submit = ledger.submit if submit is None else submit
    apply = apply is True                                         # live only when exactly True
    refuse_flag(prs)
    tickets, unread = _tickets_checked(path)
    for t in tickets:
        tickets[t]["lead"] = prs.get(t, {}).get("lead")
    events = {}

    def rework_of(t):
        f = prs.get(t)
        if not isinstance(f, dict) or any(k not in f for k in KEYS):
            return None                                         # not gathered: the driver lists it NOT CHECKED
        events[t] = rework.submit(t, f["failed_head"], f["fixed_head"], f["pr_files"], f["fix_files"], f["proofs"], f["read_head"])
        return events[t]

    refused, con = [], None

    def write(item):
        ev = events[item["ticket"]]
        put = outbox_writer(con, now)
        if not item["queue"]:
            put(dict(item, head=ev["head_sha"]))                # a fail: the job row only, the ticket stays in 4R (T21); a rerun adds nothing (idem key)
            return
        got = submit(con, _event(ev, now), now=now)             # a pass: the submit only; no outbox row (queue_tick labels from the stage-4 row)
        if got["status"] == "rejected":
            refused.append({"ticket": item["ticket"], "reason": got.get("reason")})
        else:
            close_jobs(con, item["ticket"], now)                # row 2192: a pass closes the open job rows of the ticket

    if apply:
        con = db.migrate(db.connect(path))
    try:
        try:
            ro = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve(), uri=True)
            try:
                opened, bad = open_jobs_db(ro)
                heads = job_heads_db(ro)
            finally:
                ro.close()
        except sqlite3.Error as e:                              # the job record cannot be read: nothing is decided, every ticket is NOT CHECKED
            opened, bad, heads = set(), {t: "the outbox cannot be read (%s)" % type(e).__name__ for t in tickets}, {}
        rep = _drive(tickets, rework_of, opened, bad, heads=heads, events=events, live=apply, write=write if apply else None)
    finally:
        if con is not None:
            con.close()
    rep["not_checked"] = unread + rep["not_checked"]
    rep["refused"] = refused
    rep["applied"] = bool(apply)
    rep["open_jobs_source"] = OPEN_JOBS_SOURCE
    return rep


NO_OUTBOX_KV = "NOT CHECKED: --apply with --kv needs --outbox (the file for the job and queue rows), nothing written"
MOVE_CMD = "rework_tick --kv --apply"


def kv_tickets(rows, prs, hold=()):
    """PURE. ({ticket: {stage, work, lead}} of the rows at 4R, [NOT CHECKED lines]) over rows = {ticket: KV row dict}. 4R = a row whose sub_state is 'rework' (engine_view gives 4);
    a row outside the stage rules is NOT CHECKED. work is 'hold' for a row with `stopped` or work == 'hold', else 'active'; lead comes from prs."""
    out, nc = {}, []
    stages, outside = kv_ledger.engine_stages_split(rows)
    nc.extend(kv_ledger.outside_lines(outside))
    for t in sorted(stages, key=lambda x: (len(str(x)), str(x))):
        r = rows[t]
        if stages[t] != 4 or r.get("sub_state") != "rework":
            continue
        held = held_row.stopped_or_work_hold(r) or str(t) in hold
        f = prs.get(str(t)) if isinstance(prs.get(str(t)), dict) else {}
        out[str(t)] = {"stage": rework_driver.STAGE, "work": "hold" if held else "active", "lead": f.get("lead")}
    return out, nc


def outbox_refusal(path):
    """None when `path` is missing (apply makes it) or a regular file; else the reason (a FIFO, device, folder or LINK is never opened: sqlite3.connect on a FIFO blocks forever). lstat, so a symlink is refused too."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as e:
        return type(e).__name__
    return None if stat.S_ISREG(st.st_mode) else "not a regular file"


def outbox_jobs(path, apply, tickets):
    """(open tickets, {ticket: why unreadable}, connection or None) from the REWORK_JOB rows of the outbox-only file. Dry reads an existing file read-only and never makes one; apply opens (makes) it. A file that cannot be read makes every ticket NOT CHECKED."""
    why = outbox_refusal(path)
    if why:
        return set(), {t: "the outbox cannot be read (%s)" % why for t in tickets}, None
    try:
        if apply:
            con = notifier.open_outbox(path)
            return open_jobs_db(con) + (con,)
        if not Path(path).exists():
            return set(), {}, None
        ro = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve(), uri=True)
        try:
            return open_jobs_db(ro) + (None,)
        finally:
            ro.close()
    except (sqlite3.Error, OSError) as e:
        return set(), {t: "the outbox cannot be read (%s)" % type(e).__name__ for t in tickets}, None


def run_kv(kvl, prs, now=None, apply=False, outbox=None, controls=None):
    """I/O wrapper: the one read is kvl.rows(). Dry (the default) writes nothing anywhere. apply (exactly True, with outbox): a PASS is one kvl.move 4R -> 4 and nothing else; a fail is its job row only."""
    now = int(time.time()) if now is None else now
    apply = apply is True and bool(outbox)
    refuse_flag(prs)
    rows = kvl.rows()
    hold, clines = ctl_mod.hold_view(controls, rows, sorted(rows))      # live: the hold field keeps a row from being chased; shadow: only the WOULD HOLD lines
    tickets, nc = kv_tickets(rows, prs, hold)
    events = {}

    def rework_of(t):
        f = prs.get(t)
        if not isinstance(f, dict) or any(k not in f for k in KEYS):
            return None
        events[t] = rework.submit(t, f["failed_head"], f["fixed_head"], f["pr_files"], f["fix_files"], f["proofs"], f["read_head"])
        return events[t]

    opened, bad = open_jobs_kv(rows)
    con = None
    if outbox:
        o2, b2, con = outbox_jobs(outbox, apply, list(tickets))
        opened, bad = opened | o2, dict(bad, **b2)

    def write(item):
        t, head = item["ticket"], events[item["ticket"]]["head_sha"]
        put = outbox_writer(con, now)
        if not item["queue"]:
            put(dict(item, head=head))                                  # a fail: the job row only, the ticket stays in 4R
            return
        fresh = kvl.get(t)                                              # row 2192 AP1: the row as it is NOW, with its revision; the snapshot is not trusted
        if fresh is None:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s has no row any more, nothing written" % t)
        row, rev = fresh
        if rev is None:
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s has no revision to compare, nothing written" % t)      # a move without if_rev would overwrite whatever another writer wrote
        now_t, _ = kv_tickets({t: row}, prs, hold)
        if t not in now_t or now_t[t]["work"] != "active":
            raise kv_ledger.NotChecked("NOT CHECKED: ticket %s is no longer at 4R and active (changed, merged, stopped or held since the read), nothing moved" % t)
        fields = None
        j = row.get("rework_job") if isinstance(row, dict) else None
        if isinstance(j, dict) and job_state(j, t)[0] == "open":
            fields = {"rework_job": dict(j, closed_at=closed_at(now))}  # AP2: a pass closes the job in the same write as the move
        got = kvl.move(t, "4", cmd=MOVE_CMD, reason="rework facts pass, head %s" % head[:8], apply=True, sub_state="ready_to_merge", fields=fields, if_rev=rev)
        if not got["applied"]:
            raise kv_ledger.NotChecked("the move 4R -> 4 wrote nothing")   # the ticket is still 4R; a pass writes no outbox row (queue_tick labels from the stage-4 row)
        if con is not None:
            close_jobs(con, t, now)                                     # the open REWORK_JOB outbox row of the ticket too

    heads = job_heads_kv(rows)
    if outbox and os.path.lexists(outbox) and outbox_refusal(outbox) is None:      # a regular file only (lstat): a FIFO, a device or a link is never opened
        try:
            ro = sqlite3.connect("file:%s?mode=ro" % Path(outbox).resolve(), uri=True)
            try:
                for t2, hs in job_heads_db(ro).items():
                    heads.setdefault(t2, set()).update(hs)
            finally:
                ro.close()
        except (sqlite3.Error, OSError):
            pass                                                        # unreadable: the same ticket is already NOT CHECKED through outbox_jobs
    try:
        rep = _drive(tickets, rework_of, opened, bad, heads=heads, events=events, live=apply, write=write if apply else None)
    finally:
        if con is not None:
            con.close()
    for x in rep["not_checked"]:
        if x["why"].startswith("the write failed"):
            x["why"] = "NOT CHECKED: ticket %s: %s" % (x["ticket"], x["why"])
    rep["not_checked"] = [{"ticket": None, "why": x} for x in kvl.failed_lines() + nc] + rep["not_checked"]
    rep["refused"] = []
    rep["applied"] = apply
    rep["open_jobs_source"] = OPEN_JOBS_SOURCE_KV
    if clines:
        rep["control_lines"] = clines
    return rep


def _open_regular(path):
    """open a text file only if it is a regular file (a FIFO would block the open forever; a symlink is refused): the repo helper exit_tick.open_regular. Raises OSError."""
    import exit_tick
    return open(exit_tick.open_regular(path, os.O_RDONLY))


def main_kv(a):
    if a.apply and not a.outbox:
        print(NO_OUTBOX_KV, file=sys.stderr)
        return 2
    try:
        with _open_regular(a.prs) as f:
            prs = json.load(f)
    except (OSError, ValueError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    kvl = kv_ledger.cli_open("rework_tick")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl, prs, apply=a.apply, outbox=a.outbox, controls=ctl_mod.controls_dir(a.controls, os.environ, os.path.expanduser("~")))
    except (ValueError, EngineError, rework_driver.DriverError, kv_ledger.NotChecked, sqlite3.Error, OSError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    finally:
        kvl.close()
    print(json.dumps(out, indent=1, sort_keys=True))
    return 2 if out["not_checked"] else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; --apply needs --outbox; tower python only")
    ap.add_argument("--outbox", help="--kv --apply: the outbox-only file for the job and queue rows")
    ap.add_argument("--controls", help="the controls folder (default env BIFROST_CONTROLS_DIR, else ~/wo/state/bifrost-controls); with controls.live a held row is not chased")
    ap.add_argument("--prs", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        return main_kv(a)
    if not a.db:
        ap.error("--db is required (or --kv)")
    try:
        with _open_regular(a.prs) as f:
            prs = json.load(f)
        out = run(a.db, prs, apply=a.apply)
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict, rework_driver.DriverError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, sort_keys=True))
    if out["refused"]:
        return 1
    return 2 if out["not_checked"] else 0


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("rework_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
