#!/usr/bin/env python3
"""G13 (forward row T22): the caller of rework_driver.drive_rework. It reads the tickets at 4R from the ledger and the rework facts of each from a json file (nothing is read from GitHub),
builds each REWORK_SUBMITTED with rework.submit, and hands them to the driver. Only with --apply (live) is a PASS written to the ledger (feed.envelope -> ledger.submit, role Dum-E, source_id
REWORK_SUBMITTED:<fixed head 8>), which moves the ticket 4R -> 4 (T22). A fail writes nothing to the ledger (T21 keeps the ticket in 4R): the job for the lead is only listed in the output.
A write that fails is NOT CHECKED and listed; the ticket is still 4R, so the next run takes it again. A ticket with no facts in the file is NOT CHECKED, never a pass.

  python3 tools/rework_tick.py --db ledger.sqlite --prs prs.json [--apply]     (no --apply: dry, nothing is written)
--prs: {"<ticket>": {"lead": str|null, "failed_head", "fixed_head", "pr_files": [..], "fix_files": [..], "proofs": {"honesty","named_tests","affected_tests": sha}, "read_head", "open_job": bool}}
Exit: 0 done (or nothing to do), 1 the ledger refused a write, 2 not checked: the input or ledger could not be read, a ticket had no facts, or a write failed (taken again next run).
Cron (every 10 minutes, dry until the shadow check is read): */10 * * * * cd <repo> && python3 tools/rework_tick.py --db <ledger.sqlite> --prs <prs.json> >> <rework_tick.log> 2>&1"""
import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import db, feed, ledger, rework, rework_driver  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402

ACTOR, ROLE, SOURCE = "dume", "Dum-E", "rework_tick"
KEYS = ("failed_head", "fixed_head", "pr_files", "fix_files", "proofs", "read_head")


def _tickets(path):
    """{ticket: {stage, work, lead}} of every ticket at 4R, read from the ledger file read-only."""
    con = sqlite3.connect("file:%s?mode=ro" % Path(path).resolve(), uri=True)
    try:
        rows = con.execute("SELECT ticket, state FROM ticket_state").fetchall()
    finally:
        con.close()
    out = {}
    for t, s in rows:
        st = json.loads(s)
        if st.get("state") == rework_driver.STAGE:
            out[t] = {"stage": rework_driver.STAGE, "work": st.get("work")}
    return out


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


def run(path, prs, apply=False, now=None, submit=None):
    now = int(time.time()) if now is None else now
    submit = ledger.submit if submit is None else submit
    if not isinstance(prs, dict) or not all(isinstance(v, dict) for v in prs.values()):
        raise ValueError("not checked: the rework file must be an object of ticket -> facts (an object)")
    tickets = _tickets(path)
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
        if not item["queue"]:
            return                                              # a fail: the job is only reported, the ticket stays in 4R (T21)
        got = submit(con, _event(events[item["ticket"]], now), now=now)
        if got["status"] == "rejected":
            refused.append({"ticket": item["ticket"], "reason": got.get("reason")})

    open_jobs = {t for t, v in prs.items() if v.get("open_job") is True}
    if apply:
        con = db.migrate(db.connect(path))
    try:
        rep = rework_driver.drive_rework(tickets, rework_of, live=apply, write=write if apply else None, open_jobs=open_jobs)
    finally:
        if con is not None:
            con.close()
    rep["refused"] = refused
    rep["applied"] = bool(apply)
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", required=True)
    ap.add_argument("--prs", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    try:
        prs = json.loads(Path(a.prs).read_text())
        out = run(a.db, prs, apply=a.apply)
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict, rework_driver.DriverError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, sort_keys=True))
    if out["refused"]:
        return 1
    return 2 if out["not_checked"] else 0


if __name__ == "__main__":
    sys.exit(main())
