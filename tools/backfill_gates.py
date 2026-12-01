#!/usr/bin/env python3
"""Backfill WP (C14/C15): the stage-5 tickets were put there by seed_stage.py with only seed events, so every gate reads "not checked" and no PR or head is on the Pipeline ticket view.
This tool writes the missing gate events from GitHub facts, one ledger.submit each (the one door), source "backfill", source_id from the fact, so a second run adds nothing (same id and same content = duplicate;
a fact that changed under the same id is refused and listed, never overwritten). For each ticket at stage 5 it takes EVERY merged PR whose ticket field names the row (one event set per PR, by merged_at then number; a row with several PRs lists "pr": null and "prs": [...]) (else the row in its branch, title or body, as the collector reads it):
  MERGED           pr, head (the PR head at merge), evidence = merge commit sha, result pass; actor = the merger; time = merged_at.
  QA_CHECK_RESULT  check read, from a PR comment line `READ <pr> <sha8> APPROVE|CHANGES` on that head (qa_reads.read_line: the owner's own APPROVE is never a pass).
  The reader is the NAME IN THE READ LINE (all READs post under one login): `READ n sha8 APPROVE (Hawkeye, ...)` or a `Signed X` line in the same comment; owner = the PR's `owner` field, else the lead before the first hyphen of the branch (not `row-`), else the PR login. No name = not checked; name equal to the owner (case-insensitive, whole word) = not a non-author read, not a pass; run_id = comment id, time = comment time.
  CI_RESULT        the latest completed run named Tests on that head (success pass, failure/timed_out/action_required/startup_failure fail, any other conclusion "not checked"); run_id = run id, time = completed_at.
A fact GitHub does not give writes no event and is listed as "not checked": no merged PR ("PR none found"), no READ line on the head (per PR, listed as "PR <n>: ..." on a multi-PR row), only the author's APPROVE, no completed Tests run on the head. Nothing passes by default.
The engine has no row for these events at stage 5, so each carries github_fact: true (transitions.mjs: recorded, flagged outside_pipeline, the stage stays 5). The ticket's stage never changes here.
Input (--github-json, no network): {"prs": [{number, ticket?, title, body?, head: {sha, ref}, user: {login}, merged, merged_by: {login}, merge_commit_sha, merged_at, comments: [{id, user: {login}, body, created_at}],
check_runs: [{id, name, head_sha, status, conclusion, completed_at, html_url}]}]}. Getting those facts from GitHub is the caller's (gh api); this tool does not call the network.
Dry run is the default (the ledger is opened read-only and planned as the --kv path plans, no copy). NO PARTIAL APPLY: before the first write both modes pre-check every envelope read-only (ledger._problem; an event id already in the ledger with other content = refused; same content = duplicate, fine). The refusals known are listed (dry: would_refused, exit 1); on --apply any refusal means NOTHING is written, exit 1, applied false. The engine is asked too: per ticket decide_batch runs over the stored events (event_log, read-only) then the planned ones; a refused event is listed like the others. Only an expect_seq conflict is NOT CHECKED until the write. --apply writes.
Exit 0 ok, 1 an event is refused (--apply: nothing written; dry run: would_refused not empty), 2 bad input or the engine could not run (NOT CHECKED, nothing written).
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('backfill-gates'); tower python) instead of --db, DRY ONLY: the stage-5 tickets are the rows at engine stage 5 (KV 7), read once; no copy of any ledger. --kv with --db is REFUSED (exit 2, nothing opened); --kv with --apply is
"NOT CHECKED: --apply is not built for --kv" (exit 2). A key whose read failed, a stage outside 0..8 and a (stage, sub_state) pair outside the rules are NOT CHECKED (exit 2). The events it would write have no field in the KV row: they are listed as "would record" lines and said NOT CHECKED as to their home;
the KV has no event log, so a duplicate or a refused event is not tried (not checked). The GitHub facts stay the caller's file (--github-json).
Usage: python3 tools/backfill_gates.py --db ledger.sqlite --github-json gh.json [--skip T1,T2] [--apply]
       python3 tools/backfill_gates.py --kv --github-json gh.json [--skip T1,T2]"""
