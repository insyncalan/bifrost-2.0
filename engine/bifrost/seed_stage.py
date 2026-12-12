"""W9-3c: put the cutover tickets at their TRUE stage. The cutover (W9-3) wrote every Active Sprint row at 0 Backlog and refuses a second --apply, so this is a separate command that adds events to
those existing tickets. Each step is an event the transitions list allows (rules/transitions.json), sent through ledger.submit, so the engine decides every move and refuses an illegal one.
The true stage is the board Status of the stored project read (Dum-E: dume body project.items.3), mapped old -> new:
  0 Ticket review -> stays 0 Backlog.   1 Not started -> 1 Ready for Build ONLY if the ticket body passes the ready lint (ready.py) AND the board lint verdict (--lint, L7+L8) passes AND its REVIEW stamp is current, else stays 0 Backlog.
  3 PR open -> 2 Build when the PR is a draft, 3 QA when it is open and not a draft (the PR state comes from --prs; no PR fact = stays 0 Backlog).
  6 Merge ready -> 4 Ready to Merge.   7 Merged -> 5 Merged.   8 Released -> 6 Released.
The live board names (the stage list of rules/transitions.json, exact "digit space name") are taken too: 1 Ready for Build (same proof as 1 Not started), 2 Build, 3 QA, 4 Ready to Merge, 5 Merged, 6 Released each -> that stage; 0 Backlog stays. Case, spacing and any other name: no stage, listed.
The rows the old ledger had merged (old_merged in their TICKET_CREATED) stay at 0 Backlog (ruled 28-11).   The rows the old ledger had merged (old_merged in their TICKET_CREATED) stay at 0 Backlog (ruled 28-11).
Anything that cannot be proved from a fact stays at 0 Backlog and is LISTED with its reason. A ticket whose stage is not 0 Backlog is refused. Dry run is the default: the moves are tried on a COPY of the
ledger and counted, nothing is written; `--apply` writes, and only if the whole dry run was accepted.
Usage: python3 -m bifrost.seed_stage --db ledger.sqlite --items items.json --ts N [--prs prs.json] [--bodies bodies.json] [--lint lint.json] [--skip T1,T2] [--apply].
items.json = the stored project read (a list of items, or the Dum-E file whose "body" holds that list); prs.json = {"<ticket>": {"draft": true|false}}; bodies.json = {"<ticket>": "<issue body>"}.
lint.json = {"<ticket>": {"pass": true|false, "codes": ["L8"], "stamp": "current"|"stale"|"none"}}: the board lint verdict, made on the tower by gates/ticket_lint.py (pass = L7+L8 pass; stamp current = the last REVIEW APPROVE stamp, in the body or a comment, matches the current hash). L7/L8 are not in this repo; a missing or malformed verdict keeps the ticket at 0 Backlog.
Exit 0 = ok, 1 = a move was refused by the engine (nothing written), or a ticket was 'not checked: no body, no hash' (listed in not_checked; the other tickets are still moved), 2 = bad input or nothing written."""
import argparse
import json
import os
import sqlite3
import sys

from . import regfile, db, kv_ledger, ledger, ready

PLAN_REPO = "insyncalan/clark-plan"      # the same filter as tools/shadow_daily.py: only an Issue of the plan repo is a ticket

CHAIN = {                  # the events that walk a ticket from 0 Backlog up to a stage; each is a row of rules/transitions.json
    1: ("READY_CHECK_PASSED",),
    2: ("READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED"),
    3: ("READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED"),
    4: ("READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED", "QA_PASSED"),
    5: ("READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED", "QA_PASSED", "MERGED"),
    6: ("READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED", "QA_PASSED", "MERGED", "RELEASE_CHECK_PASSED"),
}
READY_NAMES = ("1 Not started", "1 Ready for Build")      # the old board name and the live one (rules/transitions.json); both need the same proof; the old board name is read on purpose (a board item may still carry it)
DIRECT = {"6 Merge ready": 4, "7 Merged": 5, "8 Released": 6,      # the old board names, read on purpose: an item may still carry one, so each maps to its engine stage next to the live names
          "2 Build": 2, "3 QA": 3, "4 Ready to Merge": 4, "5 Merged": 5, "6 Released": 6}      # the live names = the stage list of rules/transitions.json
NO_HASH = "not checked: no body, no hash"      # a ticket whose chain has a READY_CHECK_PASSED step needs a stored body with a five-item section: the event carries its hash, never none (ledger.py refuses a hashless one)
STAMPS = ("current", "stale", "none")
PASSES = ("BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED")      # these two rows are taken only with result pass


