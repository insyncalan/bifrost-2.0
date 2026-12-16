#!/usr/bin/env python3
"""build_progress_tick (G11 V1 gap): the caller of engine/bifrost/build_progress.py. It reads the tickets at stage 2 from the KV, the named-test results from a FILE
(as exit_tick reads its inputs; no test is run here), hands each ticket to build_progress.step and prints ONE line per ticket.

    python3 tools/build_progress_tick.py --results FILE [--apply --db LEDGER --switch FILE]

--results: {"<ticket>": {"named": ["tests/<file>.py::<name>", ...], "results": {"<test>": "pass"|...}, "hour": int, "history": [int, ...]}}.
hour = whole hours since the branch cut (or the QA fail); history = the counts logged in this window, oldest first. Who produces this file is NOT CHECKED (another row).
Stage 2 = bifrost.kv_ledger.engine_view(row)[0] == 2 (no second rule here). The KV is only READ (kv_ledger.open_live, tower python).
A ticket with no entry in the file, a results map that is not a map, or a bad hour or history is NOT CHECKED, never "no movement". A results file that cannot be read makes every stage 2 ticket NOT CHECKED.
The file must be a regular file (exit_tick.open_regular: lstat, O_NONBLOCK|O_NOFOLLOW, fstat), at most exit_tick.MAX_INPUT bytes; every printed line is escaped (exit_tick.safe_line). Never a traceback.
Row 2314: `--kv --apply --switch FILE --bundle-dir DIR` (no --db) writes BUILD_STOPPED to the KV ledger ONLY: the one existing guarded path back_move.run_kv moves the stage 2 row to 1 and carries the key <t>:BUILD_STOPPED:<since> in the row (Dum-E, no new write path); one write per stopped row, the once-record makes a rerun write nothing, and no sqlite event and no red order are made (add --db for those, as before). Without --apply, --kv is dry; with --apply and no switch file it is REFUSED (exit 2, nothing written).
Row 2328: the default write handle of --kv --apply is kv_ledger.open_live with a Dum-E stage_sender (open_kv_for_write, requester tower, op ledger.correct), so the BUILD_STOPPED move 2 -> 1 leaves the tick as ONE queue request; the tower client not loadable = NOT CHECKED, exit 2, before the bundle. An injected kv_open is used as before.
Dry is the default: nothing is written; a ticket the step says to stop gets a `would write` line. --apply alone is REFUSED (exit 2): no writer is named.
--apply --db LEDGER --switch FILE (row NEW-N3b) writes BUILD_STOPPED for each stage 2 ticket whose step is "stop", through bifrost.red_marker.send_back (red and its BOARD_SET order at hour 5 only),
with ts = the entry's `since` (the window start, a whole number: never the wall clock), so a second run is a duplicate and writes nothing. It is REFUSED unless the switch is a regular file a person made
(exit_tick.open_regular: never blocks, no symlink). The cron line never carries --apply.
Row 2136b: with --bundle-dir DIR a stop then (1) reads the KV row ONCE, before the event is written (engine stage must be exactly 2, else NOT CHECKED, nothing written; that read's revision is the pin); (2) runs gate_fail_orders.plan_bundle's `git bundle create -- DIR/build-stop-<t>-<since>.bundle <branch>` (DIR made absolute)
(the entry's `branch`; absent or junk = NOT CHECKED); (3) only when that exited 0, back_move.run_kv(kvl, t, "1", apply=True, event_id="<t>:BUILD_STOPPED:<since>") (given the first read, so its if_rev is that revision) moves the row 2 -> 1 (guarded path, no direct KV write). The once-key <t>:BUILD_STOPPED:<since> is the file
DIR/build-stop-<t>-<since>.done, made after (2) and (3) both succeeded (O_CREAT|O_EXCL|O_NOFOLLOW; anything of any type already at that path, a folder or a link even dangling, is NOT CHECKED and never rewritten): a rerun is "already written", a failed bundle or move may be retried. Row 2155: the order is bundle, KV move, THEN the sqlite event, then the once-record: a KV that refuses the move (the row turned stage 3 after the read) leaves sqlite and the outbox untouched. Two stores cannot share one transaction: a ledger failure AFTER the move is a NOT CHECKED line (exit 2, KV at 1, sqlite at 2, the install doc says what to do).
A stage that is not 2 at the check while the ledger already holds BUILD_STOPPED for the ticket (a split the old order made) prints one line `SPLIT: sqlite stage 1, KV stage <s>, ticket <t>` and a NOT CHECKED line naming the install doc; nothing is written. --apply needs a usable --bundle-dir: made with os.makedirs(exist_ok) when missing, then it must be a folder with os.access W_OK|X_OK, else REFUSED exit 2 and nothing is written (only a failure of the bundle or the move itself: the bundle dir, the branch and the KV stage 2 are all checked BEFORE the event is written, so a misconfigured run or a stage 3 row writes nothing). Dry prints `would bundle:` and `would move:` lines. Not checked: that run_kv is the Dum-E identity, the live KV, a real bundle on a live branch.
An entry that stops needs `since` (a whole number of seconds, 0 to 4102444800); without it the ticket is NOT CHECKED and stops nothing.
Row 2195 AP3: a `since` after the clock, or a stop hour above the whole hours since `since` plus one, is also NOT CHECKED and stops nothing.
Output, one result line per ticket (a stop adds its would write / written / already written line), then one summary line:
    ticket <t> movement count <n> last <m>          the count rose
    ticket <t> no movement count <n> last <m>       the count did not rise (at the stop hour the step says stop)
    would write: ticket <t> BUILD_STOPPED hour <h>  dry, the step says stop
    written: ticket <t> BUILD_STOPPED hour <h>      --apply, the event is in the ledger
    already written: ticket <t> BUILD_STOPPED hour <h>   --apply, the same stop was written before: nothing new
    build_progress_tick writer=ledger-event         --apply, before the ticket lines
    ticket <t> baseline count <n>                   hour 0 or no history: the first count
    ticket <t> already done count <n>               hour 0 and every named test passes
    ticket <t> NOT CHECKED: <why>
    build-progress tickets=<n> not_checked=<n>
Exit 0 = every ticket checked (or none at stage 2), 2 = anything NOT CHECKED, a bad argument or REFUSED.
Row 2342: `--runlog FILE` names the run log, one json line {ts, mode, rc} per run (mode dry or apply; ts as exit_tick_run, Dubai minute). `--kv --apply` is REFUSED (exit 2, nothing written) without --runlog, or unless the last 3 lines are dry runs
with rc 0, each younger than exit_tick_run.MAX_AGE_MINUTES (exit_tick_run.clean_dry_runs, no second copy; a successful apply line does not close the gate). A run with --runlog also prints one line `build_progress <ticket> step=<step>` per stage 2 row (a run without it prints the old lines only).
LIMIT: not run against the live KV, GitHub, Dum-E or the tower crontab (NOT CHECKED)."""
import argparse
import datetime
import os
import sqlite3
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (the one copy of open_regular, safe_line and _load)
import exit_tick_run  # noqa: E402  (row 2342: the one copy of the 3-clean-dry-runs rule, its 30 minutes and the run log writer)
from exit_tick import safe_line  # noqa: E402
from bifrost import back_move, db, gate_fail_orders, kv_ledger, ledger, red_marker, sweep_readers  # noqa: E402

