#!/usr/bin/env python3
"""W5-5b-2: the Dum-E step that puts QA check results into the ledger and asks the ledger for the verdict.

Trigger: Dum-E runs it when a check ends on a ticket in QA: the CI run (Collector CI_RESULT, via qa_glue.ci_line), the QA Server run end (scope and test_honesty, via
qa_glue.server_line), the reader's APPROVE or CHANGES on the exact head, and the by-eye OK. Each trigger writes its line(s) into one order file:
  {"ticket": "T1", "need": {"test_honesty": true, "scope": true, "ci": true, "read": false, "by_eye": false},
   "lines": [{"check", "head", "result": pass|fail|not checked, "run_id", "finished_at"}, ...]}
One line is one ledger submit (QA_CHECK_RESULT, role Dum-E, source_id <check>:<head8>:<run_id>, so the same run is never counted twice). Then it reads the ledger's own
results of the ticket on its current head and, when every required check passed, submits QA_PASSED; when a required one failed, QA_FAILED. Nothing is made while one is owed.

  python3 tools/qa_submit.py order.json --db ledger.sqlite [--apply]     (no --apply: dry run on a copy, the ledger file is not touched)
  --ticket-facts FILE (row 2043, BIF-08): {"ticket": "T1", "row": <KV row>, "facts": <qa_tick facts of the ticket>}. The need of the TICKET is made from it by qa_feed.need_of (the same source as the QA tick) and the order's need must be
  EXACTLY that need (the five checks, nothing lowered, nothing raised, no other key): any difference, or no readable ticket need, is one 'not checked:' line, exit 2, nothing written. Without --ticket-facts the CLI refuses.
  --kv: the KV row holds no events, so it prints NOT CHECKED per ticket, exit 2, reads and writes nothing.
Exit: 0 done (verdict or none), 1 a line was refused, 2 not checked: the order or the ledger could not be read, or the engine failed or another event came in (nothing half written: submit is one transaction)."""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import exit_tick  # noqa: E402
from bifrost import db, kv_ledger, ledger, qa, qa_feed, qa_results  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402

ACTOR, ROLE, SOURCE = "dume", "Dum-E", "qa_submit"


def _line_env(ticket, ln, ts):
    head = ln.get("head") if isinstance(ln.get("head"), str) else ""
    sid = "%s:%s:%s" % (ln.get("check"), head[:8], ln.get("run_id"))
    ev = {k: ln.get(k) for k in ("check", "head", "result", "run_id", "finished_at")}
    ev["type"] = "QA_CHECK_RESULT"
    if isinstance(ev.get("finished_at"), str):                   # qa_glue lines carry an ISO time, the ledger wants whole seconds (W5-5f); a bad string stays as it is and is refused
        try:
            ev["finished_at"] = int(datetime.fromisoformat(ev["finished_at"]).timestamp())
        except ValueError:
            pass
    if ln.get("extra_files"):
        ev["extra_files"] = ln["extra_files"]                    # the ledger keeps it: the read is then required (qa_results.need_with_extras)
    return {"ticket": ticket, "source": SOURCE, "source_id": sid, "event": ev, "actor": ACTOR, "role": ROLE, "ts": ts}


def current_head(con, ticket):
    """The head of the ticket's newest event that names one, leaving QA results out (a result of an old head must not move the head)."""
    r = con.execute("SELECT head FROM event_log WHERE ticket = ? AND head IS NOT NULL AND kind != 'QA_CHECK_RESULT' ORDER BY seq DESC LIMIT 1", (ticket,)).fetchone()
    return r[0] if r else None


def ledger_results(con, ticket, head):
    rows = con.execute("SELECT event_id, body FROM event_log WHERE ticket = ? AND kind = 'QA_CHECK_RESULT' AND head = ? ORDER BY seq", (ticket, head)).fetchall()
    return [(eid, json.loads(body)) for eid, body in rows]