def load_items(raw):
    """-> {ticket: item} from the stored read (a list, or the Dum-E file whose body is that list as text); only Issues of the plan repo."""
    if isinstance(raw, dict) and isinstance(raw.get("body"), str):
        raw = json.loads(raw["body"])
    if not isinstance(raw, list):
        raise ValueError("the items are not a list")
    out = {}
    for it in raw:
        c = it.get("content") if isinstance(it, dict) and isinstance(it.get("content"), dict) else {}
        if it.get("type") != "Issue" or c.get("repository") != PLAN_REPO:      # a PR or an issue of another repo can carry a plan row's number: never a ticket here
            continue
        n = c.get("number")
        if isinstance(n, int) and not isinstance(n, bool):
            out[str(n)] = it
    return out


def target(ticket, status, prs, bodies, lint=None):
    """-> (stage, why). stage None = it stays at 0 Backlog and `why` says what is missing."""
    if status == "0 Ticket review":
        return None, "board status 0 Ticket review: stays in Backlog"
    if status in READY_NAMES:
        body = bodies.get(ticket)
        if not isinstance(body, str):
            return None, status + ": no ticket body given, the ready lint was not run"
        ok, _cases, codes = ready.ready_lint(body)
        if not ok:
            return None, status + ": the ready lint fails (" + ", ".join(codes) + ")"
        v = (lint or {}).get(ticket)
        if not isinstance(v, dict) or not isinstance(v.get("pass"), bool) or v.get("stamp") not in STAMPS:
            return None, status + ": no board lint verdict given (or it is malformed)"
        if not v["pass"]:
            c = v.get("codes")
            return None, status + ": the board lint fails (" + ", ".join(str(x) for x in c if isinstance(x, str)) + ")" if isinstance(c, list) else status + ": the board lint fails"
        if v["stamp"] == "none":
            return None, status + ": no REVIEW stamp"
        if v["stamp"] == "stale":
            return None, status + ": the REVIEW stamp is stale (the body changed after it)"
        return 1, ""
    if status == "3 PR open":
        pr = prs.get(ticket)
        if not isinstance(pr, dict) or not isinstance(pr.get("draft"), bool):
            return None, "3 PR open: no PR state (draft or not) given"
        return (2, "") if pr["draft"] else (3, "")
    if status in DIRECT:
        return DIRECT[status], ""
    return None, f"board status {status!r} has no stage"


def plan(con, items, prs, bodies, skip=(), lint=None):
    """-> (moves, kept, refused): moves = [(ticket, stage, status)], kept = [(ticket, reason)] stays at Backlog, refused = [(ticket, reason)] not at Backlog."""
    moves, kept, refused = [], [], []
    old_merged = set()
    for r in con.execute("SELECT ticket, body FROM event_log WHERE kind = 'TICKET_CREATED'"):
        if json.loads(r["body"]).get("old_merged"):
            old_merged.add(r["ticket"])
    for (t,) in con.execute("SELECT DISTINCT ticket FROM event_log ORDER BY ticket").fetchall():
        st = ledger.load_state(con, t)
        stage = ledger.stage_of(st)[0] if st else None
        if stage != 0:
            refused.append((t, f"the ticket is at stage {stage}, not 0 Backlog"))
        elif t in skip:
            kept.append((t, "skipped by --skip: stays at Backlog"))
        elif t in old_merged:
            kept.append((t, "old_merged: stays at Backlog (ruled 28-11)"))
        elif t not in items:
            kept.append((t, "no row on the board read"))
        else:
            status = items[t].get("status") or ""
            to, why = target(t, status, prs, bodies, lint)
            b = bodies.get(t)
            if to and not (isinstance(b, str) and ready.five_items_hash(b)):
                to, why = None, NO_HASH + " (%s: every step chain starts with READY_CHECK_PASSED, which records the five-item hash of the stored body)" % status
            (moves.append((t, to, status)) if to else kept.append((t, why)))
    return moves, kept, refused


def _envelope(ticket, step, stage, status, ts, body=None):
    evidence = {"seed": f"board status {status} -> stage {stage}", "ts": ts}
    ev = ready.ready_passed_event(body, evidence=evidence) if step == "READY_CHECK_PASSED" and isinstance(body, str) else {"type": step, "evidence": evidence}
    if step in PASSES:
        ev["result"] = "pass"
    return {"ticket": ticket, "source": "seed-stage", "source_id": f"{ticket}:{step}", "actor": "seed-stage", "role": "Dum-E", "ts": ts, "event": ev}


