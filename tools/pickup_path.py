#!/usr/bin/env python3
"""W5-1c: the pick-up path (design v2.0, "Stage 1 Ready for Build -> 2 Build"), one command.
For each ticket, in the order given: (1) gather the facts of the row (queue, claims, dependencies, files, bodies, ready-check hashes come ONLY from input files; the ticket's stage and the
tickets in stages 2-4 come from the ledger; the head is the main sha, `git rev-parse origin/main` unless --head is given); (2) record PICKUP_REQUESTED (by the relay role, quoting the pickup words; --quote is required);
(3) run the entry check (bifrost.entry_check) and record BUILD_ENTRY_CHECKED; (4) on a pass, order the branch `row-<ticket>` from the head through Dum-E (git.ref.create) and, only when Dum-E answers
done/noop, record BRANCH_CREATED. A failing check keeps the ticket in Ready for Build with the reason logged; no branch is ordered.

Input files (JSON; a file that is not given leaves its facts "not checked", which fails the check): --queue ["1388", ...] ranked list, top first (a ticket that the ledger shows past stage 1 is skipped);
--claims {ticket: [owners]}; --deps {ticket: [{ticket, merged}]}; --files {ticket: [paths]} (the files each ticket names plus the real diff files of its open PRs; used for the ticket and for the tickets in
stages 2-4); --bodies {ticket: body text}; --stamps {ticket: current|stale|none} (the REVIEW stamp, read on the tower), --adds {ticket: [files the ticket adds]} with --on-main [paths on origin/main] (a file in both is refused); the ready lint and the named tests come from the body; --ready-hash {ticket: hash} is an explicit OVERRIDE of five_hash.ready. Without it, five_hash.ready = the body_hash the Ready check records on the ticket's last READY_CHECK_PASSED event; only when that event has none, the ledger's last body_hash (TICKET_CREATED / BODY_CHANGED / BODY_CHANGED_IN_FLIGHT) before it (body_hash events after it are ignored). No READY_CHECK_PASSED and no override: not checked (None). five_hash.now = bifrost.ready.five_items_hash(body), the one function for the now side.

  python3 tools/pickup_path.py 1388 1389 --db ledger.sqlite --quote "<the pickup words and time>" --queue q.json ... [--submit]
Dry run is the DEFAULT: the same steps run on a temporary copy of the ledger, nothing is written, no Dum-E call is made; the facts and the entry-check result are printed. --submit writes.
--kv: the stage reads (the ticket's stage, the tickets in stages 2-4, the queue skip) come from a KVLedger (kv_ledger; run_kv(kvl, ...) is what the tests call), engine stage by name (KV 7 = 5, KV 8 = 6; KV 3..6 are read as 3/4 and named provisional). It only reads and writes nothing. The ledger events (the Ready check hash, the entry-check head of a stage 2 ticket) are not in the KV: they are
'NOT CHECKED: the KV holds no event bodies' (a --ready-hash file still counts as the explicit override). From the CLI --kv says 'NOT CHECKED: live KV not wired in this tool, run by the owner' and exits 2.
Exit: 0 every ticket passed, 1 a ticket failed or was skipped, 2 not checked: an input or the ledger could not be read, or the engine failed."""
import argparse
import datetime
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import db, entry_check, ledger  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402
from bifrost.ready import five_items_hash, ready_lint, section_lines  # noqa: E402

ACTOR, DUME_ACTOR, SOURCE = "relay", "dume", "pickup_path"
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
INPUTS = ("queue", "claims", "deps", "files", "bodies", "ready_hash", "stamps", "adds", "on_main")
TESTNAME = re.compile(r"\|\s*test\s*:\s*([\w./:#\[\]-]+)\s*$", re.I)


def _load(inputs, key):
    p = (inputs or {}).get(key)
    if not p:
        return None
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def _get(m, t):
    return m.get(str(t)) if isinstance(m, dict) else None


def stage_of(con, t):
    r = con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
    return r[0] if r else None


