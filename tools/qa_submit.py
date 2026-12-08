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
import re
import shutil
import sqlite3
import stat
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


def run_kv(kvl, tickets, apply=False, runs=None, bodies=None, repo=None, state=None, now=None, merge_base=None, numstat=None, changed=None, gh_dir=None):
    """--kv without runs: the one ledger is the KV and its row has no event log, so there is nothing to submit. Reads nothing, writes nothing (apply changes nothing). -> (2, one line per ticket).
    With runs (row 2223): see run_kv_runs."""
    if runs is None:
        return 2, ["%s: %s" % (t, KV_LINE) for t in tickets]
    return run_kv_runs(kvl, tickets, apply, runs, bodies, repo, state, now, merge_base, numstat, changed, gh_dir)


MAX_BODY = 65536
# every control but the newline (a ticket body is multi-line): C0 incl. CR and tab, DEL, C1 (\x80-\x9f, so NEL), soft hyphen, line/paragraph separators, bidi marks and controls, zero-width characters and the deprecated format controls (U+206A-U+206F), the BOM, no-break and ideographic spaces, the combining grapheme joiner, the Hangul choseong filler, variation selector-16 and the braille blank (U+00A0, U+3000, U+034F, U+115F, U+FE0F, U+2800),
# the interlinear annotation marks, tag characters, the Mongolian vowel separator, and any lone surrogate (it cannot be encoded to UTF-8)
CONTROL = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\u00a0\u3000\u034f\u115f\ufe0f\u2800\ufff9-\ufffb\ud800-\udfff\U000e0000-\U000e007f]")