WRITER = None          # no callable writer: --apply alone writes nothing; the named writers are --db (ledger-event) and --kv (the KV through back_move.run_kv)
STAGE = 2
KV_USER = "build-progress"
REQUESTER = "tower"      # row 2328: the Dum-E requester of the stage change (it must be on the queue's allow list for ledger.correct; dume_queue.TEAM holds it)
DUME_REPO = "plan"      # the word of the ledger repo (engine/tower/dume_client.py maps it to the plan repo); a ledger op's target is the row
DUME_DONE = ("done", "noop")
REFUSED_APPLY = "REFUSED: --apply writes nothing: no writer is named"
REFUSED_SWITCH = "REFUSED: --apply needs the stop switch file (a person makes it): %s"
REFUSED_RUNLOG = "REFUSED: --kv --apply needs --runlog FILE (the run log of this tool), NOT CHECKED, nothing written"
REFUSED_CLEAN = "REFUSED: --kv --apply needs 3 clean dry runs in a row in the run log, each younger than %d minutes (NOT CHECKED, nothing written)"
STEP_LINE = "build_progress %s step=%s"
REFUSED_BUNDLE = "REFUSED: --apply needs --bundle-dir, a folder that exists or can be made and that is writable and enterable (NOT CHECKED, nothing written)"
WRITER_NAME = "ledger-event"
KV_WRITER_NAME = "kv-ledger"
MAX_SINCE = 4102444800      # year 2100: a larger time is not a time
MAX_HOUR = 100000           # a stop at a larger hour is not a build hour
MAX_RESULTS_AGE = 24 * 3600    # row 2195: a results file whose own `written_at` is older than this (seconds) is NOT CHECKED for every ticket; no `written_at` = input age NOT CHECKED (LIMIT), never the file time
SUMMARY = "build-progress tickets=%s not_checked=%s"
SPLIT = "SPLIT: sqlite stage 1, KV stage %s, ticket %s"
SPLIT_DOC = "docs/build-progress-install.md, section The SPLIT line"
BUNDLE_TIMEOUT = 120
CHECKOUT = os.path.abspath(os.path.join(HERE, ".."))