def ledger_ready_hash(con, ticket):
    """The Five items hash the ticket was Ready with, or None (not checked): the body_hash the Ready check records on the ticket's LAST READY_CHECK_PASSED event; only when that event has none,
    the last body_hash (TICKET_CREATED / BODY_CHANGED / BODY_CHANGED_IN_FLIGHT) before it. Events after it are ignored. No READY_CHECK_PASSED: None."""
    r = con.execute("SELECT seq, body FROM event_log WHERE ticket = ? AND kind = 'READY_CHECK_PASSED' ORDER BY seq DESC LIMIT 1", (str(ticket),)).fetchone()
    if not r:
        return None
    h = json.loads(r[1]).get("body_hash")
    if h:
        return h
    for (b,) in con.execute("SELECT body FROM event_log WHERE ticket = ? AND seq < ? AND kind IN ('TICKET_CREATED', 'BODY_CHANGED', 'BODY_CHANGED_IN_FLIGHT') ORDER BY seq DESC", (str(ticket), r[0])):
        h = json.loads(b).get("body_hash")
        if h:
            return h
    return None


KV_NC = "NOT CHECKED: the KV holds no event bodies"
KV_NOT_WIRED = "NOT CHECKED: live KV not wired in this tool, run by the owner"


def gather(con, ticket, head, pickup, data, kvl=None):
    """The facts.json of one row. A fact whose input was not given is None: the entry check then fails it as 'not checked'."""
    q, files = data.get("queue"), data.get("files")
    top = None
    if isinstance(q, list):
        top = next((str(x) for x in q if (kvl.engine_stage(str(x))[0] if kvl else stage_of(con, str(x))) in (None, 1)), None)
    claims, deps, bodies, ready = data.get("claims"), data.get("deps"), data.get("bodies"), data.get("ready_hash")
    own = _get(claims, ticket)
    body = _get(bodies, ticket)
    busy = None
    if isinstance(files, dict):
        busy = []
        rows = ([(t, s) for t, s in sorted(kvl.engine_stages().items(), key=lambda x: int(x[0])) if s in (2, 3, 4) and t != ticket] if kvl
                else con.execute("SELECT ticket, stage FROM ticket_state WHERE stage IN (2,3,4) AND ticket != ? ORDER BY ticket", (ticket,)))
        for r in rows:
            f = _get(files, r[0])
            if f is None:
                busy = None      # a ticket in stages 2-4 whose files are unknown: the clash check cannot be done
                break
            busy.append({"ticket": r[0], "stage": r[1], "files": f})
    stamp, adds, on_main = _get(data.get("stamps"), ticket), _get(data.get("adds"), ticket), data.get("on_main")
    lint = tests = None
    if isinstance(body, str):
        ok, _n, codes = ready_lint(body)
        lint = {"pass": ok, "codes": codes}
        tests = [m.group(1) for m in (TESTNAME.search(ln) for ln in (section_lines(body) or [])) if m]
    already = sorted(set(adds) & set(on_main)) if isinstance(adds, list) and isinstance(on_main, list) else None
    return {"lint": lint, "stamp": stamp, "tests": tests, "already_on_main": already,
            "ticket": ticket, "head": head, "pickup": pickup, "queue_top": top, "depends_on": _get(deps, ticket), "files": _get(files, ticket), "busy": busy,
            "claim": {"owners": own} if own is not None else None,
            "five_hash": {"now": five_items_hash(body) if isinstance(body, str) else None, "ready": _get(ready, ticket) or (None if kvl else ledger_ready_hash(con, ticket))}}


def one_kv(kvl, ticket, head, pickup, data):
    """One row on the KV: read only. -> the row with the stage, the facts and the entry check; nothing is recorded, no branch is ordered."""
    row = {"ticket": ticket}
    s, prov = kvl.engine_stage(ticket)
    pv = " (provisional)" if prov else ""
    if s is None:
        row.update(skipped="not checked: %s has no row in the KV" % ticket, stage=None)
        return row
    row.update(stage=s, provisional=prov)
    if s == 2:
        row["skipped"] = "stage 2, the entry check head: %s" % KV_NC
        return row
    if s != 1:
        row["skipped"] = "stage %s%s, not 1" % (s, pv)
        return row
    facts = gather(None, ticket, head, pickup, data, kvl=kvl)
    row["facts"] = facts
    row["check"] = entry_check.entry_check(facts)
    if facts["five_hash"]["ready"] is None:
        row["not_checked"] = ["the Ready check hash: " + KV_NC]
    return row