import argparse
import hashlib
import json
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import db, kv_ledger, ledger, qa_reads  # noqa: E402
from bifrost.collector import _FAIL, _PASS, row_of  # noqa: E402
from bifrost.decide import EngineError, decide_batch  # noqa: E402

SOURCE, ACTOR, ROLE, CI_NAME, NC = "backfill", "dume", "Dum-E", "Tests", "not checked"
_SHA = re.compile(r"[0-9a-f]{40}\Z")
_READ = re.compile(r"^READ\s+(\d+)\s+([0-9a-f]{8})\s+(APPROVE|CHANGES)\b", re.M)
_NAME = re.compile(r"\s*\(\s*([A-Za-z][\w'-]*)")                      # READ 12 abcdef12 APPROVE (Hawkeye, ...)
_SIGNED = re.compile(r"^\s*Signed(?:\s+by)?\s*:?\s+([A-Za-z][\w'-]*)", re.M | re.I)       # a "Signed X" line in the same comment
_REVERT = re.compile(r"^revert-\d+")


def _ts(s):
    """GitHub stamp -> whole epoch seconds; anything else raises ValueError."""
    if not isinstance(s, str):
        raise ValueError("time")
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return int((d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp())


def _login(o):
    v = o.get("login") if isinstance(o, dict) else None
    if not isinstance(v, str) or not v.strip():
        raise ValueError("login")
    return v


def facts_of(p):
    """One PR of the fixture -> {ticket, number, head, merge, merged_at, merger, author, reads, runs} or None when it is not a merged PR of a row. Raises ValueError/KeyError/TypeError when malformed."""
    if p.get("merged") is not True:
        return None
    n, head, ref = p["number"], p["head"]["sha"], p["head"].get("ref") or ""
    if type(n) is not int or n <= 0 or not isinstance(head, str) or not _SHA.match(head) or not isinstance(p.get("merge_commit_sha"), str) or not _SHA.match(p["merge_commit_sha"]):
        raise ValueError("number, head sha or merge commit sha is missing")
    if _REVERT.match(ref) or (p.get("title") or "").startswith("Revert "):
        return None                                                    # a revert is no row's merged PR
    t = p.get("ticket")
    t = str(t) if isinstance(t, (str, int)) and not isinstance(t, bool) and str(t).strip() else row_of(ref, p.get("title"), p.get("body"))
    if not t:
        return None
    owner = p.get("owner") if isinstance(p.get("owner"), str) and p["owner"].strip() else (ref.split("-")[0] if re.match(r"(?!row-)[A-Za-z]+-", ref) else None)
    reads = []
    for c in p.get("comments") or []:
        _login(c.get("user"))                                              # a malformed comment is still a bad PR
        at, body = _ts(c["created_at"]), c.get("body") or ""
        sg = _SIGNED.search(body)
        for m in _READ.finditer(body):
            if int(m.group(1)) == n:
                nm = _NAME.match(body, m.end())
                who = nm.group(1) if nm else sg.group(1) if sg else ""     # the reader is the name in the text, never the GitHub login
                reads.append({"sha8": m.group(2), "verdict": m.group(3), "reader": who, "id": c["id"], "ts": at})
    return {"ticket": t, "number": n, "head": head, "merge": p["merge_commit_sha"], "merged_at": _ts(p["merged_at"]), "merger": _login(p["merged_by"]), "author": owner or _login(p["user"]), "owner": owner,
            "reads": reads, "runs": p.get("check_runs") or []}


def _ci(f):
    runs = [r for r in f["runs"] if r.get("name") == CI_NAME and r.get("head_sha") == f["head"] and r.get("status") == "completed"]
    if not runs:
        return None
    r = max(runs, key=lambda r: (_ts(r["completed_at"]), r["id"]))
    c = r.get("conclusion")
    return r, ("pass" if c in _PASS else "fail" if c in _FAIL else NC)


def events_of(t, f):
    """-> (envelopes, not_checked) for one ticket's merged PR. Order: MERGED, read, CI."""
    n, head, out, nc = f["number"], f["head"], [], []

    def env(sid, ev, who, ts):
        out.append({"ticket": t, "source": SOURCE, "source_id": sid, "actor": who, "role": ROLE, "ts": ts, "event": dict(ev, github_fact=True, pr=n)})
    env("pr:%d:merged:%s" % (n, f["merge"]), {"type": "MERGED", "head": head, "result": "pass", "evidence": f["merge"]}, f["merger"], f["merged_at"])
    got = qa_reads.read_line(t, head, f["reads"], f["author"])
    ln = got["line"]
    if ln is None:
        nc.append("read: not checked (no READ line on head %s)" % head[:8])
    elif ln["result"] == NC:
        nc.append("read: not checked (%s, head %s)" % (got["reason"], head[:8]))
    else:
        env("pr:%d:read:%s:%s" % (n, head[:8], ln["run_id"]), {"type": "QA_CHECK_RESULT", "check": "read", "head": head, "result": ln["result"], "run_id": ln["run_id"], "finished_at": ln["finished_at"]},
            ACTOR, ln["finished_at"])
    nc += ["read: line left out, %s (comment %s)" % (x["why"], x["id"]) for x in got["listed"]]
    ci = _ci(f)
    if ci is None:
        nc.append("ci: not checked (no completed %s run on head %s)" % (CI_NAME, head[:8]))
    else:
        r, res = ci
        env("pr:%d:ci:%s" % (n, r["id"]), {"type": "CI_RESULT", "head": head, "result": res, "check": CI_NAME, "run_id": r["id"], "evidence": r.get("html_url")}, ACTOR, _ts(r["completed_at"]))
    return out, nc


def plan(con, prs, skip=()):
    """-> (jobs, report). jobs = [(ticket, [envelopes])]. Only tickets at stage 5 are touched."""
    return plan_for([r[0] for r in con.execute("SELECT ticket FROM ticket_state WHERE stage = 5 ORDER BY ticket")], prs, skip)


def plan_for(stage5, prs, skip=()):
    """PURE. The plan for the tickets in `stage5` (a list of tickets), whatever store named them."""
    rep = {"tickets": {}, "not_at_stage_5": [], "bad_prs": []}
    by = {}
    for i, p in enumerate(prs):
        try:
            f = facts_of(p)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            rep["bad_prs"].append({"index": i, "number": p.get("number") if isinstance(p, dict) else None, "why": "%s: %s" % (type(e).__name__, e)})
            continue
        if f:
            by.setdefault(f["ticket"], []).append(f)
    jobs = []
    for t in stage5:
        if t in skip:
            rep["tickets"][t] = {"pr": None, "prs": [], "events": [], "not_checked": ["skipped by --skip"]}
            continue
        fs = sorted(by.get(t, []), key=lambda f: (f["merged_at"], f["number"]))
        if not fs:
            rep["tickets"][t] = {"pr": None, "prs": [], "events": [], "not_checked": ["PR none found: no merged PR names row %s in the facts given; every gate stays not checked" % t]}
            continue
        envs, nc = [], []
        for f in fs:                                                       # one event set (MERGED, read, CI) per merged PR
            e, n = events_of(t, f)
            envs += e
            nc += ["PR %d: %s" % (f["number"], x) for x in n] if len(fs) > 1 else n
        jobs.append((t, envs))
        rep["tickets"][t] = {"pr": fs[0]["number"] if len(fs) == 1 else None, "prs": [f["number"] for f in fs], "events": [e["event"]["type"] for e in envs], "not_checked": nc}
    rep["not_at_stage_5"] = sorted(t for t in by if t not in stage5)
    return jobs, rep


NOHOME = "NOT CHECKED: the events would record have no field in the KV row yet: nothing is written"
NOAPPLY = "NOT CHECKED: --apply is not built for --kv"


def kv_plan(rows, prs, skip=()):
    """PURE. rows = {ticket: row dict} -> (jobs, report, outside). The stage-5 tickets are the rows at engine stage 5 (KV 7); outside = {ticket: reason} of the rows whose stage is outside 0..8 or whose pair is outside the rules (NOT CHECKED)."""
    stages, outside = kv_ledger.engine_stages_split(rows)
    jobs, rep = plan_for(sorted((t for t, s in stages.items() if s == 5), key=lambda x: (len(x), x)), prs, skip)
    return jobs, rep, outside


def would_record_lines(jobs):
    """PURE. One 'would record: ...' line per event of the jobs (the KV row has no field for them)."""
    return ["would record: ticket %s %s pr %s source_id %s actor %s ts %s result %s" % (t, e["event"]["type"], e["event"]["pr"], e["source_id"], e["actor"], e["ts"], e["event"].get("result"))
            for t, envs in jobs for e in envs]


def run_kv(kvl, prs, skip=()):
    """I/O wrapper: the one read is kvl.rows(). Writes nothing. -> dict(report, would_record, not_checked)."""
    rows = kvl.rows()
    jobs, rep, outside = kv_plan(rows, prs, skip)
    return {"report": rep, "would_record": would_record_lines(jobs), "not_checked": kvl.failed_lines() + kv_ledger.outside_lines(outside)}


def main_kv(n):
    if n.apply:
        print(NOAPPLY, file=sys.stderr)
        return 2
    try:
        with open(n.github_json) as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("prs"), list):
            raise ValueError('the facts need {"prs": [...]}')
    except (OSError, ValueError) as e:
        print(json.dumps({"applied": False, "problems": ["input: %s: %s" % (type(e).__name__, e)]}))
        return 2
    kvl = kv_ledger.cli_open("backfill-gates")
    if kvl is None:
        return 2
    try:
        out = run_kv(kvl, data["prs"], {x.strip() for x in n.skip.split(",") if x.strip()})
    except kv_ledger.NotChecked as e:
        print(str(e), file=sys.stderr)
        return 2
    finally:
        kvl.close()
    rep = out["report"]
    rep.update(applied=False, kv=True, would_record=out["would_record"], no_home=NOHOME, not_checked=out["not_checked"])
    print(json.dumps(rep, sort_keys=True))
    return 2 if out["not_checked"] else 0