def run_bundle(argv, repo=None):
    """I/O. runs the `git bundle create` argv in the checkout -> its exit code; a missing git, a timeout or any OS error is 1 (never raises)."""
    try:
        return subprocess.run(argv, cwd=repo or CHECKOUT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=BUNDLE_TIMEOUT).returncode
    except (OSError, subprocess.SubprocessError):
        return 1


def once_path(bundle_dir, t, since):
    """PURE. the once-record of the stop <t>:BUILD_STOPPED:<since>: a file next to the bundle, made only after the bundle AND the KV move both went through."""
    return os.path.join(bundle_dir, "build-stop-%s-%s.done" % (t, since))


def plan_stop(t, ent, since, bundle_dir):
    """PURE. -> the gate_fail_orders.plan_bundle plan {path, argv} of one stop. Raises ValueError (the caller says NOT CHECKED) for an absent or unreadable branch or no bundle dir."""
    if not bundle_dir:
        raise ValueError("a stop needs --bundle-dir, the folder of the bundle")
    branch = ent.get("branch")
    if not isinstance(branch, str) or not branch:
        raise ValueError("a stop needs `branch`, the row branch to bundle")
    try:
        plan = gate_fail_orders.plan_bundle({"type": "BUILD_STOPPED", "ticket": t}, bundle_dir, branch, since)
    except ValueError:
        raise ValueError("the branch %r cannot be bundled (not a branch name)" % branch[:60])
    path = os.path.abspath(plan["path"])      # absolute: the bundle runs in the checkout, and a path can then never start with '-'
    return {"path": path, "argv": ["git", "bundle", "create", "--", path, branch]}


class PinnedRev:
    """I/O wrapper. the KV row read ONCE (before the event is written): get() answers that first read (row, revision), so back_move.run_kv decides on it and passes its revision as if_rev
    to move(); another writer in between makes the move NotChecked, nothing written. (back_move.run_kv has no if_rev parameter of its own: it takes the revision of the read it is given.)"""
    def __init__(self, kv, first):
        self.kv, self.first = kv, first

    def get(self, t):
        return self.first

    def __getattr__(self, name):
        return getattr(self.kv, name)


def kv_stage(kv, t):
    """I/O. -> (engine stage of the KV row, the whole read (row, revision) or None); a row that cannot be read as stage 2 is the caller's NOT CHECKED."""
    got = kv.get(t)
    return kv_ledger.row_engine_stage(got[0] if got else None, t)[0], got