def _apply(con, order, now, ticket_head=None):
    ticket, need = str(order["ticket"]), order["need"]
    if ticket_head is not None and current_head(con, ticket) != ticket_head:   # H1: the facts are for another head than the ledger's: the need of that head is not the need of this one
        raise ValueError("not checked: the ticket facts are for head %s but the ledger's head is %s (refused: head differs)" % (str(ticket_head)[:8], str(current_head(con, ticket))[:8]))
    out = {"ticket": ticket, "submitted": 0, "duplicates": 0, "refused": [], "verdict": None, "applied": True}
    for i, ln in enumerate(order["lines"]):
        got = ledger.submit(con, _line_env(ticket, ln, now + i), now=now)
        if got["status"] == "accepted":
            out["submitted"] += 1
        elif got["status"] == "duplicate":
            out["duplicates"] += 1
        else:
            out["refused"].append({"line": ln, "reason": got.get("reason")})
    st = ledger.load_state(con, ticket)
    head = current_head(con, ticket)
    if st is None or st.get("state") != "3" or head is None:
        return out
    got = ledger_results(con, ticket, head)
    v = qa.verdict(qa_results.need_with_extras(need, [b for _, b in got]), qa.latest([b for _, b in got]), head)
    if v is not None:
        ev = {"type": v, "head": head, "evidence": {"results": [eid for eid, _ in got]}}
        sub = ledger.submit(con, {"ticket": ticket, "source": SOURCE, "source_id": "%s:%s:%s" % (v, head[:8], len(got)), "event": ev, "actor": ACTOR, "role": ROLE,
                                  "ts": now + len(order["lines"]) + 1}, now=now)
        if sub["status"] == "rejected":
            out["refused"].append({"line": ev, "reason": sub.get("reason")})
        else:
            out["verdict"] = v
    return out


NEED_KEYS = qa.ALWAYS + ("read", "by_eye")


def same_need(order_need, ticket_need):
    """Row 2043: raises ValueError('not checked: ...') unless the order's need is exactly the ticket's (five keys, booleans, equal). The order file never decides the need."""
    if not isinstance(ticket_need, dict) or set(ticket_need) != set(NEED_KEYS) or any(not isinstance(ticket_need[c], bool) for c in NEED_KEYS):
        raise ValueError("not checked: the ticket has no recorded need")
    if not isinstance(order_need, dict) or set(order_need) != set(NEED_KEYS):
        raise ValueError("not checked: the order need must name exactly %s" % ", ".join(NEED_KEYS))
    for c in NEED_KEYS:
        if order_need[c] is not ticket_need[c]:
            raise ValueError("not checked: the order says need.%s is %s but the ticket needs %s (the need comes from the ticket, not the order file)" % (c, order_need[c], ticket_need[c]))


def _read(path):
    """the text of a regular file of at most exit_tick.MAX_INPUT bytes through exit_tick.open_regular: a FIFO, a symlink or a folder is an OSError before anything blocks; more is ValueError; the fd is closed on every path"""
    fd = exit_tick.open_regular(str(path), os.O_RDONLY)
    try:
        data = b""
        while len(data) <= exit_tick.MAX_INPUT:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            data += chunk
    finally:
        os.close(fd)
    if len(data) > exit_tick.MAX_INPUT:
        raise ValueError("file too big (over %d bytes)" % exit_tick.MAX_INPUT)
    return data.decode("utf-8")


def ticket_need_from(path, ticket, numstat, merge_base):
    """Row 2043: -> (need, head) of the ticket from the --ticket-facts file via qa_feed.need_of. Raises ValueError('not checked: ...') on anything not readable (never a guess)."""
    try:
        d = json.loads(_read(path))
        if not isinstance(d, dict) or d.get("ticket") != ticket or not isinstance(d.get("row"), dict) or not isinstance(d.get("facts"), dict):
            raise ValueError("needs ticket (the order's), row and facts")
        need, head = qa_feed.need_of(ticket, d["row"], d["facts"], numstat, merge_base)
    except (OSError, ValueError, RecursionError, qa_feed.Cannot) as e:      # D1: a 100000-deep json is RecursionError, not a traceback
        why = (str(e).splitlines() or [""])[0][:150]
        raise ValueError("not checked: no need of the ticket (%s)" % why)
    return need, head