def run_kv_runs(kvl, tickets, apply, runs, bodies, repo, state, now, merge_base, numstat, changed, gh_dir=None):
    """Row 2223: for each ticket at stage 3 the facts are made from its QA run folder RUNS/<pr>-<head8>/ (qa_facts_make.build_entry, then the scope line of qa_scope), and qa_tick.kv_run (dry: the plan, nothing written) or, with apply
    and a state dict {"apply_done": [...]}, qa_tick.apply_run (the same qa_record guarded write as qa_tick --apply: the one writer, one row at a time, only the QA result and the stage) is run over those tickets. A ticket whose folder, body, head or
    row is bad is NOT CHECKED ("NOT CHECKED: ticket <id>: why"): no verdict, no move, the others go on. A ticket with a body over MAX_BODY characters or a control character in it is NOT CHECKED. -> (exit code, lines)."""
    import qa_facts_make
    import qa_scope
    import qa_tick
    from bifrost import exit_check, qa_feed
    sl = exit_tick.safe_line
    merge_base, numstat, changed = merge_base or qa_tick.git_merge_base, numstat or qa_tick.git_numstat, changed or exit_check.tests_changed
    try:
        rows = kvl.rows()
        if not isinstance(rows, dict) or not isinstance(bodies, dict):
            raise ValueError("rows or bodies are not an object")
    except Exception as e:      # noqa: BLE001  the KV could not be read: one line, never a traceback
        return 2, [sl("NOT CHECKED: the KV rows or the bodies could not be read (%s), nothing written" % type(e).__name__)]
    if apply and not isinstance(state, dict):
        return 2, [sl("NOT CHECKED: --apply needs the state {\"apply_done\": [...]}, nothing written")]
    lines, facts, sel = [], {}, {}
    for t in tickets:
        try:
            if not (isinstance(t, str) and t.isascii() and t.isdigit() and len(t) <= 12):
                raise ValueError("the ticket id is not a row number")
            if t not in rows:
                raise ValueError("no row in the KV")
            stage3, nc = qa_tick._tickets({t: rows[t]})
            if nc:
                raise ValueError(nc[0].replace("NOT CHECKED: ", "", 1))
            if t not in stage3:
                raise ValueError("the row is not at stage 3 (QA): nothing to submit")
            body = bodies.get(t)
            if isinstance(body, str) and (len(body) > MAX_BODY or CONTROL.search(body)):
                raise ValueError("the ticket body is over %d characters or has a control character" % MAX_BODY)
            e = qa_facts_make.build_entry(t, rows[t], body, runs, repo, merge_base, changed, now=int(time.time()) if now is None else now)
            have = {x.get("check"): x.get("result") for x in e["order"]["lines"] if isinstance(x, dict)}
            for chk, fname in (("test_honesty", "test_honesty.json"), ("ci", "ci_runs.json")):      # a missing file or a skipped/unfinished CI is NOT CHECKED with a line, never a quiet no-move
                if "fail" not in have.values() and have.get(chk) not in ("pass", "fail"):      # a run that already failed stays a QA_FAILED (a fail never passes anything)
                    raise ValueError("the %s result is %s (%s missing, unreadable or without a finished run): nothing submitted" % (chk, have.get(chk, "missing"), fname))
            line, _word = qa_scope._ticket(t, e, int(time.time()) if now is None else now, merge_base, numstat)
            for s_ in qa_scope._steps(e):
                s_["lines"].append(dict(line))
            facts[t], sel[t] = e, rows[t]
        except Exception as e:      # noqa: BLE001  one ticket's bad input never stops the others, and never a traceback
            lines.append(sl("NOT CHECKED: ticket %s: %s" % (str(t)[:40], str(e) if isinstance(e, (ValueError, qa_facts_make.NotChecked, qa_scope.NotChecked)) else type(e).__name__)))
    bad = len(lines)
    if not sel:
        return 2 if bad else 0, lines or ["nothing to submit"]
    try:
        # the need, read and by_eye facts are MADE by qa_feed (never the file's): a ticket whose need cannot be made, or that needs a read or a by-eye look with no gh facts file (gh_dir), is NOT CHECKED; without gh_dir no read is ever invented
        facts, nc_x, refused, notes = qa_feed.feed_all(sel, {t: {"stage": 3} for t in sel}, facts, gh_dir or os.path.join(os.path.abspath(runs), ".no-gh-facts"), numstat, qa_tick.json_load, merge_base)
        if apply:
            code, rep, extra = qa_tick.apply_run(kvl, sel, facts, state, int(time.time()) if now is None else now, failed=nc_x, refused_x=refused, notes=notes)
        else:
            code, rep, extra = qa_tick.kv_run(sel, facts, False, failed=nc_x, refused_x=refused, notes=notes)
    except (ValueError, kv_ledger.NotChecked, qa_tick.qa_tick.DriverError) as e:
        return 2, lines + [sl("NOT CHECKED: %s" % e)]
    if rep is not None:
        lines.append(sl(rep["line"]))
        lines += [sl("REFUSED: %s" % x) for x in rep.get("refused", [])]
        lines += [sl("NOT CHECKED: %s" % (x if isinstance(x, str) else "ticket %s: %s %s" % (x.get("ticket"), x.get("step"), x.get("why")))) for x in rep.get("not_checked", [])]
        lines += [sl("wrote: ticket %s verdict %s moved to %s" % (w["ticket"], w["verdict"], w["moved_to"])) for w in rep.get("writes", [])]
    lines += [sl(x) for x in extra]
    return (2 if bad else code), lines