def run_kv(kvl, tickets, head, quote, inputs, actor="relay", when=None, pr=None, now=None):
    """Dry, read only: the same steps as run() with the stage reads from kvl. Nothing is written (not the KV, not a ledger)."""
    now = int(time.time()) if now is None else now
    if not (isinstance(quote, str) and quote.strip()):
        raise ValueError("not checked: --quote is required (the pickup words and time, as relayed)")
    pickup = {"by": "Jarvis", "quote": quote, "actor": actor, "time": when or datetime.datetime.fromtimestamp(now, DUBAI).strftime("%d-%m-%Y %H:%M"), "pr": pr}
    data = {k: _load(inputs, k) for k in INPUTS}
    return {"head": head, "submitted": False, "rows": [one_kv(kvl, str(t), head, pickup, data) for t in tickets]}


def kv_exit(out):
    """2 when any row has something not checked (a missing row, no event bodies), else 1 when a row failed or was skipped, else 0."""
    rows = out["rows"]
    if any(r.get("not_checked") or "not checked" in r.get("skipped", "") or "NOT CHECKED" in r.get("skipped", "") for r in rows):
        return 2
    return 0 if all(r.get("check", {}).get("result") == "pass" for r in rows) else 1


def _env(ticket, sid, ev, actor, role, ts):
    return {"ticket": ticket, "source": SOURCE, "source_id": "%s:%s" % (ev["type"], sid), "event": ev, "actor": actor, "role": role, "ts": ts}


def _sub(con, env, now):
    got = ledger.submit(con, env, now=now)
    if got["status"] == "rejected":
        raise ValueError("the ledger rejected %s: %s" % (env["event"]["type"], got["reason"]))
    return got


def one(con, ticket, head, pickup, data, ts, apply, client):
    """One row through the path on `con`. apply False: no Dum-E call (the branch event is recorded on the copy only)."""
    row = {"ticket": ticket}
    s = stage_of(con, ticket)
    if s == 2:
        kinds = _kinds(con, ticket)
        if "BRANCH_CREATED" in kinds:
            row.update(skipped="done", stage=2)
            return row
        r = con.execute("SELECT head FROM event_log WHERE ticket = ? AND kind = 'BUILD_ENTRY_CHECKED' ORDER BY seq DESC LIMIT 1", (ticket,)).fetchone()
        if not r or not r[0]:
            row.update(skipped="stage 2, no passed entry check with a head: not checked", stage=2)
            return row
        row["resumed"] = "branch order only: the pickup and the entry check are already recorded"
        return order_branch(con, ticket, r[0], apply, client, ts, "%s:%s:%s" % (ticket, r[0][:8], ts), row)
    if s != 1:
        row.update(skipped="stage %s, not 1" % (s,), stage=s)
        return row
    facts = gather(con, ticket, head, pickup, data)
    row["facts"] = facts
    sid = "%s:%s:%s" % (ticket, head[:8], ts)
    pk_ev = {"type": "PICKUP_REQUESTED", "by": pickup["by"], "quote": pickup["quote"], "actor": pickup["actor"], "time": pickup["time"], "pr": pickup["pr"],
             "evidence": {"by": pickup["by"], "quote": pickup["quote"], "actor": pickup["actor"], "time": pickup["time"]}}
    _sub(con, _env(ticket, sid, pk_ev, ACTOR, "Jarvis", ts), ts)
    got = entry_check.entry_check(facts)
    row["check"] = got
    _sub(con, _env(ticket, sid, entry_check.build_event(got), DUME_ACTOR, "Dum-E", ts + 1), ts + 1)
    row["stage"] = stage_of(con, ticket)
    if got["result"] != "pass":
        return row
    return order_branch(con, ticket, head, apply, client, ts + 2, sid, row)