def move_row(t, plan, pinned, runner, bundle_dir, since, out, repo=None, write_event=None):
    """I/O, apply only. The KV row must be at engine stage 2 exactly (checked BEFORE anything runs); then the bundle runs; ONLY when it exited 0 the row moves 2 -> 1 through back_move.run_kv (the guarded path, never a direct write).
    Row 2155: write_event (when given) runs only AFTER the move is confirmed and before the once-record: a move the KV refuses (the row turned stage 3 after the read) leaves sqlite untouched, so no split is made.
    -> True when the row moved. Raises ValueError (the caller says NOT CHECKED) for anything else; nothing is recorded then, so a rerun retries."""
    try:
        os.makedirs(bundle_dir, exist_ok=True)
    except OSError as e:
        raise ValueError("the bundle folder cannot be made (%s)" % type(e).__name__)
    rc = runner(plan["argv"]) if runner else run_bundle(plan["argv"], repo)
    if rc != 0:
        raise ValueError("the bundle failed (exit %s): the row is not moved" % rc)
    out("bundled: ticket %s %s" % (t, plan["path"]))
    code, lines = back_move.run_kv(pinned, t, "1", apply=True, event_id="%s:BUILD_STOPPED:%s" % (t, since))
    if code != 0:
        raise ValueError("the KV move did not happen, the bundle is at %s: %s" % (plan["path"], " | ".join(str(x) for x in lines)))
    for ln in lines:
        out(ln)
    if write_event is not None:
        write_event()
    try:
        fd = os.open(once_path(bundle_dir, t, since), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)      # never through a link, never over anything that exists
        try:
            os.write(fd, ("%s:BUILD_STOPPED:%s\n" % (t, since)).encode())
        finally:
            os.close(fd)
    except OSError as e:
        raise ValueError("the row moved and the bundle is at %s, but the once-record cannot be written (%s)" % (plan["path"], type(e).__name__))
    return True


REFUSAL_CHARS = 200


def refusal_text(res):
    """PURE. Row 2354: the client's own words for a refusal: the first non-empty string of detail.error, detail.reason, error; escaped (safe_line), then cut to REFUSAL_CHARS. '' when there is none."""
    det = res.get("detail") if isinstance(res, dict) else None
    det = det if isinstance(det, dict) else {}
    for v in (det.get("error"), det.get("reason"), res.get("error") if isinstance(res, dict) else None):
        if isinstance(v, str) and v.strip():
            return safe_line(v)[:REFUSAL_CHARS]
    return ""


def dume_stage_sender(send, requester=REQUESTER, wait=90):
    """Row 2328. -> the stage_sender of kv_ledger.KVLedger: stage_sender(op, row, payload, key, by, reason) = ONE send of the tower Dum-E client, send(op, repo, target, payload, requester, key, reason, wait)
    (the call dume_queue.py accepts for ledger.correct: payload.stage, a reason, an allowed requester; the key and if_rev are the ones the move read). Only done or noop is a stage change; anything else
    (queued, failed, conflict, no answer) is NOT CHECKED (row 2354: error or queued with a client text keeps that text; no answer or no text is QueueUnreachable) and nothing is recorded, so a rerun sends the same key again."""
    def stage_sender(op, row, payload, key, by, reason):
        res = send(op, DUME_REPO, str(row), payload, requester, key, reason, wait=wait)
        status = res.get("status") if isinstance(res, dict) else None
        if status in DUME_DONE:
            return res
        if status in ("queued", "error"):
            text = refusal_text(res)
            if text:      # row 2354: the client said why; keep it (nothing was recorded)
                raise kv_ledger.NotChecked("NOT CHECKED: Dum-E answered %s for the stage change of ticket %s: %s, nothing recorded" % (status, row, text))
        if status in (None, "queued", "error"):
            raise kv_ledger.QueueUnreachable()
        raise kv_ledger.NotChecked("NOT CHECKED: Dum-E answered %s for the stage change of ticket %s, nothing recorded" % (str(status)[:30], row))
    return stage_sender


def open_kv_for_write():
    """Row 2328: the default write handle of --kv --apply = kv_ledger.open_live with the Dum-E stage_sender. The tower client is the one ready_fix_tick loads (engine/tower/dume_client.send);
    when it cannot be loaded this raises kv_ledger.NotChecked BEFORE the bundle, the move or any record (exit 2). The read-only reader (live_reader) is not changed."""
    import ready_fix_tick      # one loader of the tower client, no second copy
    send = ready_fix_tick.load_dume()
    return kv_ledger.open_live(by=KV_USER, stage_sender=dume_stage_sender(send))