def _main_runs(a, ts, numstat, merge_base, changed):
    """--kv with --runs (row 2223): dry by default (the plan, nothing written); --apply needs --state-dir DIR with 3 clean dry runs in DIR/qa_submit-runs.jsonl and no DIR/qa_submit.stop, and writes only through run_kv_runs. -> exit code."""
    import qa_facts_make
    import qa_tick
    import fcntl
    from exit_tick_run import append_log, clean_dry_runs, open_regular
    err = lambda x: print(exit_tick.safe_line(x), file=sys.stderr)      # noqa: E731
    sd = a.state_dir
    if not (a.bodies and a.repo and sd and os.path.isdir(sd)):
        err("NOT CHECKED: --runs needs --bodies FILE, --repo DIR and an existing --state-dir DIR, nothing done")
        return 2
    mode = "apply" if a.apply else "dry"
    stop, log_p = os.path.join(sd, "qa_submit.stop"), os.path.join(sd, "qa_submit-runs.jsonl")
    state_p, lock_p = os.path.join(sd, "qa-submit-state.json"), os.path.join(sd, "qa_submit.lock")
    if os.path.lexists(stop):
        err("REFUSED: %s is present (a stop file), nothing done" % stop)
        return 2
    for p in (log_p, state_p, lock_p):
        try:
            bad = not stat.S_ISREG(os.lstat(p).st_mode)
        except FileNotFoundError:
            continue
        except OSError:
            bad = True
        if bad:
            err("REFUSED: %s is a link, a folder or not a regular file, nothing done" % p)
            return 2
    if a.apply and not clean_dry_runs(log_p, skip_applied=True):
        err("REFUSED: --apply needs 3 clean dry runs in a row in %s" % log_p)
        return 2
    try:
        bodies = qa_facts_make._load_object(a.bodies, "bodies")
        state = qa_tick._read_state(state_p) if a.apply else None
    except (qa_facts_make.NotChecked, OSError, ValueError) as e:
        err("NOT CHECKED: %s, nothing written" % e)
        return 2
    lock_fd = open_regular(lock_p, os.O_RDWR | os.O_CREAT)
    if lock_fd is None:
        err("NOT CHECKED: the lock file cannot be opened, nothing done")
        return 2
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            err("qa_submit busy: another run holds the lock, nothing done")
            return 0
        kvl = kv_ledger.cli_open("qa-submit")
        if kvl is None:
            return 2
        try:
            code, lines = run_kv_runs(kvl, ts, a.apply, os.path.abspath(a.runs), bodies, os.path.abspath(a.repo), state, None, merge_base, numstat, changed, os.path.expanduser(a.gh_facts) if a.gh_facts else None)
        finally:
            kvl.close()
        if state is not None:
            try:
                qa_tick._write_state(state_p, state)
            except OSError as e:
                err("NOT CHECKED: state file not written: %s: the keys are %s" % (type(e).__name__, state["apply_done"]))
                code = 2
        for ln in lines:
            err(ln)
        if not append_log(log_p, {"ts": time.strftime("%Y-%m-%d %H:%M"), "job": "qa_submit", "mode": mode, "rc": code}):
            err("NOT CHECKED: run log %s not written" % log_p)
            code = 2
        return code
    finally:
        os.close(lock_fd)


def main(argv=None, numstat=None, merge_base=None, changed=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("order", nargs="?")
    ap.add_argument("--db")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--ticket-facts", help="json {ticket, row, facts}: the ticket's need is made from it (qa_feed.need_of); required without --kv")
    ap.add_argument("--kv", action="store_true", help="the ledger is the KV: prints NOT CHECKED per ticket (no events there), exit 2, reads and writes nothing")
    ap.add_argument("--ticket", help="with --kv: ticket id(s), comma separated")
    ap.add_argument("--runs", help="with --kv (row 2223): the QA run folder; the verdict of each stage-3 ticket is made from RUNS/<pr>-<head8>/ and, with --apply, written only through qa_record (the one writer). Needs --bodies, --repo, --state-dir")
    ap.add_argument("--bodies", help="with --runs: json {ticket: ticket body text}")
    ap.add_argument("--repo", help="with --runs: the checkout that has the heads and origin/main")
    ap.add_argument("--gh-facts", help="with --runs: the folder of tools/gh_facts_collect.py (the read and by-eye facts, qa_feed); without it a ticket that needs a read or a by-eye look is NOT CHECKED")
    ap.add_argument("--state-dir", help="with --runs: the folder of the run log (3 clean dry runs before --apply), the stop file, the lock and the state")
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
        if a.runs:
            return _main_runs(a, ts, numstat, merge_base, changed)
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