def run(path, order, apply=False, now=None, ticket_need=None, ticket_head=None):
    now = int(time.time()) if now is None else now
    if not isinstance(order, dict) or not isinstance(order.get("ticket"), str) or not isinstance(order.get("need"), dict) or not isinstance(order.get("lines"), list) \
            or not all(isinstance(x, dict) for x in order["lines"]):
        raise ValueError("not checked: the order needs ticket, need (an object) and lines (a list of objects)")
    need = order["need"]
    if any(need.get(c) is not True for c in qa.ALWAYS) or any(not isinstance(need.get(c), bool) for c in ("read", "by_eye")):
        raise ValueError("not checked: need must say true for %s and true or false for read and by_eye (the order file cannot lower what blocks every ticket)" % ", ".join(qa.ALWAYS))
    if ticket_need is not None:                                   # row 2043: set by the CLI always; a library caller that passes none keeps the old behaviour
        same_need(need, ticket_need)
    if apply:
        con = db.migrate(db.connect(path))
        try:
            return _apply(con, order, now, ticket_head)
        finally:
            con.close()
    with tempfile.TemporaryDirectory() as d:
        copy = os.path.join(d, "copy.db")
        shutil.copyfile(path, copy)
        con = db.migrate(db.connect(copy))
        try:
            out = _apply(con, order, now, ticket_head)
        finally:
            con.close()
    out["applied"] = False
    return out


KV_LINE = "NOT CHECKED: the KV ledger holds no events (no READY_CHECK_PASSED body / QA_CHECK_RESULT per head): nothing to submit"


def run_kv(kvl, tickets, apply=False):
    """--kv: the one ledger is the KV and its row has no event log, so there is nothing to submit. Reads nothing, writes nothing (apply changes nothing). -> (2, one line per ticket)."""
    return 2, ["%s: %s" % (t, KV_LINE) for t in tickets]


def main(argv=None, numstat=None, merge_base=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("order", nargs="?")
    ap.add_argument("--db")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--ticket-facts", help="json {ticket, row, facts}: the ticket's need is made from it (qa_feed.need_of); required without --kv")
    ap.add_argument("--kv", action="store_true", help="the ledger is the KV: prints NOT CHECKED per ticket (no events there), exit 2, reads and writes nothing")
    ap.add_argument("--ticket", help="with --kv: ticket id(s), comma separated")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        ts = [x.strip() for x in (a.ticket or "").split(",") if x.strip()]
        if not ts and a.order:
            try:
                ts = [str(json.loads(_read(a.order))["ticket"])]
            except (OSError, ValueError, KeyError, TypeError, RecursionError) as e:
                print("not checked: %s" % (type(e).__name__ if isinstance(e, RecursionError) else e), file=sys.stderr)
                return 2
        if not ts:
            ap.error("--kv needs --ticket or an order file")
        kvl = kv_ledger.cli_open("qa-submit")
        if kvl is None:
            return 2
        try:
            code, lines = run_kv(kvl, ts, apply=a.apply)
        finally:
            kvl.close()
        for ln in lines:
            print(ln, file=sys.stderr)
        return code
    if not (a.order and a.db):
        ap.error("order and --db are required without --kv")
    try:
        order = json.loads(_read(a.order))
        if not a.ticket_facts:
            raise ValueError("not checked: no --ticket-facts, so the need of the ticket is not recorded (the order file cannot supply it)")
        if numstat is None or merge_base is None:
            import qa_tick
            numstat, merge_base = numstat or qa_tick.git_numstat, merge_base or qa_tick.git_merge_base
        tk = order.get("ticket") if isinstance(order, dict) else None
        if not isinstance(tk, str):
            raise ValueError("not checked: the order needs ticket, need (an object) and lines (a list of objects)")
        tneed, thead = ticket_need_from(a.ticket_facts, tk, numstat, merge_base)
        out = run(a.db, order, apply=a.apply, ticket_need=tneed, ticket_head=thead)
    except (OSError, ValueError, RecursionError, sqlite3.Error, EngineError, ledger.Conflict) as e:
        print("not checked: %s" % str(e).removeprefix("not checked: "), file=sys.stderr)      # the raised text already starts with it
        return 2
    print(json.dumps(out, indent=1, sort_keys=True))
    return 1 if out["refused"] else 0


if __name__ == "__main__":
    sys.exit(main())
