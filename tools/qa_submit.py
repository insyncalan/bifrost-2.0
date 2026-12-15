#!/usr/bin/env python3
"""W5-5b-2: the Dum-E step that puts QA check results into the ledger and asks the ledger for the verdict.

Trigger: Dum-E runs it when a check ends on a ticket in QA: the CI run (Collector CI_RESULT, via qa_glue.ci_line), the QA Server run end (scope and test_honesty, via
qa_glue.server_line), the reader's APPROVE or CHANGES on the exact head, and the by-eye OK. Each trigger writes its line(s) into one order file:
  {"ticket": "T1", "need": {"test_honesty": true, "scope": true, "ci": true, "read": false, "by_eye": false},
   "lines": [{"check", "head", "result": pass|fail|not checked, "run_id", "finished_at"}, ...]}
One line is one ledger submit (QA_CHECK_RESULT, role Dum-E, source_id <check>:<head8>:<run_id>, so the same run is never counted twice). Then it reads the ledger's own
results of the ticket on its current head and, when every required check passed, submits QA_PASSED; when a required one failed, QA_FAILED. Nothing is made while one is owed.

  python3 tools/qa_submit.py --kv (--ticket T[,T] | order.json) [--runs RUNS ... --apply]     (row 2336: the SQLite path, --db, is RETIRED: refused with one named line, exit 2)
  --ticket-facts FILE (row 2043, BIF-08): {"ticket": "T1", "row": <KV row>, "facts": <qa_tick facts of the ticket>}. The need of the TICKET is made from it by qa_feed.need_of (the same source as the QA tick) and the order's need must be
  EXACTLY that need (the five checks, nothing lowered, nothing raised, no other key): any difference, or no readable ticket need, is one 'not checked:' line, exit 2, nothing written. Without --ticket-facts the CLI refuses.
  --kv: the KV row holds no events, so it prints NOT CHECKED per ticket, exit 2, reads and writes nothing.
Exit: 0 done (verdict or none), 1 a line was refused, 2 not checked: the order or the ledger could not be read, or the engine failed or another event came in (nothing half written: submit is one transaction)."""
import argparse
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import exit_tick  # noqa: E402
from bifrost import kv_ledger, qa, qa_feed  # noqa: E402

ACTOR, ROLE, SOURCE = "dume", "Dum-E", "qa_submit"
DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written"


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
    if a.db is not None:
        print(DB_RETIRED, file=sys.stderr)
        return 2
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
    ap.error("--kv is required (row 2336: the SQLite path is retired, the live KV is the only store)")


if __name__ == "__main__":
    sys.exit(main())