def live_reader():
    """-> (rows {ticket: row dict}, [NOT CHECKED lines of the keys that could not be read]). Raises kv_ledger.NotChecked."""
    kvl = kv_ledger.open_live(by=KV_USER)
    try:
        return kvl.rows(), kvl.failed_lines()
    finally:
        kvl.close()


def stage_2(rows, nc=None):
    """PURE. rows {ticket: KV row} -> the tickets at stage 2, by number (a key that is not a plain number or a row that is not a dict is no ticket).
    A row engine_view refuses (an old-numbered row, row 1878 step 6b) is skipped, never stops the tick: one 'NOT CHECKED: ticket T: <why>' line is appended to the list nc (when given) for it."""
    got = []
    for t, r in rows.items():
        if not isinstance(r, dict):
            continue
        plain = isinstance(t, str) and t.isascii() and t.isdigit()
        try:
            if kv_ledger.engine_view(r)[0] == STAGE:
                if plain:
                    got.append(t)
                elif nc is not None:      # row 2195: a stage 2 row under a key that is not a plain number is NOT CHECKED, never skipped without a word
                    nc.append("NOT CHECKED: ticket %s: the key is not a plain ticket number" % str(t)[:60])
        except kv_ledger.NotChecked as e:
            if nc is not None:
                nc.append("NOT CHECKED: ticket %s: %s" % (t, e))
    return sorted(got, key=int)


def decide(ent):
    """PURE. one results entry -> the build_progress.step result. Raises ValueError (the caller says NOT CHECKED). The judging is sweep_readers.build_progress_of (shared with the sweep)."""
    return sweep_readers.build_progress_of(ent)


def judge(ent):
    """PURE. one results entry -> the line text after 'ticket <t> '. Raises ValueError (the caller says NOT CHECKED)."""
    got = decide(ent)
    if got["action"] == "already_done":
        return "already done count %d" % got["count"]
    if got["action"] == "baseline":
        return "baseline count %d" % got["count"]
    return "%s count %d last %d" % ("movement" if got["moved"] else "no movement", got["count"], got["last"])


def window_start(ent):
    """PURE. the entry's `since`: a whole number of seconds, not a bool, 0 to MAX_SINCE. Raises ValueError."""
    since = ent.get("since")
    if not isinstance(since, int) or isinstance(since, bool) or not 0 <= since <= MAX_SINCE:
        raise ValueError("a stop needs `since`, the window start as whole seconds")
    return since


def switch_ok(path):
    """True when the switch is a regular file (never blocks, never through a symlink)."""
    try:
        fd = exit_tick.open_regular(path, os.O_RDONLY)
    except OSError:
        return False
    try:
        return os.fstat(fd).st_size > 0      # an empty file is no switch a person made
    finally:
        os.close(fd)


def has_stop_event(con, t, since):
    """I/O (read only). True when the ledger holds the BUILD_STOPPED event of THIS stop: ticket t and ts = since (an earlier stop of the same ticket at another since is not this one)."""
    return con.execute("SELECT 1 FROM event_log WHERE ticket = ? AND kind = 'BUILD_STOPPED' AND ts = ? LIMIT 1", (str(t), since)).fetchone() is not None


def ledger_refusal(con, t):
    """I/O (read only). -> the reason the ledger engine would refuse BUILD_STOPPED for ticket t now (it knows no such ticket, or the state does not take it), or None."""
    got = ledger.decide(ledger.load_state(con, str(t)), {"type": "BUILD_STOPPED", "result": "fail"})
    return None if got["ok"] else str(got["refused"])


def once_state(path):
    """I/O (lstat, never follows a link). -> None (nothing at that path), "done" (a regular file) or "other" (a folder, a symlink even dangling, anything else: NOT CHECKED, never rewritten, never counted as not done)."""
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return None
    except OSError:
        return "other"
    return "done" if stat.S_ISREG(mode) else "other"