def run(con, moves, ts, bodies=None):
    """Send every step of every move. -> {"moved", "steps", "refused", "stages"} (refused = [(ticket, step, reason)])."""
    out = {"moved": 0, "steps": 0, "refused": [], "stages": {}}
    for t, stage, status in moves:
        ok = True
        for step in CHAIN[stage]:
            o = ledger.submit(con, _envelope(t, step, stage, status, ts, (bodies or {}).get(t)), ts)
            if o["status"] == "accepted":
                out["steps"] += 1
            elif o["status"] != "duplicate":
                out["refused"].append((t, step, o["reason"]))
                ok = False
                break
        out["moved"] += ok
    for s, n in con.execute("SELECT stage, COUNT(*) FROM ticket_state GROUP BY stage ORDER BY stage"):
        out["stages"][str(s)] = n
    return out


def plan_kv(rows, items, prs, bodies, skip=(), lint=None, old_merged=()):
    """PURE --kv plan over {ticket: row dict}: as plan(), the ticket's stage read from the KV row (KV stage 0 = at Backlog). -> (moves, kept, refused, missing); missing = board tickets with no KV row.
    old_merged is an event field, NOT in the KV: only the set the caller passes is honoured. The READY_CHECK_PASSED body hash is not written to the KV, so NO_HASH does not apply."""
    moves, kept, refused, missing = [], [], [], []
    for t in sorted(set(rows) | set(items)):
        if t not in rows:
            missing.append(t)
            continue
        stage = kv_ledger.kv_stage_of(rows[t])
        if stage != 0:
            refused.append((t, "the ticket is at KV stage %s, not 0 Backlog" % stage))
        elif t in skip:
            kept.append((t, "skipped by --skip: stays at Backlog"))
        elif t in old_merged:
            kept.append((t, "old_merged: stays at Backlog (ruled 28-11)"))
        elif t not in items:
            kept.append((t, "no row on the board read"))
        else:
            status = items[t].get("status") or ""
            to, why = target(t, status, prs, bodies, lint)
            (moves.append((t, to, status)) if to else kept.append((t, why)))
    return moves, kept, refused, missing


def decide_kv(rows, items, prs=None, bodies=None, skip=(), lint=None, old_merged=(), apply=False):
    """PURE: the whole decision of --kv over {ticket: row dict}. -> (exit code, report dict, todo); todo = [(ticket, stage, reason)] the I/O part writes when apply.
    Engine stages 3 and 4 move to KV 3 / 6 with a sub_state; a move the stage rules do not allow, or a board ticket with no KV row, is in not_checked and never written. The report is as for a dry run (applied False on every move)."""
    prs, bodies = prs or {}, bodies or {}
    moves, kept, not_at_backlog, missing = plan_kv(rows, items, prs, bodies, set(skip), lint, set(old_merged))
    out = {"moves": [], "kept": kept, "not_at_backlog": not_at_backlog, "no_kv_row": missing, "not_checked": [], "refused": [], "applied": bool(apply),
           "note": "NOT CHECKED: READY_CHECK_PASSED bodies, hashes and old_merged are events, not in the KV"}
    for t in missing:
        out["not_checked"].append((t, "ticket has no row in the KV"))
    todo = []
    for t, stage, status in moves:
        try:
            m = kv_ledger.plan_move(rows[t], t, stage)
        except kv_ledger.NotChecked as e:
            out["not_checked"].append((t, str(e)))
            continue
        out["moves"].append({"ticket": t, "from": m["frm"], "to": m["to"], "applied": False})
        todo.append((t, stage, "seed stage: board status %s -> stage %s" % (status, stage)))
    return exit_kv(out), out, todo


def exit_kv(out):
    """PURE exit code of a --kv report: 1 when anything is refused or not checked, else 0."""
    return 1 if out["refused"] or out["not_checked"] else 0