def run(con, jobs):
    out = {"accepted": 0, "duplicate": 0, "rejected": 0, "refusals": []}
    for t, envs in jobs:
        for e in envs:
            o = ledger.submit(con, e, now=e["ts"])
            out[o["status"]] += 1
            if o["status"] == "rejected":
                out["refusals"].append({"ticket": t, "source_id": e["source_id"], "reason": o["reason"]})
    return out


def precheck(look, jobs):
    """Every planned envelope tried WITHOUT a copy and without a write, `look` = the ledger opened read-only. -> [{ticket, source_id, reason}] of the envelopes ledger.submit would refuse for (1) ledger._problem, (2) its event id
    source:source_id already in the ledger (or earlier in this plan) with another content_sha (the same content is a duplicate, no refusal), (3) the ENGINE: per ticket decide_batch runs over the ticket's stored events (event_log, seq order)
    then the planned events that submit would hand to the engine (not a duplicate, not refused above), in order; the answers of the planned ones that are refused are listed with the engine reason. The id and the sha are made as ledger.submit makes them.
    An expect_seq conflict is NOT known here (only at write time). Raises EngineError when the engine cannot run: nothing was checked."""
    out, seen = [], {}
    for t, envs in jobs:
        feed = []                                                          # the envelopes submit would hand to the engine, in order
        for e in envs:
            why = ledger._problem(e)
            if not why:
                eid = "%s:%s" % (e["source"], e["source_id"])
                sha = hashlib.sha256(db.canon({k: e[k] for k in ("ticket", "event", "actor", "role", "ts")}).encode()).hexdigest()
                row = look.execute("SELECT content_sha FROM event_log WHERE event_id = ?", (eid,)).fetchone()
                prev = row[0] if row else seen.get(eid)
                if prev is not None and prev != sha:
                    why = "event id %s was used before with other content" % eid
                elif prev is None:
                    feed.append(e)
                seen.setdefault(eid, sha)
            if why:
                out.append({"ticket": t, "source_id": e["source_id"], "reason": why})
        if feed:
            stored = [json.loads(r[0]) for r in look.execute("SELECT body FROM event_log WHERE ticket = ? ORDER BY seq", (t,))]
            results, _ = decide_batch(None, stored + [e["event"] for e in feed])
            out += [{"ticket": t, "source_id": e["source_id"], "reason": r["refused"]} for e, r in zip(feed, results[len(stored):]) if not r["ok"]]
    return out


