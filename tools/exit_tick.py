#!/usr/bin/env python3
"""exit_tick: the caller of engine/bifrost/exit_driver.drive_exit (G11, plan row 1926). It reads the tickets at stage 2 that carry a Ready for QA signal from a file, the exit_check facts of each from a file, and the heads already checked from a done file,
and hands them to the driver. It decides nothing itself: the checks are exit_check's, the event and the job are the driver's.

    python3 tools/exit_tick.py --tickets FILE [--facts FILE] [--done FILE] [--apply]

--tickets: {"<ticket>": {"stage": int, "ready_for_qa": {head, pr, ticket, actor, time}|null, "builder": str|null}}. Only a ticket at stage 2 with a Ready for QA signal is driven (the driver's own filter); the number of such tickets is the `tickets` count.
--facts: {"<ticket>": exit_check facts}. A ticket with no facts, or facts with no 40-hex sha head, is NOT CHECKED, never a pass. A facts file that cannot be read is NOT CHECKED (exit 2).
--done: a json list of [ticket, head] pairs already checked (default: none). A pair in it is not checked again; --apply needs it (REFUSED without). Only a successful LIVE write adds a pair; a dry run never writes the file; a done file that cannot be read is NOT CHECKED (nothing is driven).
Dry is the default: nothing is written. FIRST PR (ticket Q1): no BUILD_EXIT_CHECKED writer is named, so `--apply` writes nothing and exits 2 with "REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named"; the write path (main(..., writer=)) is
proved in tests with an injected writer. outbox_job_writer is the writer of the builder job (Q2: the ledger outbox, one row per ticket and head, nothing sent); it is not wired here.
The KV field that holds the Ready for QA signal is NOT CHECKED (no row field of that name is read or written anywhere in engine/ or tools/; the feed counts READY_FOR_QA as a trigger with no row): the ticket list comes from a file.
Output: a NOT CHECKED line per ticket not checked, one line per event and job, then ONE summary line (the wrapper reads only stdout):
    exit_tick tickets=<n> checked=<n> jobs=<n> written=<n> not_checked=<n>        ('-' for a count that cannot be read)
Exit 0 = ok (or nothing to do), 2 = anything NOT CHECKED, a bad argument or REFUSED.
LIMIT: not run against the live KV, GitHub, Dum-E, wo.py or the tower crontab (NOT CHECKED)."""
import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import exit_driver, ledger  # noqa: E402

WRITER = None          # first PR: no BUILD_EXIT_CHECKED writer is named (Q1)
JOB_KIND = "EXIT_CHECK_JOB"
REFUSED_APPLY = "REFUSED: --apply writes nothing yet: no BUILD_EXIT_CHECKED writer is named"
NO_COUNTS = "exit_tick tickets=- checked=- jobs=- written=- not_checked=-"


def driven(tickets):
    """the tickets the driver will look at: stage 2 with a Ready for QA signal (the driver's own filter)"""
    return [t for t, v in tickets.items() if isinstance(v, dict) and v.get("stage") == exit_driver.STAGE and v.get("ready_for_qa")]


def drive(tickets, facts_of, apply=False, writer=None, done=()):
    """drive_exit, dry unless apply is exactly True; the report also holds `tickets`, the count handed to the driver."""
    rep = exit_driver.drive_exit(tickets, facts_of, live=apply is True, write=writer, done=done)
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


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _pairs(v):
    if not isinstance(v, list) or not all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x) for x in v):
        raise ValueError("the done file must be a list of [ticket, head] pairs")
    return {(a, b) for a, b in v}


def _save(path, pairs):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted([a, b] for a, b in pairs), f)
    os.replace(tmp, path)


def main(argv=None, out=print, writer=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tickets", required=True)
    ap.add_argument("--facts")
    ap.add_argument("--done")
    ap.add_argument("--apply", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    writer = writer or WRITER
    if a.apply and not callable(writer):
        out(REFUSED_APPLY)
        out(NO_COUNTS)
        return 2
    if a.apply and not a.done:
        out("REFUSED: --apply needs --done (the checked heads must be kept)")
        out(NO_COUNTS)
        return 2
    try:
        tickets = _load(a.tickets)
        if not isinstance(tickets, dict):
            raise ValueError("the tickets file must hold a json object")
        done = _pairs(_load(a.done)) if a.done and os.path.isfile(a.done) else set()
    except (OSError, ValueError) as e:
        out("NOT CHECKED: tickets or done file not read (%s: %s), nothing driven" % (type(e).__name__, e))
        out(NO_COUNTS)
        return 2
    facts, rc = {}, 0
    try:
        facts = _load(a.facts) if a.facts else {}
        if not isinstance(facts, dict):
            raise ValueError("the facts file must hold a json object")
    except (OSError, ValueError) as e:
        out("NOT CHECKED: facts file not read (%s: %s), no ticket can be checked" % (type(e).__name__, e))
        facts, rc = {}, 2
    rep = drive(tickets, lambda t: facts.get(t), apply=a.apply, writer=writer, done=done)
    for n in rep["not_checked"]:
        out("NOT CHECKED: ticket %s: %s" % (n["ticket"], n["why"]))
    for e in rep["events"]:
        out("%s: ticket %s BUILD_EXIT_CHECKED %s head %s" % ("written" if a.apply else "would write", e["ticket"], e["event"]["result"], str(e["event"]["head"])[:8]))
    for j in rep["jobs"]:
        out("%s: ticket %s job %s to %s, failing %s" % ("written" if a.apply else "would write", j["ticket"], j["kind"], j["lead"], ",".join(x["check"] for x in j["failing"])))
    if a.apply and rep["checked"]:
        try:
            _save(a.done, done | set(rep["checked"]))
        except OSError as e:
            out("NOT CHECKED: done file not written (%s: %s), these heads are taken again next run" % (type(e).__name__, e))
            rc = 2
    if rep["not_checked"]:
        rc = 2
    out("exit_tick tickets=%d checked=%d jobs=%d written=%d not_checked=%d" % (rep["tickets"], len(rep["checked"]), len(rep["jobs"]), rep["writes"], len(rep["not_checked"])))
    return rc


if __name__ == "__main__":
    sys.exit(main())