def bundle_dir_usable(path):
    """I/O. makes the folder when it is missing (os.makedirs exist_ok) and -> True only when it is then a folder (a link to one counts) this process can write and enter (os.access W_OK|X_OK)."""
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return False
    return os.path.isdir(path) and os.access(path, os.W_OK | os.X_OK)


def main(argv=None, reader=None, out=print, clock=time.time, runner=None, kv_open=None):
    """a crash that is not one of the named cases is NOT CHECKED, exit 2: never a traceback; every printed line is escaped"""
    raw, out = out, (lambda x: raw(safe_line(x)))
    ctx = {}
    try:
        rc = _main(argv, reader, out, clock, runner, kv_open, ctx)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: build_progress_tick crashed (%s), nothing more done" % type(e).__name__)
        out(SUMMARY % ("-", "-"))
        rc = 2
    if ctx.get("refused_gate"):      # row 2350: the refused apply ran the DRY pass; the log line is a dry line with the dry pass's own rc (so a clean one fills the gate), the exit stays 2
        log_run(argv, out, clock, rc, mode="dry")      # a log line that cannot be written prints its own NOT CHECKED line
        return 2
    return log_run(argv, out, clock, rc)


def log_run(argv, out, clock, rc, mode=None):
    """row 2342: one json line {ts, mode, rc} per run, dry or apply, in the file --runlog names (exit_tick_run.append_log). No --runlog or a bad argument line = nothing to log. A line that cannot be written is NOT CHECKED (rc 2)."""
    a = _parse_runlog(argv)
    if not a:
        return rc
    path, apply_ = a
    entry = {"ts": datetime.datetime.fromtimestamp(clock(), exit_tick_run.DUBAI).strftime(exit_tick_run.TS_FORMAT), "mode": mode or ("apply" if apply_ else "dry"), "rc": rc}
    if not exit_tick_run.append_log(path, entry):
        out("NOT CHECKED: run log %s not written" % os.path.basename(path))
        return 2
    return rc


def _parse_runlog(argv):
    """-> (runlog path, apply flag) or None (no --runlog, or an argument line that does not parse)"""
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--runlog")
    p.add_argument("--apply", action="store_true")
    try:
        a, _ = p.parse_known_args(argv)
    except SystemExit:
        return None
    return (a.runlog, a.apply) if a.runlog and "\0" not in a.runlog else None