def _look(path):
    """The ledger file opened READ-ONLY (mode=ro): the dry run reads the stage-5 tickets from it and nothing else."""
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True)


NOREFUSAL = "NOT CHECKED: an expect_seq conflict is only known at write time (--apply)"
NOENGINE = "NOT CHECKED: the engine did not run, nothing was checked and nothing is written"


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("--db")
    a.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; dry only; tower python only")
    a.add_argument("--github-json", required=True, help="the GitHub facts as a JSON file (no network)")
    a.add_argument("--skip", default="", help="tickets to leave alone, comma separated")
    g = a.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="the default: read the ledger read-only, plan, write nothing")
    g.add_argument("--apply", action="store_true")
    n = a.parse_args(argv)
    rc = kv_ledger.refuse_cli(n.kv, n.db)
    if rc is not None:
        return rc
    if not n.kv and not n.db:
        a.error("--db is required (or --kv)")
    if n.kv:
        return main_kv(n)
    try:
        with open(n.github_json) as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or not isinstance(data.get("prs"), list):
            raise ValueError('the facts need {"prs": [...]}')
        skip = {x.strip() for x in n.skip.split(",") if x.strip()}
        if n.apply:
            db.migrate(db.connect(n.db)).close()
        look = _look(n.db)
        try:
            jobs, rep = plan(look, data["prs"], skip)
            try:
                refused = precheck(look, jobs)
            except EngineError as e:                                       # the engine could not run: not checked, nothing is written
                print(json.dumps({"applied": False, "not_checked": ["%s: %s" % (NOENGINE, e)]}))
                return 2
        finally:
            look.close()
        if n.apply:
            if refused:                                                    # no partial apply: one refusal known = nothing is written
                rep.update(applied=False, refused=refused, dry_run={"rejected": len(refused)}, written=None, would_write=0, not_checked=[NOREFUSAL])
                print(json.dumps(rep, sort_keys=True))
                return 1
            out = run(db.migrate(db.connect(n.db)), jobs)
            rep.update(applied=True, written=out)
            print(json.dumps(rep, sort_keys=True))
            return 1 if out["rejected"] else 0
    except (OSError, ValueError, sqlite3.Error, EngineError, ledger.Conflict) as e:
        print(json.dumps({"applied": False, "problems": ["input: %s: %s" % (type(e).__name__, e)]}))
        return 2
    rep.update(applied=False, would_write=sum(len(e) for _, e in jobs), would_record=would_record_lines(jobs), would_refused=refused, not_checked=[NOREFUSAL])
    print(json.dumps(rep, sort_keys=True))
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