def run_kv(kvl, items, prs=None, bodies=None, skip=(), lint=None, apply=False, old_merged=()):
    """--kv, thin I/O: read the rows, decide with decide_kv, write each planned move through KVLedger.move only when apply. -> (exit code, report dict).
    A guard refusal is listed in refused and never bypassed."""
    kv_rows = kvl.rows()
    code, out, todo = decide_kv(kv_rows, items, prs, bodies, skip, lint, old_merged, apply)
    if not apply:
        return code, out
    by_t = {m["ticket"]: m for m in out["moves"]}
    stopped = False
    for t, stage, reason in todo:
        if stopped:      # row 2276: the queue was unreachable on an earlier ticket; this one was never tried, so it is NOT CHECKED and never reported as a move
            out["moves"].remove(by_t[t])
            out["not_checked"].append((t, "NOT CHECKED: ticket %s not tried: the queue stopped the run, nothing written" % t))
            continue
        try:
            got = kvl.get(t)      # row 2191 AP4: the write is made on the revision of a read that still shows the row the plan was made on
            if got is None or got[0] != kv_rows.get(t):
                raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % t)
            m = kvl.move(t, stage, "seed_stage", reason, apply=True, if_rev=got[1], allow_hashless=True)      # row 2316: the seed writes stage 1 rows whose hash is an event, not in the KV
        except kv_ledger.QueueUnreachable as e:      # row 2276: one entry, the loop stops, no direct write
            out["moves"].remove(by_t[t])
            out["not_checked"].append((t, str(e)))
            stopped = True
            continue
        except kv_ledger.NotChecked as e:
            out["moves"].remove(by_t[t])
            out["not_checked"].append((t, str(e)))
            continue
        except Exception as e:
            out["moves"].remove(by_t[t])
            guard_refusal = getattr(kvl.guard, "DirectWriteRefused", ())
            if guard_refusal and isinstance(e, guard_refusal):
                out["refused"].append((t, str(e)))
            else:
                out["not_checked"].append((t, "the write failed: %s: %s" % (type(e).__name__, e)))
            continue
        by_t[t]["applied"] = m["applied"]
    return exit_kv(out), out


def _copy(path):
    fd = regfile.open_fd(path)      # opened once, no size cap: a FIFO, a symlink, a folder is refused; sqlite reads THIS file, not the path again
    try:
        src = sqlite3.connect("file:/dev/fd/%d?mode=ro" % fd, uri=True)
        try:
            mem = db.connect()
            src.backup(mem)
        finally:
            src.close()
    finally:
        os.close(fd)
    return mem


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("--db")
    a.add_argument("--items", required=True)
    a.add_argument("--ts", type=int)
    a.add_argument("--prs")
    a.add_argument("--bodies")
    a.add_argument("--lint", help="board lint verdicts {ticket: {pass, codes, stamp}} made on the tower")
    a.add_argument("--skip", default="", help="tickets to leave at Backlog, comma separated")
    a.add_argument("--apply", action="store_true")
    a.add_argument("--kv", action="store_true", help="the stage moves on the live KV ledger (the NATS bucket ITEMS; dry unless --apply); NOT CHECKED, exit 2, when it cannot be reached; no --db is opened")
    n = a.parse_args(argv)
    rc = kv_ledger.refuse_cli(n.kv, n.db)
    if rc is not None:
        return rc
    if n.kv:
        kvl = kv_ledger.cli_open("seed-stage")
        if kvl is None:
            return 2
        try:
            items = load_items(regfile.read_json(n.items))
            prs = regfile.read_json(n.prs) if n.prs else {}
            bodies = regfile.read_json(n.bodies) if n.bodies else {}
            lint = regfile.read_json(n.lint) if n.lint else {}
            code, out = run_kv(kvl, items, prs, bodies, {x.strip() for x in n.skip.split(",") if x.strip()}, lint, apply=n.apply)
        except (OSError, ValueError) as e:
            print(json.dumps({"applied": False, "problems": [f"input: {type(e).__name__}: {e}"]}))
            return 2
        finally:
            kvl.close()
        print(json.dumps(out, sort_keys=True, default=str))
        return code
    if not (n.db and n.ts is not None):
        a.error("--db and --ts are required without --kv")
    try:
        items = load_items(regfile.read_json(n.items))
        prs = regfile.read_json(n.prs) if n.prs else {}
        bodies = regfile.read_json(n.bodies) if n.bodies else {}
        lint = regfile.read_json(n.lint) if n.lint else {}
        look = _copy(n.db)
        moves, kept, refused = plan(look, items, prs, bodies, {x.strip() for x in n.skip.split(",") if x.strip()}, lint)
        dry = run(look, moves, n.ts, bodies)
    except (OSError, ValueError, sqlite3.Error) as e:
        print(json.dumps({"applied": False, "problems": [f"input: {type(e).__name__}: {e}"]}))
        return 2
    not_checked = [(t, why) for t, why in kept if why.startswith(NO_HASH)]
    report = {"moves": len(moves), "kept": kept, "not_checked": not_checked, "not_at_backlog": refused, "dry_run": dry}
    if dry["refused"]:
        print(json.dumps(dict(report, applied=False, problems=["the engine refused a step: nothing written"]), sort_keys=True))
        return 1
    if not n.apply:
        print(json.dumps(dict(report, applied=False), sort_keys=True))
        return 1 if not_checked else 0
    out = run(db.migrate(db.connect(n.db)), moves, n.ts, bodies)
    print(json.dumps(dict(report, applied=True, written=out), sort_keys=True))
    return 0 if not out["refused"] and not not_checked else 1


if __name__ == "__main__":
    sys.exit(main())