def _main(argv, reader, out, clock, runner=None, kv_open=None, ctx=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--db", help="the ledger file the BUILD_STOPPED is written to (with --apply and --switch)")
    ap.add_argument("--kv", action="store_true", help="row 2314: with --apply and --switch, write BUILD_STOPPED to the KV ledger (back_move.run_kv, Dum-E path); no --db needed")
    ap.add_argument("--bundle-dir", help="the folder of the git bundle of a stopped row (build-stop-<t>-<since>.bundle); a stop is NOT CHECKED without it")
    ap.add_argument("--repo", default=None, help="the checkout the bundle is made in (default: this checkout)")
    ap.add_argument("--runlog", help="row 2342: the run log (json lines {ts, mode, rc}); --kv --apply is REFUSED unless its last 3 lines are clean dry runs")
    ap.add_argument("--switch", help="the stop switch: a regular file a person makes; --apply is REFUSED without it")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.apply and not callable(WRITER) and not a.db and not a.kv:
        out(REFUSED_APPLY)
        out(SUMMARY % ("-", "-"))
        return 2
    if a.apply and not (a.switch and switch_ok(a.switch)):
        out(REFUSED_SWITCH % (a.switch or "(none)"))
        out(SUMMARY % ("-", "-"))
        return 2
    if a.apply and a.kv:      # row 2342: the same gate exit_tick_run has, the one rule (clean_dry_runs), before anything is made or written
        if not a.runlog:
            out(REFUSED_RUNLOG)
            out(SUMMARY % ("-", "-"))
            return 2
        now = datetime.datetime.fromtimestamp(clock(), exit_tick_run.DUBAI)
        if not exit_tick_run.clean_dry_runs(a.runlog, skip_applied=True, now=now, max_age=exit_tick_run.MAX_AGE_MINUTES):
            out(REFUSED_CLEAN % exit_tick_run.MAX_AGE_MINUTES)
            if ctx is None:
                out(SUMMARY % ("-", "-"))
                return 2
            ctx["refused_gate"] = True      # row 2350: ONLY this refusal runs the DRY pass (apply off, nothing written) and logs it as a dry line; the exit stays 2
            a.apply = False
    if a.bundle_dir and "\0" not in a.bundle_dir:
        a.bundle_dir = os.path.abspath(a.bundle_dir)
    if a.apply and (not a.bundle_dir or "\0" in a.bundle_dir or not bundle_dir_usable(a.bundle_dir)):
        out(REFUSED_BUNDLE)      # before anything is written: a stop that cannot be bundled and moved must not change the ledger
        out(SUMMARY % ("-", "-"))
        return 2
    try:
        got = (reader or live_reader)()
        if not (isinstance(got, (tuple, list)) and len(got) == 2 and isinstance(got[0], dict) and isinstance(got[1], list)):
            raise ValueError("KV answered a wrong shape")
        tickets = stage_2(got[0], got[1])      # a row outside the numbering is a NOT CHECKED line in got[1] (printed below), not a stop
    except kv_ledger.NotChecked as e:
        out(str(e)[:300])
        out(SUMMARY % ("-", "-"))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: KV not read (%s)" % type(e).__name__)
        out(SUMMARY % ("-", "-"))
        return 2
    for n in got[1]:
        out(str(n)[:300])
    rc, results = (2 if got[1] else 0), None
    try:
        results = exit_tick._load(a.results)
        if not isinstance(results, dict):
            raise ValueError("the results file must hold a json object")
    except (OSError, ValueError, RecursionError) as e:
        why = "results file not read (%s: %s)" % (type(e).__name__, e)
    else:
        if "written_at" in results:      # row 2195 (PM ruling 15:30): only a timestamp INSIDE the file may judge its age; the file time (mtime) is never used
            w = results["written_at"]
            if not isinstance(w, int) or isinstance(w, bool) or w <= 0 or w > clock() or clock() - w > MAX_RESULTS_AGE:
                why, results = "the results file's written_at is not a past whole number of seconds within %d hours: input age NOT CHECKED" % (MAX_RESULTS_AGE // 3600), None
        # LIMIT (named in the PR body): a results file with no written_at has an input age that is NOT CHECKED; it is decided on as before, never judged by its file time
    bad, con, kv = 0, None, None
    try:
        if a.apply and a.db and tickets:
            try:
                con = db.migrate(db.connect(a.db))
            except (sqlite3.Error, OSError) as e:
                out("NOT CHECKED: the ledger was not opened (%s)" % type(e).__name__)
                out(SUMMARY % (len(tickets), len(tickets)))
                return 2
            out("build_progress_tick writer=" + WRITER_NAME)
        elif a.apply and a.kv and tickets:
            out("build_progress_tick writer=" + KV_WRITER_NAME)
        for t in tickets:
            try:
                if results is None:
                    if a.runlog:
                        out(STEP_LINE % (t, "NOT CHECKED"))
                    raise ValueError(why)
                ent = results.get(t)
                if a.runlog:      # row 2342: with a run log, one line per stage 2 row, so the sweep log shows every one (a run without --runlog prints the old lines only)
                    try:
                        out(STEP_LINE % (t, decide(ent)["action"]))
                    except (ValueError, TypeError, KeyError, AttributeError):
                        out(STEP_LINE % (t, "NOT CHECKED"))
                out("ticket %s %s" % (t, judge(ent)))
                got = decide(ent)
                if got["action"] != "stop":
                    continue
                since = window_start(ent)
                if ent["hour"] > MAX_HOUR:
                    raise ValueError("a stop needs a build hour of at most %d" % MAX_HOUR)
                now = clock()      # row 2195 AP3: a stop whose `since` is in the future, or whose hour is more than the whole hours since `since` plus one, is NOT CHECKED (nothing written)
                if since > now:
                    raise ValueError("a stop needs a `since` that is not in the future (since %d, now %d)" % (since, now))
                if ent["hour"] * 3600 > now - since + 3600:
                    raise ValueError("a stop needs a build hour within the time since `since` (hour %d, %d seconds since)" % (ent["hour"], now - since))
                tag = "ticket %s BUILD_STOPPED hour %s" % (t, ent["hour"])
                if not a.apply:
                    out("would write: " + tag)
                    try:
                        plan = plan_stop(t, ent, since, a.bundle_dir)
                    except ValueError as e:
                        bad += 1
                        out("ticket %s NOT CHECKED: %s" % (t, e))
                        continue
                    out("would bundle: ticket %s %s" % (t, plan["path"]))
                    out("would move: ticket %s KV stage 2 -> 1 (back_move.run_kv, guarded)" % t)
                    continue
                once = once_state(once_path(a.bundle_dir, t, since))
                if once == "other":
                    raise ValueError("the once-record path holds something that is not a plain file (folder or link): nothing written, nothing bundled, nothing moved")
                if once == "done":
                    out("already written: " + tag)      # the once-key <t>:BUILD_STOPPED:<since> is recorded: nothing written, no second bundle, no second move
                    continue
                plan = plan_stop(t, ent, since, a.bundle_dir)      # every refusal comes BEFORE the ledger write
                if kv is None:
                    kv = (kv_open or open_kv_for_write)()
                stage, first = kv_stage(kv, t)      # the ONE read the move is pinned to, taken before the event is written
                if stage != STAGE:
                    if con is not None and isinstance(stage, int) and stage > STAGE and has_stop_event(con, t, since):      # row 2155: sqlite already holds BUILD_STOPPED (the old order wrote it before the move): a split, named, never repaired here
                        out(SPLIT % (stage, t))
                        raise ValueError("the KV row is at engine stage %r, not %d and sqlite is at stage 1: a SPLIT, nothing written, nothing bundled, nothing moved (what to do: %s)" % (stage, STAGE, SPLIT_DOC))
                    raise ValueError("the KV row is at engine stage %r, not %d: nothing written, nothing bundled, nothing moved" % (stage, STAGE))

                if con is not None and not has_stop_event(con, t, since):      # row 2155: a refusal the ledger is sure to give is found BEFORE the bundle and the move (the KV must not move for a ticket the ledger cannot stop)
                    refused = ledger_refusal(con, t)
                    if refused:
                        bad += 1
                        out("NOT CHECKED: ticket %s: the ledger refused BUILD_STOPPED (%s)" % (t, refused))
                        continue

                def write_event():
                    """row 2155: the event follows the confirmed KV move; the KV row is then at stage 1, so a ledger failure here is named, never silent"""
                    try:
                        res = red_marker.send_back(con, t, ent["hour"], got, since, int(clock()))
                    except sqlite3.Error as e:
                        raise ValueError("the KV row moved to stage 1 and the bundle is made, but the BUILD_STOPPED event was not written (%s): sqlite stays at stage 2, see the install doc, nothing recorded" % type(e).__name__)
                    if res["status"] == "rejected":
                        raise ValueError("the KV row moved to stage 1 and the bundle is made, but the ledger refused BUILD_STOPPED (%s): sqlite stays at stage 2, see the install doc, nothing recorded" % res.get("reason"))
                    out(("already written: " if res["status"] == "duplicate" else "written: ") + tag)
                if con is None:      # row 2314: --kv without --db: the guarded KV move is the whole write; no sqlite event, no red order
                    move_row(t, plan, PinnedRev(kv, first), runner, a.bundle_dir, since, out, a.repo, lambda: out("written: " + tag))
                    continue
                move_row(t, plan, PinnedRev(kv, first), runner, a.bundle_dir, since, out, a.repo, write_event)
            except (ValueError, TypeError, kv_ledger.NotChecked) as e:
                bad += 1
                out("ticket %s NOT CHECKED: %s" % (t, e))
            except sqlite3.Error as e:
                bad += 1
                out("ticket %s NOT CHECKED: the ledger failed (%s)" % (t, type(e).__name__))
    finally:
        if con is not None:
            con.close()
        if kv is not None:
            try:
                kv.close()
            except Exception:      # noqa: BLE001
                pass
    out(SUMMARY % (len(tickets), bad))
    return 2 if bad or rc else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("build_progress_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