def order_branch(con, ticket, head, apply, client, ts, sid, row):
    """Order the branch row-<ticket> from `head` through Dum-E and record BRANCH_CREATED only when Dum-E answers done or noop. The key is fixed by branch and head, so a repeat is one request."""
    branch = "row-%s" % ticket
    row["branch"] = branch
    if not apply:
        row["note"] = "dry run: would order git.ref.create refs/heads/%s on %s" % (branch, head[:8])
    else:
        res = None
        if client is not None:
            res = client("git.ref.create", {"ref": "refs/heads/" + branch, "sha": head}, "pickup:%s:%s" % (branch, head[:12]))
        if (res or {}).get("status") not in ("done", "noop"):
            row["note"] = "NOT DONE: Dum-E %s for %s; BRANCH_CREATED not recorded, the ticket stays at stage 2; a re-run orders the branch only (same key)" % (
                "is not wired" if client is None else "answered %r" % (res or {}).get("status"), branch)
            return row
    _sub(con, _env(ticket, sid, {"type": "BRANCH_CREATED", "branch": branch, "head": head, "evidence": {"branch": branch, "head": head}}, DUME_ACTOR, "Dum-E", ts), ts)
    row["stage"] = stage_of(con, ticket)
    return row


def _kinds(con, ticket):
    return [r[0] for r in con.execute("SELECT kind FROM event_log WHERE ticket = ? ORDER BY seq", (ticket,))]


def _dume_client():
    """The Dum-E write side (engine/tower/dume_client.py). No switch gate: the branch order runs on a pass under --submit. None only when the client cannot be imported (NOT DONE, no direct gh)."""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tower"))
        import dume_client
        return lambda op, payload, key: dume_client.send(op, "code", "", payload, "pickup_path", key, reason="pickup", wait=60)
    except Exception:
        return None


def run(path, tickets, head, quote, inputs, submit=False, now=None, client=None, actor="relay", when=None, pr=None):
    now = int(time.time()) if now is None else now
    if not (isinstance(quote, str) and quote.strip()):
        raise ValueError("not checked: --quote is required (the pickup words and time, as relayed)")
    pickup = {"by": "Jarvis", "quote": quote, "actor": actor, "time": when or datetime.datetime.fromtimestamp(now, DUBAI).strftime("%d-%m-%Y %H:%M"), "pr": pr}
    data = {k: _load(inputs, k) for k in INPUTS}

    def go(p, apply):
        con = db.migrate(db.connect(p))
        try:
            return [one(con, t, head, pickup, data, now + 10 * i, apply, client) for i, t in enumerate(tickets)]
        finally:
            con.close()
    if submit:
        rows = go(path, True)
    else:
        with tempfile.TemporaryDirectory() as d:
            copy = os.path.join(d, "copy.db")
            shutil.copyfile(path, copy)
            rows = go(copy, False)
    return {"head": head, "submitted": bool(submit), "rows": rows}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tickets", nargs="+")
    ap.add_argument("--db")
    ap.add_argument("--kv", action="store_true", help="stage reads from the KV ledger (not wired here)")
    ap.add_argument("--repo", default=".", help="the checkout whose origin/main is the head")
    ap.add_argument("--head", help="full main sha; default git rev-parse origin/main in --repo")
    ap.add_argument("--quote", help="the pickup words and time as relayed (required)")
    ap.add_argument("--actor", default="relay")
    ap.add_argument("--time", dest="when")
    ap.add_argument("--submit", action="store_true", help="write to the ledger and order the branch (default: dry run)")
    for k in INPUTS:
        ap.add_argument("--" + k.replace("_", "-"), dest=k)
    a = ap.parse_args(argv)
    if a.kv:
        print(KV_NOT_WIRED)
        return 2
    if not a.db:
        print("not checked: --db is required", file=sys.stderr)
        return 2
    try:
        head = a.head or subprocess.run(["git", "-C", a.repo, "rev-parse", "origin/main"], capture_output=True, text=True, check=True).stdout.strip()
        out = run(a.db, a.tickets, head, a.quote, {k: getattr(a, k) for k in INPUTS}, submit=a.submit, client=_dume_client() if a.submit else None, actor=a.actor, when=a.when)
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict, subprocess.CalledProcessError) as e:
        print("not checked: %s" % e, file=sys.stderr)
        return 2
    print(json.dumps(out, indent=1, sort_keys=True))
    return 0 if all((r.get("check", {}).get("result") == "pass" or "resumed" in r or r.get("skipped") == "done") and "NOT DONE" not in r.get("note", "") for r in out["rows"]) else 1


if __name__ == "__main__":
    sys.exit(main())
