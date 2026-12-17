#!/usr/bin/env python3
"""W9-4e: ONE feed run (poll -> Collector -> envelope -> inbox -> ledger append), for cron once a minute. The paths are arguments:

    flock-protected:  python3 tools/feed_events.py --repo owner/name --db LEDGER --state-file FILE --lock-file FILE --run-log FILE [--requester poller]

It is the ledger's writer's job (Dum-E identity on the tower): nothing else writes the ledger. The plan issues closed by hand (ISSUE_CLOSED, ruling B) are appended to closed-by-hand.jsonl next to the run log (--closed-log to move it), once each. One run line is printed and ONE JSON line (the counters + ts) is appended to --run-log for the shadow day job.
A second run while the lock is held does nothing and says so (exit 0). Exit 0 ok/unchanged/skipped, 2 not checked (a failed read, an engine failure or a GAP, row 2237; the dry --db path too: it prints ONE named line, saves no state, and takes --reset-cursor with the same rules, the log line goes to --run-log). GAP: a saved last_id that has left the 300-event window is a NAMED stop on every path: `NOT CHECKED: events.list gap: last_id OLD is not in the last 300 events (newest seen NEW) ...`, rc 2, the state file and the KV untouched, nothing created, the same line every run. The cursor moves past it ONLY by one explicit run of `--kv --apply ... --reset-cursor REASON` (REASON 1 to 200 printable characters, else REFUSED rc 1): it moves last_id to the newest id seen, creates nothing, appends ONE json line {ts, old_id, new_id, reason} to --run-log (default STATE.log) and names the ids not seen (rc 2); a failed write of the state or the log keeps both as they were (rc 2). --reset-cursor with no gap, or with --kv without --apply (or with --events), is REFUSED rc 1 and changes nothing. --reset-cursor with the live switch (env or --live-flag) unset is NOT CHECKED rc 2 `... --reset-cursor did NOT run`, nothing polled. The reset writes the STATE first, then the LOG (a crash leaves a moved cursor and no log line, never a log line for a cursor that did not move; a failed log write puts the old state back); a FIFO, link or other non-regular file at a tmp name is refused, never waited on. The --db path looks at the ledger read-only first and never migrates: migrations not applied = NOT CHECKED rc 2, nothing written.
--kv --apply --state-file FILE (row 1918, live ticket intake): polls events.list (GET) with the state file, reads the title with ONE issue.get per NEW ticket, and creates the stage 0 KV row (stage, stage_numbering 2, title, src, by, ts; no owner) through the guarded write (mode create) ONLY, by feed-intake; a key that is there is `exists`, never touched; a failed read or write is NOT CHECKED for that ticket (the next is still done, exit 2, the poll state is kept so the event is read again); an events.list gap is NOT CHECKED. OPT-IN (row 1945): --apply creates rows ONLY when the env BIFROST_FEED_INTAKE_LIVE is exactly 1 (after strip); unset or any other text = dry: nothing polled, read or written, `intake: live switch not set, dry`, exit 0. No cron line with --apply is installed by anyone until this row is merged and the tower owner has set BIFROST_FEED_INTAKE_LIVE=1 on purpose. --max-creates N (default 20, below 1 is REFUSED, exit 1) caps the creates of one run: the rest are `deferred: ticket T` lines and the poll state is NOT advanced, so the next run reads them again. The stored title has control characters replaced by a space and is cut at 256 (NOT CHECKED note, the row is still created). The last line is `intake: created=N deferred=M not_checked=K`. KNOWN LIMIT (poison ticket): a ticket whose issue.get or write keeps failing keeps the poll state at the old last_id, so every run reads again from the same id and exits 2 until it is fixed; the tickets after it are still created (idempotent); a retry cap per ticket is a later row. Lock: STATE.lock (held = nothing done, exit 0). --apply with --events is not built (exit 2). --repo defaults to --plan-repo. Reads on a dry run: the events file and the KV rows (0 issue.get, 0 writes); it prints one `feed intake` shadow line (events, kinds, new, exists, not_checked, the first new ticket numbers).
--kv without --apply: the live KV (bucket ITEMS, kv_ledger.cli_open('feed-events'); tower python) instead of --db, DRY ONLY: --kv --events FILE (a json list of Collector events, made by the caller from GitHub: the tool never polls or calls GitHub) prints the plan it would make as guarded KV moves, one `plan:` line each, and writes nothing (no ledger, no state file, no lock, no run log, no closed log, no refresh). --kv with --db is REFUSED (exit 2); no readable --events is NOT CHECKED (exit 2). A failed-read key and a row with a stage outside 0..8 or a pair outside the rules are NOT CHECKED (exit 2). The move of an event is read from rules/transitions.json by the engine stage of the row (kv_ledger.row_engine_stage; sub_state rework = 4R): one target = a move (kv_ledger.plan_move), '=' or the same stage = no move, no matching row stage = outside the pipeline (feed.py: github_fact, no move), several targets = NOT CHECKED. The KV holds no event log: the event record itself is not written, a BODY_CHANGED is compared with the row's ready_hash (absent = NOT CHECKED), a TICKET_CREATED with no row is planned as a stage 0 create (row 1918; kv_plan without intake= keeps the old NOT CHECKED).
--kv --apply --live-flag FILE (row 2209, live intake with an explicit allow-list): the flag FILE is the live switch (a regular file, not empty; a missing file, a symlink, a directory or an empty file = dry: `intake: live flag not set, dry`, nothing polled, read or written; checked at EVERY run, so removing the file stops the writes at the next tick). Row 2261: the entry rule is ONE config value, --entry-config FILE (json, optional keys min_number and labels; min_number is REQUIRED, from the file or --floor N: no file and no --floor = NOT CHECKED, nothing polled, nothing written; ruling 08-12); no label and no floor is in code. A MERGED event of CODE_REPO goes to --merge-events FILE, the file merge_tick reads, and no KV row is moved here. Every new row is made ONLY by the Dum-E op ledger.create (requester feed-intake, key ledger-create-N) and read back; nothing is written in this process. `--kv --replay N1,N2,...` (row 2261): a one-off list of issue numbers, dry plan first (one line each: create, exists or refused; 0 sent), `--replay-apply --live-flag FILE` sends one ledger.create per `create` line; a closed issue is refused, a number with a row is `exists` and not sent. Anything else is skipped and named with its reason. A short page, a count that is not the page size, an unreadable source, or items with no readable event are NOT CHECKED (exit 2, nothing written). ONE `feed live events=N writes=W skipped=...` line per run. The legacy env switch of --apply is unchanged and is not read when --live-flag is given.
Row 2336 slice 7: the SQLite --db path (feed.run_once, the inbox, the ledger append) is retired: --db is REFUSED (one line, exit 2, nothing opened); the --db text above is history, only --kv remains.
LIMIT: the live KV path is NOT CHECKED here (no NATS access); the live ledger path, the requester's allow rule and a real events.list reply are NOT CHECKED here (tests use fakes)."""
import argparse
import datetime
import fcntl
import json
import math
import os
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKOUT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import feed, heartbeat, kv_intake, kv_ledger, poller  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
import poll_events  # noqa: E402
import exit_tick  # noqa: E402

DB_RETIRED = "REFUSED: --db is retired (row 2336): the SQLite ledger path is gone, use --kv; nothing opened, nothing written"


with open(os.path.join(HERE, "..", "rules", "transitions.json")) as _f:
    _RULES = json.load(_f)


def _read_json(path):
    """The parsed JSON of a regular file (read through exit_tick._load: a FIFO or a symlink is refused with OSError)."""
    return exit_tick._load(path)


def append_closed(path, rows, now):
    """Append the plan issues closed by hand that the list does not hold yet (by event_id): a re-read after a crash adds nothing. One JSON line each: ticket, actor, time, event_id, evidence, seen_ts."""
    have = set()
    if os.path.isfile(path):
        with open(path) as f:
            have = {json.loads(x).get("event_id") for x in f if x.strip()}
    new = [r for r in rows if r.get("event_id") not in have]
    if new:
        with open(path, "a") as f:
            for r in new:
                f.write(json.dumps(dict(r, seen_ts=now), sort_keys=True) + "\n")
    return len(new)


def dume_refresh(plan_repo, requester):
    """refresh(ticket, hash) -> True when the issue.get was queued or done. The key holds the hash: a new body hash is a new request, the same one is de-duplicated by the queue."""
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    import dume_client

    def refresh(ticket, h):
        res = dume_client.send("issue.get", plan_repo, str(ticket), {}, requester, poller.dume_key("refresh", plan_repo, ticket, h), "refresh ISSUEBODY", wait=0)
        return (res or {}).get("status") in ("queued", "done", "noop")
    return refresh


def _state_of(row, ticket):
    """PURE. The engine state text ('0'..'6' or '4R') of a KV row, None for no row; NotChecked for a stage or pair outside the rules."""
    st = kv_ledger.row_engine_stage(row, ticket)[0]
    if st is None:
        return None
    return "4R" if isinstance(row, dict) and row.get("sub_state") == "rework" else str(st)


def kv_plan(rows, events, intake=False, unread=(), plan_repo=kv_intake.PLAN_REPO):
    """PURE. The dry plan of the Collector `events` (list of dicts, in order) over rows = {ticket: KV row dict}. Nothing is written, `rows` is not changed (events of a ticket chain on a working copy).
    intake=True (row 1918): a TICKET_CREATED is read by kv_intake (a new ticket is planned as a create, a key that is there is `exists`, a bad event is NOT CHECKED); intake=False (default) keeps the old text "no create path". `unread` = keys whose read failed.
    -> {moves: [{ticket, event, frm, to, sub}], no_move, outside, body_same, body_ignored, trigger, fact, not_in_list, ticket_less, closed_by_hand, not_checked: [text], creates: [(ticket, event)], exists: [ticket], seen_new}."""
    out = dict(moves=[], no_move=0, outside=0, body_same=0, body_ignored={}, trigger={}, fact={}, not_in_list={}, ticket_less={}, closed_by_hand=[], not_checked=[], creates=[], exists=[], seen_new=set(), unread_hit=False)
    work = {str(t): r for t, r in rows.items()}
    for ev in events:
        name = ev.get("name") if isinstance(ev, dict) else None
        if not isinstance(name, str):
            out["not_checked"].append("NOT CHECKED: an event has no name: %r" % (ev,))
            continue
        if name == "ISSUE_CLOSED":
            out["closed_by_hand"].append({k: ev.get(k) for k in ("ticket", "actor", "time", "event_id", "evidence")})
        if intake and name == "TICKET_CREATED":
            kv_intake.intake_event(work, set(unread), ev, out, plan_repo)
            continue
        if name in feed.TRIGGERS:
            feed._bump(out["trigger"], name)
            continue
        if name not in feed.LIST and name not in feed.SUBMIT_FACTS:
            feed._bump(out["fact"] if name in feed.FACTS else out["not_in_list"], name)
            continue
        if ev.get("ticket") is None:
            feed._bump(out["ticket_less"], name)
            continue
        t = str(ev["ticket"])
        row = work.get(t)
        try:
            state = _state_of(row, t)
        except kv_ledger.NotChecked as x:
            out["not_checked"].append("NOT CHECKED: %s" % x)
            continue
        if name == "BODY_CHANGED":      # as feed.body_route: same hash = nothing; stage 1 BODY_CHANGED, 2-4 in flight (state stays), other stages ignored
            last = kv_ledger.field_of(row, "ready_hash")
            if last is None:
                out["not_checked"].append("NOT CHECKED: ticket %s: BODY_CHANGED cannot be compared, the KV row has no ready_hash" % t)
                continue
            if last == ev.get("body_hash"):
                out["body_same"] += 1
                continue
            if state not in ("1", "2", "3", "4", "4R"):
                feed._bump(out["body_ignored"], "stage_%s" % state)
                continue
            if state != "1":
                out["no_move"] += 1
                continue
        targets = {r["to"] for r in _RULES["rows"] if r["event"] == name and (state if state is not None else "none") in r["from"]}
        if not targets:
            out["outside"] += 1
            continue
        if len(targets) > 1:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s from stage %s has several targets %s, the event's result decides" % (t, name, state, sorted(targets)))
            continue
        to = targets.pop()
        if to == "=" or to == state:
            out["no_move"] += 1
            continue
        if row is None:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s would create the KV row, there is no create path" % (t, name))
            continue
        try:
            p = kv_ledger.plan_move(row, t, to)
        except kv_ledger.NotChecked as x:
            out["not_checked"].append("NOT CHECKED: ticket %s: %s: %s" % (t, name, x))
            continue
        if not p["changed"]:
            out["no_move"] += 1
            continue
        work[t] = p["new"]
        out["moves"].append(dict(ticket=t, event=name, frm=p["frm"], to=p["to"], sub=p["sub"]))
    return out


def kv_line(out):
    f = lambda d: ",".join("%s:%d" % kv for kv in sorted(d.items())) or "none"
    n = len(out["moves"]) + out["no_move"] + out["outside"] + out["body_same"] + sum(out["body_ignored"].values()) + sum(out["trigger"].values()) + sum(out["fact"].values()) + sum(out["not_in_list"].values()) + sum(out["ticket_less"].values()) + len(out["not_checked"])
    return "feed kv events=%d moves=%d no_move=%d outside=%d body_same=%d body_ignored=%s fact=%s trigger=%s not_in_list=%s ticket_less=%s closed_by_hand=%d not_checked=%d dry-run" % (
        n, len(out["moves"]), out["no_move"], out["outside"], out["body_same"], f(out["body_ignored"]), f(out["fact"]), f(out["trigger"]), f(out["not_in_list"]), f(out["ticket_less"]), len(out["closed_by_hand"]), len(out["not_checked"]))


def run_kv(kvl, events, intake=False, plan_repo=kv_intake.PLAN_REPO):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come first as NOT CHECKED lines. Writes nothing."""
    rows = kvl.rows()
    failed = dict(getattr(kvl, "failed", None) or {})
    out = kv_plan(rows, events, intake=intake, unread=failed, plan_repo=plan_repo)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    return out


KILL_ENV = "BIFROST_FEED_INTAKE_LIVE"      # the opt-in: --apply creates rows only when this is exactly 1
LIVE_VALUE = "1"
OWNER_NOTE = "owner: NOT CHECKED"


def intake_line(raw, kinds, res, polled, mode):
    """The shadow line: what was read, what is new, what exists, what is NOT CHECKED, the first ticket numbers, the event kinds."""
    k = ",".join("%s:%d" % kv for kv in sorted(kinds.items())) or "none"
    first = ",".join(t for t, _ in res["creates"][:kv_intake.FIRST_N]) or "none"
    return "feed intake events=%d kinds=%s new=%d exists=%d not_checked=%d first_new=%s%s %s" % (
        raw, k, len(res["creates"]), len(res["exists"]), len(res["not_checked"]), first, polled, mode)


def _kinds(events):
    d = {}
    for ev in events:
        n = ev.get("name") if isinstance(ev, dict) and isinstance(ev.get("name"), str) else "?"
        d[n] = d.get(n, 0) + 1
    return d


def _print_plan(res, out, written="not written"):
    for x in res["not_checked"]:
        out(x)
    for m in res["moves"]:
        out("plan: ticket %s %s move KV %s -> %s%s (guarded move, not written)" % (m["ticket"], m["event"], m["frm"], m["to"], " sub_state=%s" % m["sub"] if m["sub"] else ""))
    for c in res["closed_by_hand"]:
        out("closed_by_hand: ticket %s (%s) for the closed log, %s" % (c["ticket"], c["actor"], written))


GAP_LINE = "NOT CHECKED: events.list gap: last_id %s is not in the last %d events (newest seen %s), events may have been missed, nothing created, the cursor is kept; to move past it once: --kv --apply --reset-cursor REASON"
REASON_MAX = 200


def reset_reason_problem(reason):
    """None when the reason is usable, else why not: 1 to REASON_MAX printable characters (no control character, no newline), not only whitespace."""
    if not isinstance(reason, str) or not reason.strip():
        return "needs a reason (empty or only spaces)"
    if len(reason) > REASON_MAX:
        return "reason is over %d characters" % REASON_MAX
    if not reason.isprintable():
        return "reason has a control character"
    return None


def gap_line(old_id, newest):
    return GAP_LINE % (old_id, poller.MAX_PAGES * poller.PAGE_SIZE, newest)


def _write_text(path, data):
    """Write DATA to a plain file at PATH: a FIFO, a link or any other non-regular file is refused (lstat, then O_NOFOLLOW | O_NONBLOCK and an fstat), never waited on."""
    try:
        if stat.S_ISREG(os.lstat(path).st_mode) is False:
            raise OSError("%s is not a regular file" % path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("%s is not a regular file" % path)
        os.ftruncate(fd, 0)
        with os.fdopen(fd, "wb", closefd=False) as f:
            f.write(data)
    finally:
        os.close(fd)


def _read_plain(path):
    """The bytes of a regular file (no FIFO wait, no link), or None when it is not there."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("%s is not a regular file" % path)
        with os.fdopen(os.dup(fd), "rb") as f:
            return f.read()
    finally:
        os.close(fd)


def _reset_write(a, state, line):
    """The reset is two files: the state (the cursor) and the log line. ORDER (row 2237 rework): both are written to tmp files first (a FIFO, a link or other non-regular file at a tmp name is refused, never waited on),
    then the STATE is replaced, then the LOG. A crash between the two replaces leaves the cursor moved and the log line missing (a reset with no log line, the full new log waits in LOG.tmp): it can NEVER leave a log line for a reset that
    did not move the cursor. When the log replace fails, the old state is put back (STATE.undo) and nothing changed. -> None or the failure text."""
    log = a.run_log or a.state_file + ".log"
    tmp_log, tmp_state, undo = log + ".tmp", a.state_file + ".tmp", a.state_file + ".undo"
    try:
        if os.path.lexists(log) and (not os.path.isfile(log) or os.path.islink(log)):
            return "the log %s is not a regular file" % log
        old, old_state = _read_plain(log), _read_plain(a.state_file)
        _write_text(tmp_log, (old or b"") + (line + "\n").encode())
        _write_text(tmp_state, json.dumps(state).encode())
        os.replace(tmp_state, a.state_file)
        try:
            os.replace(tmp_log, log)
        except OSError as e:
            try:      # put the old state back
                if old_state is None:
                    os.unlink(a.state_file)
                else:
                    _write_text(undo, old_state)
                    os.replace(undo, a.state_file)
            except OSError:
                return "the log write failed (%s) and the old state could not be put back" % type(e).__name__
            raise
    except OSError as e:
        for t in (tmp_log, tmp_state, undo):
            try:
                if stat.S_ISREG(os.lstat(t).st_mode) or os.path.islink(t):
                    os.unlink(t)
            except OSError:
                pass
        return "a write failed (%s)" % type(e).__name__
    return None


def not_seen_text(old_id, oldest):
    """The ids between the saved cursor and the oldest id read: old_id+1 .. oldest-1. Empty when the window starts right after the saved id (nothing is not seen by id)."""
    lo, hi = old_id + 1, oldest - 1
    if lo > hi:
        return "none"
    return "id %d" % lo if lo == hi else "ids %d to %d" % (lo, hi)


def gap_gate(a, out, state, r, clock):
    """Row 2237, --kv --apply (both paths), after a poll that was not not_checked. -> an exit code when the run ends here (a gap, a reset, a refused flag), None to go on."""
    asked = a.reset_cursor is not None
    if r["status"] == "gap":
        out(gap_line(r["old_id"], r["newest_id"]))
        return 2
    if r["status"] == "ahead":      # row 2335: the saved cursor is above every real id
        out(poller.AHEAD_LINE % (r["old_id"], r["newest_id"]))
        return 2
    if r["status"] == "reset":
        old_id, new_id, oldest = r["old_id"], r["newest_id"], r["oldest_id"]
        line = json.dumps({"ts": int(clock()), "event": "reset-cursor", "old_id": old_id, "new_id": new_id, "reason": a.reset_cursor}, sort_keys=True)
        bad = _reset_write(a, state, line)
        if bad:
            out("NOT CHECKED: the cursor reset could not be written: %s; the old cursor and the old log are kept, the next run is the same gap" % bad)
            return 2
        out("reset-cursor: last_id %d -> %d, reason: %s, logged once" % (old_id, new_id, a.reset_cursor))
        if old_id > new_id:      # row 2335: the cursor was ahead, no id lies between: nothing was missed
            out("NOT CHECKED: the cursor was above every real id; read but not handed on: ids %d to %d; nothing created" % (oldest, new_id))
            return 2
        out("NOT CHECKED: not seen: %s; read but not handed on: ids %d to %d; nothing created" % (not_seen_text(old_id, oldest), oldest, new_id))
        return 2
    if asked:
        out("REFUSED: --reset-cursor given but there is no gap (poll=%s), nothing changed" % r["status"])
        return 1
    return None


def main_kv(a, out, fetch=None, send=None, clock=time.time, store_reader=None):
    if a.replay is not None:
        return main_replay(a, out, fetch, send, clock, store_reader)
    if a.apply and a.events:
        print("NOT CHECKED: --apply is not built for --kv", file=sys.stderr)      # --apply polls GitHub itself; a caller's events file is dry only
        return 2
    if a.apply and a.live_flag:
        return main_kv_live(a, out, fetch, send, clock, store_reader)
    if a.apply:
        return main_kv_apply(a, out, fetch, send, clock, store_reader)
    try:
        if not a.events:
            raise KeyError("--events not given")
        events = exit_tick._load(a.events)
        if not isinstance(events, list) or not all(isinstance(x, dict) for x in events):
            raise ValueError("not a list of events")
    except KeyError:
        out("NOT CHECKED: --events not given (the tool never polls GitHub)")
        return 2
    except (OSError, ValueError, RecursionError):
        out("NOT CHECKED: the events file could not be read")
        return 2
    kvl = kv_ledger.cli_open("feed-events")
    if kvl is None:
        return 2
    try:
        res = run_kv(kvl, events, intake=True, plan_repo=a.plan_repo)
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the KV read raised %s, nothing created" % type(e).__name__)
        return 2
    finally:
        _close(kvl)
    out(kv_line(res))
    out(intake_line(len(events), _kinds(events), res, "", "dry-run (reads: the events file and the KV rows; 0 issue.get, 0 writes)"))
    _print_plan(res, out)
    for t, _ in res["creates"]:
        out("plan: create KV row %s stage 0 (not written); %s" % (t, OWNER_NOTE))
    for t in res["exists"]:
        out("exists: KV row %s, not touched" % t)
    return 2 if res["not_checked"] else 0


def _close(kvl):
    try:
        kvl.close()
    except Exception:      # noqa: BLE001  (a failed close is never a traceback)
        pass


class _GetOnly:
    """The send of this run: any op outside READ_OPS is refused before it leaves (GET-only)."""

    def __init__(self, send):
        self.send = send

    def __call__(self, op, *args, **kw):
        if op not in kv_intake.READ_OPS:
            raise PermissionError("op %s is not a read op" % op)
        return self.send(op, *args, **kw)


def _state_ok(path):
    """True when the state file is missing (first run) or is a regular file (a link to one too, as the sweep tick); a FIFO, a directory, a device or a dangling link is not. Checked before the lock is opened; a swap after the check is not closed (the state folder is the tower's)."""
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except OSError:
        return not os.path.lexists(path)


def _lock_ok(path):
    """Same rule as _state_ok for the lock path: missing (first run) or a regular file (or a link to one) is accepted; a FIFO, a directory, a socket, a device or a dangling link is not (open(..., 'a') on a FIFO blocks for ever). A swap after the check is not closed."""
    return _state_ok(path)


ENTRY_KEYS = ("min_number", "labels")      # row 2261: the entry rule is ONE config value (--entry-config FILE, a json object); min_number is required. min_number: the lowest issue number taken; labels: the issue needs one of these label names. A label never decides entry unless the config names it.
CODE_REPO = "insyncalan/bifrost-2.0"      # the code repo whose merged PRs may be written for merge_tick
FLAG_TEXT = "intake: live flag not set, dry"
NO_RESET_TEXT = "NOT CHECKED: the %s is not set, so --reset-cursor did NOT run: nothing polled, the cursor and the log are unchanged"


def live_flag_on(path):
    """True only for a regular file (not a symlink, not a directory) that is not empty. Checked with lstat at each run."""
    if not isinstance(path, str) or not path:
        return False
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size > 0


def load_entry(path, floor=None):
    """Row 2261 (AP3). -> (entry dict, None) or (None, why). --floor N (floor) sets min_number for the run. No min_number from the file or --floor is refused (ruling 08-12: a missing entry rule must not enter every new issue). Unknown keys, a min_number that is not an int of 1 or more, labels that are not a non-empty list of text, or an unreadable file are refused."""
    entry = {}
    if path is not None:
        try:
            d = _read_json(path)
        except (OSError, ValueError, RecursionError):
            return None, "the --entry-config file could not be read"
        if not isinstance(d, dict) or set(d) - set(ENTRY_KEYS):
            return None, "the --entry-config file is not an object with only the keys %s" % ", ".join(ENTRY_KEYS)
        entry = dict(d)
    if floor is not None:
        entry["min_number"] = floor
    m = entry.get("min_number")
    if "min_number" in entry and (type(m) is not int or m < 1):
        return None, "min_number must be a whole number of 1 or more"
    lb = entry.get("labels")
    if "labels" in entry and (not isinstance(lb, list) or not lb or not all(isinstance(x, str) and x for x in lb)):
        return None, "labels must be a non-empty list of label names"
    if "min_number" not in entry:
        return None, "the allow-list is empty: no min_number (name it in --entry-config or with --floor); a missing entry rule never enters every new issue"
    return entry, None


def entry_needs_labels(entry):
    return bool(entry.get("labels"))


def entry_verdict(entry, ticket, names):
    """PURE. -> None when the ticket enters, else the skip reason. names = label names or None (only needed when the config names labels)."""
    m = entry.get("min_number")
    if m is not None and int(ticket) < m:
        return "ticket %s below floor %d" % (ticket, m)
    if entry_needs_labels(entry) and not (set(entry["labels"]) & set(names or ())):
        return "ticket %s not labelled %s" % (ticket, " or ".join(entry["labels"]))
    return None


def labels_of(res, ticket):
    """PURE. The label names in an issue.get reply (_data[N].labels at the top or under detail; each a str or a dict with a str name), or None when no readable list is there."""
    if not isinstance(res, dict) or res.get("status") not in kv_intake.OK:
        return None
    for box in (res, res.get("detail") if isinstance(res.get("detail"), dict) else None):
        data = box.get("_data") if isinstance(box, dict) else None
        d = data.get(str(ticket)) if isinstance(data, dict) else None
        if isinstance(d, dict) and isinstance(d.get("labels"), list):
            return _names_in(d["labels"])
    return None


MAX_DOC_BYTES = 8388608      # the largest stdout of the store read that is parsed (same cap as tools/pickup_inputs.py)
STORE_FUTURE = 300      # a fetched_at more than 5 minutes ahead of this clock is not a real fetch time
STORE_SLACK = 1      # fetched_at is whole seconds (same slack as tools/ready_fix_tick.py)


def default_store_reader(ticket):
    """I/O. -> the stored ISSUEBODY copy of the ticket (dict) from `dume_store.py get N` (the tower python needs the nats module), or None. Hostile or failed reads are None, never a raise."""
    store = os.path.join(os.environ.get("BIFROST_WO") or os.path.expanduser("~/wo"), "dume_store.py")
    if not os.path.isfile(store):
        return None
    try:
        r = subprocess.run([sys.executable, store, "get", str(ticket)], capture_output=True, text=True, timeout=120)
        if r.returncode != 0 or not isinstance(r.stdout, str) or len(r.stdout.encode()) > MAX_DOC_BYTES:
            return None
        d = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError, MemoryError):
        return None
    return d if isinstance(d, dict) else None


def _names_in(labels):
    names = []
    if not isinstance(labels, list):
        return None
    for x in labels:
        n = x.get("name") if isinstance(x, dict) else x
        if not isinstance(n, str):
            return None
        names.append(n)
    return names


def _fresh_doc(doc, ticket, started):
    """PURE. -> (doc, None) when the stored copy is a dict whose row is the ticket (str compare, ASCII digits only) and, when it has fetched_at, one that is a finite number not before `started` minus STORE_SLACK (and not far in the future); else (None, why) with why one of: not read, other ticket, stale."""
    if not isinstance(doc, dict):
        return None, "not read"
    row = doc.get("row")
    if isinstance(row, bool) or not isinstance(row, (int, str)):
        return None, "other ticket"
    r = str(row)
    if not (r.isascii() and r.isdigit() and r == str(ticket)):
        return None, "other ticket"
    at = doc.get("fetched_at")      # a copy without fetched_at, with a non-number, NaN/inf, a time before the request or far in the future is not trusted (fail closed)
    if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at):
        return None, "stale"
    if not (at >= started - STORE_SLACK) or at > time.time() + STORE_FUTURE:
        return None, "stale"
    return doc, None


def stored_labels(doc, ticket, started):
    """PURE. The label names of a stored copy, or None: it must be a dict whose row is the ticket (str compare, ASCII digits only), whose labels are a list of str or {name: str}, and, when it has fetched_at, one that is a number not before `started` (the time the request was sent, minus STORE_SLACK; the rule of tools/ready_fix_tick.py)."""
    d, _ = _fresh_doc(doc, ticket, started)
    return None if d is None else _names_in(d.get("labels"))


def stored_title(doc, ticket, started):
    """PURE (row 2241). -> (title, None) from a fresh stored copy of THIS ticket (the same rule as stored_labels) whose title passes kv_intake's _title_ok (a str, not blank, at most 256), else (None, why): not read, other ticket, stale or no title."""
    d, why = _fresh_doc(doc, ticket, started)
    if d is None:
        return None, why
    t = d.get("title")
    if not kv_intake._title_ok(t):
        return None, "no title"
    return t.strip(), None


def checked_fetch(fetch, bad):
    """Wraps events.list: a short page that has a next page, or a count field that is not the number of items, is a failed read (None, the reason in `bad`)."""
    def f(repo, etag, page, per=None):
        r = fetch(repo, etag, page) if per is None else fetch(repo, etag, page, per)
        if isinstance(r, dict) and r.get("status") == 200 and isinstance(r.get("items"), list):
            n, size = len(r["items"]), per or poller.PAGE_SIZE
            if r.get("next_page") is not None and n < size:
                bad.append("a short page %s (%d items of %d, a next page is named)" % (page, n, size))
                return None
            c = r.get("count")
            if c is not None and (type(c) is not int or c != n):
                bad.append("page %s count mismatch (count %s, items %d)" % (page, c if type(c) is int else type(c).__name__, n))
                return None
        return r
    return f


def append_merge_events(path, events):
    """Append the events whose event_id the json list FILE does not hold yet; atomic replace. -> number added. A file that is not a json list raises ValueError (never overwritten)."""
    have = []
    if os.path.lexists(path):
        have = _read_json(path)
        if not isinstance(have, list) or not all(isinstance(x, dict) for x in have):
            raise ValueError("not a list")
    ids = {x.get("event_id") for x in have}
    new = [e for e in events if e.get("event_id") not in ids]
    if new:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(have + new, f)
        os.replace(tmp, path)
    return len(new)


def main_kv_live(a, out, fetch, send, clock, store_reader=None):
    """Row 2209: --kv --apply --live-flag FILE. Exit 0 ok / dry, 1 REFUSED, 2 NOT CHECKED."""
    if not a.state_file:
        out("NOT CHECKED: --apply needs --state-file")
        return 2
    if a.max_creates < 1 or (a.floor is not None and a.floor < 1):
        out("REFUSED: --max-creates and --floor must be 1 or more")
        return 1
    if not live_flag_on(a.live_flag):
        if a.reset_cursor is not None:
            out(NO_RESET_TEXT % "live flag")
            return 2
        out(FLAG_TEXT)
        return 0
    entry, why = load_entry(a.entry_config, a.floor)
    if entry is None:
        out("NOT CHECKED: %s, nothing polled, nothing written" % why)
        return 2
    if not _state_ok(a.state_file) or not _lock_ok(a.state_file + ".lock"):
        out("REFUSED: --state-file or its lock is not a regular file, nothing polled, nothing written")
        return 1
    try:
        lock = open(a.state_file + ".lock", "a")
    except OSError:
        out("NOT CHECKED: the lock file could not be opened")
        return 2
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("feed intake busy: another run holds the lock, nothing done")
            return 0
        try:
            state = _read_json(a.state_file) if os.path.isfile(a.state_file) else {}
            if not isinstance(state, dict) or isinstance(state.get("last_id"), bool):
                raise ValueError("state")
        except (OSError, ValueError, RecursionError):
            out("NOT CHECKED: the state file is not readable")
            return 2
        kvl = kv_ledger.cli_open(kv_intake.BY)
        if kvl is None:
            return 2
        try:
            rc = _live_open(a, out, fetch, send, clock, kvl, state, entry, store_reader)
            if a.board_items:      # row 2371: the Backlog sweep runs on every tick, whatever the event path answered; its NOT CHECKED lines never change the exit code
                backlog_sweep(a, out, kvl, send, clock, store_reader)
            return rc
        finally:
            _close(kvl)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: feed live crashed: %s" % type(e).__name__)
        return 2
    finally:
        lock.close()


def _live_open(a, out, fetch, send, clock, kvl, state, entry, store_reader=None):
    run_log = getattr(a, "run_log", None)
    if run_log:      # defect (17-12): the same pre-check as _apply_open, before anything is polled; a FIFO as --run-log would block the cron for ever while it holds the lock
        why = _run_log_problem(run_log)
        if why:
            out("NOT CHECKED: the run log %s is refused (%s), nothing polled, nothing written" % (run_log, why))
            return 2
    if send is None:
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        import dume_client
        send = dume_client.send
    get_send = _GetOnly(send)
    read_store = store_reader or default_store_reader
    repo = a.repo or a.plan_repo
    got, bad = [], []
    col = Collector(emit=got.append, plan_repo=a.plan_repo)
    def ingest(item):      # defect (17-12): the live path never called add_pr_facts, so an opened PR had no draft flag and gave PR_OPENED only, never READY_FOR_QA; same wrap as _apply_open
        add_pr_facts(item, get_send, a.requester, repo, int(clock()))
        return col.ingest(item)
    try:
        r = poller.poll_once(checked_fetch(fetch or poll_events.dume_fetch(a.requester), bad), repo, state, ingest, reset=a.reset_cursor is not None)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: events.list raised %s, nothing written" % type(e).__name__)
        return 2
    if r["status"] == "not_checked":
        out("NOT CHECKED: feed live poll (%s), nothing written" % "; ".join(bad or [r["why"]]))
        return 2
    rc = gap_gate(a, out, state, r, clock)
    if rc is not None:
        return rc
    nc = list(col.not_checked)      # defect (17-12): the Collector's own NOT CHECKED lines (an opened PR whose pr.get failed: PR_OPENED only, no READY_FOR_QA) are printed and make the run exit 2, as in _apply_open
    skipped = []      # (text)
    writes = 0
    transient = False
    if r["new"] - r.get("ignored", 0) > 0 and r["mapped"] == 0:      # 2259: items of the ignored types are not an unreadable source
        transient = True
        nc.append("NOT CHECKED: events=0 from a source with %d new items (none readable as an event), nothing written" % r["new"])
    try:
        res = run_kv(kvl, got, intake=True, plan_repo=a.plan_repo)
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the KV read raised %s, nothing written" % type(e).__name__)
        return 2
    now = int(clock())
    replies = {}
    stored = {}      # ticket -> (stored copy or None, request time): the one store read per ticket, also the second source of the title
    allowed = []
    for t, ev in res["creates"]:
        why = entry_verdict(dict(entry, labels=None), t, None)      # the number rule first: a ticket below it is not even read
        if why:
            skipped.append(why)
            continue
        started = clock()
        try:
            reply = get_send("issue.get", a.plan_repo, str(t), {}, a.requester, poller.dume_key("intake-get", a.plan_repo, t, now), "feed live: the title and labels of a new ticket", wait=90)
        except Exception as e:      # noqa: BLE001
            nc.append("NOT CHECKED: ticket %s: issue.get raised %s" % (t, type(e).__name__))
            transient = True
            continue
        names = None
        if isinstance(reply, dict) and reply.get("status") in kv_intake.OK:      # the real consumer POPS _data: the labels (and, row 2241, the title) are in the stored ISSUEBODY copy; one store read per ticket
            try:
                doc = read_store(t)
            except Exception:      # noqa: BLE001  (an injected reader that raises is an unreadable store)
                doc = None
            names = stored_labels(doc, t, started)
            stored[t] = (doc, started)
        if names is None:
            names = labels_of(reply, t)
        if names is None and entry_needs_labels(entry):
            nc.append("NOT CHECKED: ticket %s: issue.get gave no readable labels (reply _data or a fresh stored copy)" % t)
            transient = True
            continue
        why = entry_verdict(entry, t, names)
        if why:
            skipped.append(why)
            continue
        replies[t] = reply
        allowed.append((t, ev))

    def from_store(t):
        doc, started = stored.get(t, (None, 0))
        return stored_title(doc, t, started)
    ap = kv_intake.apply_creates(kvl, allowed, lambda t: replies[t], a.plan_repo, a.max_creates, from_store, create=dume_create(send, a.requester))
    writes += len(ap["created"])
    nc += res["not_checked"] + ap["not_checked"] + kvl.failed_lines()
    merged = [e for e in got if e.get("name") == "MERGED"]
    if merged:
        if repo == CODE_REPO and a.merge_events:
            ok = [e for e in merged if type(e.get("pr")) is int]
            skipped += ["merged event %s has no PR number" % str(e.get("event_id"))[:60] for e in merged if e not in ok]
            try:
                writes += append_merge_events(a.merge_events, ok)
            except (OSError, ValueError, RecursionError):
                nc.append("NOT CHECKED: the --merge-events file could not be read or written")
                transient = True
        else:
            skipped += ["merged event %s: %s" % (str(e.get("event_id"))[:60], "repo %s is not on the source set" % repo if repo != CODE_REPO else "no --merge-events file") for e in merged]
    closed_rc = record_closed(a, out, res["closed_by_hand"], now)      # row 2357: before the cursor moves
    skipped += ["ticket %s exists" % t for t in res["exists"] + ap["exists"]]
    skipped += ["ticket %s deferred" % t for t in ap["deferred"]]
    skipped += ["event %s not a ticket or merge" % n for n in sorted({e.get("name") for e in got if isinstance(e.get("name"), str)} - {"TICKET_CREATED", "MERGED"})]
    out("feed live events=%d writes=%d skipped=%d%s entry=%s%s" % (len(got), writes, len(skipped), (" (" + "; ".join(skipped) + ")") if skipped else "", json.dumps(entry, sort_keys=True) if entry else "every new issue", (" ignored=%d" % r["ignored"]) if r.get("ignored") else ""))
    for x in nc:
        out(x)
    if closed_rc:      # row 2357: the closed log is not set or not writable (its NOT CHECKED line is printed above): the cursor stays, the poll is read again next run
        return closed_rc
    if not (ap["transient"] or transient or res["unread_hit"] or ap["deferred"]):
        trig = [e for e in got if e.get("name") in feed.TRIGGERS]
        if getattr(a, "run_log", None) and trig:      # defect (17-12): the live path counted a trigger and threw it away; the same ONE line as _apply_open, written BEFORE the cursor moves; no --run-log = unchanged
            count = {}
            for e in trig:
                feed._bump(count, e["name"])
            try:
                _append_run_log(a.run_log, dict(poll=r["status"], trigger=count, trigger_log=[{k: e.get(k) for k in RUN_LOG_KEYS} for e in trig], ts=now))
            except OSError as e:
                out("NOT CHECKED: the run log %s could not be written (%s), the cursor did not move" % (a.run_log, type(e).__name__))
                return 2
        try:
            tmp = a.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, a.state_file)
        except OSError:
            out("NOT CHECKED: the state file could not be written")
            return 2
    return 2 if nc else 0


BACKLOG_STATUS = "0 backlog"


def _non_issue(it, c):
    """PURE. True when the card declares a type that is not Issue, read at the item top level (board_read.py, shadow_daily.py) and under content (real items.json carries both: "Issue" or "PullRequest"). Either present value that is not Issue (case ignored) makes it non-Issue. No type anywhere = still an issue card."""
    for t in (it.get("type") if isinstance(it, dict) else None, c.get("type")):
        if t is not None and not (isinstance(t, str) and t.strip().lower() == "issue"):
            return True
    return False


def count_non_issue_backlog(items):
    """PURE. How many Backlog cards of the plan repo are skipped because their content type is not Issue (for example PullRequest)."""
    n = 0
    for it in items if isinstance(items, list) else ():
        c = it.get("content") if isinstance(it, dict) else None
        st = it.get("status") if isinstance(it, dict) else None
        if isinstance(c, dict) and isinstance(st, str) and st.strip().lower() == BACKLOG_STATUS and isinstance(c.get("repository"), str) and c["repository"].rstrip("/").endswith(kv_intake.PLAN_REPO) and _non_issue(it, c):
            n += 1
    return n


def backlog_cards(items):
    """PURE (row 2371). -> (list of (ticket text, title or None, owner text), list of NOT CHECKED text). A card counts when its board status is "0 backlog" (case and spaces ignored), its content is an open issue of the plan repo with an int number. No event cursor, no number floor. Closed, other status and non-issue cards are left out without a line; a card that is not a dict or has no readable number is one NOT CHECKED line."""
    cards, nc, seen = [], [], set()
    for it in items if isinstance(items, list) else ():
        if not isinstance(it, dict):
            nc.append("NOT CHECKED: a board card is not an object")
            continue
        st = it.get("status")
        if not (isinstance(st, str) and st.strip().lower() == BACKLOG_STATUS):
            continue
        c = it.get("content")
        if not isinstance(c, dict):
            nc.append("NOT CHECKED: a Backlog card has no content")
            continue
        repo = c.get("repository")
        if not (isinstance(repo, str) and repo.rstrip("/").endswith(kv_intake.PLAN_REPO)):
            continue
        if _non_issue(it, c):
            continue
        n = c.get("number")
        if type(n) is not int or n < 1:
            nc.append("NOT CHECKED: a Backlog card has no readable issue number")
            continue
        if not (isinstance(c.get("state"), str) and c["state"].strip().lower() == "open"):
            continue
        if n in seen:
            continue
        seen.add(n)
        team = it.get("team")
        title = c.get("title")
        cards.append((str(n), title if kv_intake._title_ok(title) else None, team.strip().lower() if isinstance(team, str) else ""))
    return cards, nc


BOARD_MAX_AGE = 3 * 3600      # seconds; row 2371: an items.json older than this is a stale board cache


def backlog_sweep(a, out, kvl, send, clock, store_reader=None):
    """I/O (row 2371). Reads the board feed FILE (--board-items) and creates a stage 0 row for every open Backlog card with no ledger row, through the same Dum-E ledger.create as the event path (kv_intake.create_via_dume, requester feed-intake) and reads it back. Idempotent: a row there is skipped. One bad card is one NOT CHECKED line, the next card is still done. At most --max-creates per tick. Prints ONE `feed backlog ...` line and the NOT CHECKED lines; never raises, never changes the exit code. Needs the live flag (checked by the caller)."""
    try:
        age = clock() - os.stat(a.board_items).st_mtime      # the file mtime against the injectable clock
        if age > BOARD_MAX_AGE:      # rule: exactly 3h old is fresh, any more is stale; a stale board cache is never swept
            out("feed backlog NOT CHECKED: items.json is %dh old (>3h)" % (age // 3600))
            return None
        with open(a.board_items) as f:
            data = json.load(f)
        items = data.get("items") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ValueError("items")
    except (OSError, ValueError, RecursionError):
        out("NOT CHECKED: feed backlog: the board feed %s is not readable, nothing written" % a.board_items)
        return None
    cards, nc = backlog_cards(items)
    skipped = count_non_issue_backlog(items)
    created, exists, deferred = [], 0, 0
    try:
        if send is None:
            sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
            import dume_client
            send = dume_client.send
        get_send = _GetOnly(send)
        now = int(clock())
        for t, title, owner in cards:
            try:
                if kvl.get(t) is not None:
                    exists += 1
                    continue
                if len(created) >= a.max_creates:
                    deferred += 1
                    continue
                if title is None:
                    reply = get_send("issue.get", a.plan_repo, t, {}, a.requester, poller.dume_key("backlog-get", a.plan_repo, t, now), "feed backlog: the title of a Backlog card", wait=90)
                    title = kv_intake.title_of(reply, t)
                    if title is None:
                        nc.append("NOT CHECKED: ticket %s: no readable title" % t)
                        continue
                clean = kv_intake.clean_title(title)
                if not clean:
                    nc.append("NOT CHECKED: ticket %s: no readable title" % t)
                    continue
                ev = {"ticket": t, "evidence": "https://github.com/%s/issues/%s" % (a.plan_repo, t), "time": datetime.datetime.fromtimestamp(now, datetime.timezone.utc).isoformat()}
                row = dict(kv_intake.new_row(ev, clean), owner=owner)
                state, info = kv_intake.create_via_dume(send, t, row, kv_intake.BY, "backlog card %s has no ledger row" % t)
                if state == "created":
                    rb, _ = kv_intake.read_back(kvl, t, row)
                    if rb:
                        nc.append("NOT CHECKED: ticket %s: %s" % (t, rb))
                    else:
                        created.append(t)
                elif state == "exists":
                    exists += 1
                else:
                    nc.append("NOT CHECKED: ticket %s: %s" % (t, info))
            except Exception as e:      # noqa: BLE001  (one bad card never stops the next)
                nc.append("NOT CHECKED: ticket %s: %s" % (t, type(e).__name__))
    except Exception as e:      # noqa: BLE001
        nc.append("NOT CHECKED: feed backlog crashed: %s" % type(e).__name__)
    out("feed backlog cards=%d created=%d exists=%d deferred=%d not_checked=%d%s%s" % (len(cards), len(created), exists, deferred, len(nc), (" skipped_non_issue=%d" % skipped) if skipped else "", (" created: " + ",".join(created)) if created else ""))
    for x in nc:
        out(x)
    return created


def dume_create(send, requester=None):
    """Row 2261 (AP2): the create function of apply_creates: one Dum-E ledger.create per new ticket. The sender is feed-intake (the allow-list entry), whatever the poll requester is."""
    return lambda t, row, reason: kv_intake.create_via_dume(send, t, row, kv_intake.BY, reason)


def issue_open(reply, doc, ticket):
    """PURE (row 2261, AP4). -> True open, False closed, None not readable. Reads state (text open or closed) or closed_at of _data[N] in the issue.get reply (top or under detail), else of the stored copy."""
    boxes = []
    if isinstance(reply, dict):
        boxes += [reply, reply.get("detail")]
    for box in boxes:
        data = box.get("_data") if isinstance(box, dict) else None
        d = data.get(str(ticket)) if isinstance(data, dict) else None
        if isinstance(d, dict):
            r = _state_of_issue(d)
            if r is not None:
                return r
    return _state_of_issue(doc) if isinstance(doc, dict) else None


def _state_of_issue(d):
    st = d.get("state")
    if isinstance(st, str) and st.lower() in ("open", "closed"):
        return st.lower() == "open"
    if "closed_at" in d and d["closed_at"]:
        return False
    return None


def is_pull_request(reply, ticket):
    """PURE. True when _data[N] of the issue.get reply (top or under detail) carries a pull_request key (a PR is not an issue)."""
    for box in ((reply, reply.get("detail")) if isinstance(reply, dict) else ()):
        data = box.get("_data") if isinstance(box, dict) else None
        d = data.get(str(ticket)) if isinstance(data, dict) else None
        if isinstance(d, dict) and d.get("pull_request"):
            return True
    return False


def replay_numbers(text):
    """PURE. -> (list of ticket texts in order without repeats, None) or (None, why)."""
    parts = [x.strip() for x in str(text).split(",")]
    out, seen = [], set()
    for x in parts:
        t = kv_intake.ticket_of({"ticket": x})
        if t is None:
            return None, "%r is not an issue number (digits, no leading zero)" % x[:20]
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out, None


def replay_plan(kvl, nums, get_send, read_store, plan_repo, requester, clock):
    """I/O (row 2261, AP4). One line per number, nothing sent but issue.get reads. -> [(ticket, verdict, text, row or None)], verdict create, exists or refused. A number with a row is exists (no read of the issue); a closed or unreadable issue is refused."""
    plan = []
    now = int(clock())
    for i, t in enumerate(nums):
        try:
            have = kvl.get(t)
        except Exception as e:      # noqa: BLE001
            plan.append((t, "refused", "NOT CHECKED: the KV row could not be read (%s)" % type(e).__name__, None))
            continue
        if have is not None:
            plan.append((t, "exists", "a row is there, not sent", None))
            continue
        started = clock()
        try:
            reply = get_send("issue.get", plan_repo, t, {}, requester, poller.dume_key("replay-get", plan_repo, t, now, i), "replay: the title and state of an issue", wait=90)
        except Exception as e:      # noqa: BLE001
            plan.append((t, "refused", "NOT CHECKED: issue.get raised %s" % type(e).__name__, None))
            continue
        if not (isinstance(reply, dict) and reply.get("status") in kv_intake.OK):
            plan.append((t, "refused", "NOT CHECKED: issue.get gave no readable reply", None))
            continue
        try:
            doc = read_store(t)
        except Exception:      # noqa: BLE001
            doc = None
        if is_pull_request(reply, t):
            plan.append((t, "refused", "a pull request, not an issue", None))
            continue
        title = kv_intake.title_of(reply, t)
        if title is None:
            title, _ = stored_title(doc, t, started)
        is_open = issue_open(reply, doc if isinstance(doc, dict) and _fresh_doc(doc, t, started)[0] is not None else None, t)
        if is_open is False:
            plan.append((t, "refused", "the issue is closed", None))
            continue
        if is_open is None:
            plan.append((t, "refused", "NOT CHECKED: the issue state (open or closed) is not readable", None))
            continue
        clean = kv_intake.clean_title(title) if isinstance(title, str) and kv_intake._title_ok(title) else ""
        if not clean:
            plan.append((t, "refused", "NOT CHECKED: no readable title", None))
            continue
        ev = {"ticket": t, "evidence": "https://github.com/%s/issues/%s" % (plan_repo, t), "time": datetime.datetime.fromtimestamp(now, datetime.timezone.utc).isoformat()}
        plan.append((t, "create", "title %r" % clean, kv_intake.new_row(ev, clean)))
    return plan


def main_replay(a, out, fetch, send, clock, store_reader=None):
    """Row 2261 (AP4): --kv --replay N1,N2,... [--replay-apply --live-flag FILE]. Dry plan (one line per number, 0 sends); apply sends one ledger.create per `create` line, key ledger-create-<N>, then reads the row back. Exit 0, 1 REFUSED, 2 NOT CHECKED."""
    nums, why = replay_numbers(a.replay)
    if nums is None:
        out("REFUSED: --replay %s, nothing read, nothing sent" % why)
        return 1
    if a.events or a.apply:
        out("REFUSED: --replay is not used with --events or --apply (use --replay-apply), nothing read, nothing sent")
        return 1
    apply_ = a.replay_apply
    if apply_ and not live_flag_on(a.live_flag):
        out(FLAG_TEXT)
        apply_ = False
    elif apply_ and os.environ.get(KILL_ENV, "").strip() != LIVE_VALUE:
        out("NOT CHECKED: --replay-apply needs the live flag AND the env %s=1 (the same gate as --apply); nothing sent" % KILL_ENV)
        return 2
    if send is None:
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        import dume_client
        send = dume_client.send
    kvl = kv_ledger.cli_open(kv_intake.BY)
    if kvl is None:
        return 2
    try:
        plan = replay_plan(kvl, nums, _GetOnly(send), store_reader or default_store_reader, a.plan_repo, a.requester, clock)
        for t, v, text, _ in plan:
            out("replay %s: %s (%s)" % (v, t, text))
        creates = [x for x in plan if x[1] == "create"]
        nc = [x for x in plan if x[2].startswith("NOT CHECKED")]
        if not apply_:
            out("replay: dry plan create=%d exists=%d refused=%d, 0 sent%s" % (len(creates), sum(1 for x in plan if x[1] == "exists"), sum(1 for x in plan if x[1] == "refused"), "" if not a.replay_apply else " (no live flag)"))
            return 2 if nc else 0
        done = 0
        for t, _, _, row in creates:
            state, info = kv_intake.create_via_dume(send, t, row, kv_intake.BY, "replay: new plan ticket %s" % t)
            if state == "created":
                rb, _ = kv_intake.read_back(kvl, t, row)
                if rb:
                    nc.append((t, "refused", "NOT CHECKED: %s" % rb, None))
                    out("NOT CHECKED: ticket %s: %s" % (t, rb))
                else:
                    done += 1
                    out("replay created: KV row %s stage 0, read back equal" % t)
            elif state == "exists":
                out("replay exists: %s (Dum-E said noop)" % t)
            else:
                nc.append((t, "refused", info, None))
                out("NOT CHECKED: ticket %s: %s" % (t, info))
        out("replay: sent=%d created=%d not_checked=%d" % (len(creates), done, len(nc)))
        return 2 if nc else 0
    finally:
        _close(kvl)


def main_kv_apply(a, out, fetch, send, clock, store_reader=None):
    """--kv --apply --state-file FILE: poll events.list (GET), read the title with one issue.get per NEW ticket, create the stage 0 row through guard.write mode create ONLY. Exit 0 clean, 1 REFUSED before anything ran, 2 NOT CHECKED."""
    if not a.state_file:
        out("NOT CHECKED: --apply needs --state-file")
        return 2
    if a.max_creates < 1:
        out("REFUSED: --max-creates must be 1 or more")
        return 1
    if os.environ.get(KILL_ENV, "").strip() != LIVE_VALUE:
        if a.reset_cursor is not None:
            out(NO_RESET_TEXT % "live switch")
            return 2
        out("intake: live switch not set, dry")
        return 0
    if not _state_ok(a.state_file):
        out("REFUSED: --state-file %s is not a regular file, nothing polled, nothing written" % a.state_file)
        return 1
    if not _lock_ok(a.state_file + ".lock"):
        out("REFUSED: --state-file lock %s is not a regular file, nothing polled, nothing written" % (a.state_file + ".lock"))
        return 1
    try:
        lock = open(a.state_file + ".lock", "a")
    except OSError:
        out("NOT CHECKED: the lock file could not be opened")
        return 2
    try:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            out("feed intake busy: another run holds the lock, nothing done")
            return 0
        return _apply_locked(a, out, fetch, send, clock, store_reader)
    except Exception as e:      # noqa: BLE001  (a crash is NOT CHECKED, never a traceback)
        out("NOT CHECKED: feed intake crashed: %s" % type(e).__name__)
        return 2
    finally:
        lock.close()


def _apply_locked(a, out, fetch, send, clock, store_reader=None):
    try:
        state = _read_json(a.state_file) if os.path.isfile(a.state_file) else {}
        if not isinstance(state, dict) or isinstance(state.get("last_id"), bool):
            raise ValueError("state")
    except (OSError, ValueError, RecursionError):
        out("NOT CHECKED: the state file is not readable")
        return 2
    kvl = kv_ledger.cli_open(kv_intake.BY)
    if kvl is None:
        return 2
    try:
        return _apply_open(a, out, fetch, send, clock, kvl, state, store_reader)
    finally:
        _close(kvl)


RUN_LOG_KEYS = ("name", "ticket", "head_sha", "actor", "time", "evidence", "event_id")      # the keys of a trigger_log entry, as engine/bifrost/feed.py run_once writes them


def _pr_row_of(state):
    """Row 2302: the saved PR-to-ticket map {"9": "7"} -> {9: "7"} for the Collector, the same text keys the --db state keeps. Absent = {}. -> the map, or raises ValueError."""
    raw = state.get("pr_row", {})
    if not isinstance(raw, dict):
        raise ValueError("it is not an object")
    out = {}
    for k, v in raw.items():
        if not (isinstance(k, str) and k.isascii() and k.isdigit() and isinstance(v, str)):
            raise ValueError("an entry is not {PR number: ticket}")
        out[int(k)] = v
    return out


def _run_log_problem(path):
    """Row 2302: -> None, or why the --run-log FILE is refused before anything is polled: a link, a file that is not regular, a missing directory (the 0600 test of an existing file is made at the write, so a reset-only run is not changed)."""
    d = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(d):
        return "its directory %s does not exist" % d
    if os.path.lexists(path):
        if os.path.islink(path):
            return "it is a link"
        st = os.lstat(path)
        if not stat.S_ISREG(st.st_mode):
            return "it is not a regular file"
    return None


def _append_run_log(path, line):
    """Row 2302: append ONE json line to the run log (created 0600, never through a link). Raises OSError when it cannot."""
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077:
            raise OSError("the run log is not a private regular file")
        os.write(fd, (json.dumps(line, sort_keys=True) + "\n").encode())
    finally:
        os.close(fd)


CLOSED_LOG_NAME = "closed-by-hand.jsonl"      # row 2357: the file drift.read_closed_log and sweep_tick read; the --kv --apply polls are its only writer since row 2336 slice 7


def record_closed(a, out, closed, now):
    """Row 2357. The plan issues closed by hand of one apply poll go to the closed log BEFORE the cursor moves (append_closed: once per event_id, so a poll read again adds nothing).
    The path is --closed-log, else closed-by-hand.jsonl next to --run-log. -> None when nothing needed writing or it was written (a `closed_by_hand: ... recorded` line when something was), else 2 after ONE NOT CHECKED line:
    a close with no path set is `closed log not set` (nothing written, the cursor kept, the close is read again next run); an OSError or a line that is not json is `could not be written`. No close in the poll: no line, no file."""
    if not closed:
        return None
    path = a.closed_log or (os.path.join(os.path.dirname(os.path.abspath(a.run_log)), CLOSED_LOG_NAME) if a.run_log else None)
    if path is None:
        out("NOT CHECKED: closed log not set, %d close(s) not recorded" % len(closed))
        return 2
    try:
        n = append_closed(path, closed, now)
    except (OSError, ValueError) as e:
        out("NOT CHECKED: the closed log %s could not be written (%s), the cursor did not move" % (path, type(e).__name__))
        return 2
    out("closed_by_hand: %d recorded in %s (%d new)" % (len(closed), path, n))
    return None


def add_pr_facts(item, send, requester, repo, nonce):
    """Row 2345: the Events API object of a PullRequestEvent has only base, head, id, number, url (Jarvis proof 16-12, Dum-E key evlist-probe-16-12-0035). For an `opened` PR ONE Dum-E pr.get adds the facts the Collector needs
    to the payload: draft and updated_at (and title) from detail.pr, and the author (the opener, the event's sender). A pr.get that fails or gives no boolean draft adds nothing: the Collector then makes PR_OPENED only plus one NOT
    CHECKED line, never READY_FOR_QA. Other actions and other events are not touched. -> True when the PR facts were added."""
    pl = item.get("payload") if isinstance(item, dict) and item.get("event") == "pull_request" else None
    pr = pl.get("pull_request") if isinstance(pl, dict) and pl.get("action") in ("opened", "ready_for_review") else None      # row 2375: a draft marked ready (ready_for_review) carries the same slim object, so it gets the same ONE read
    if not isinstance(pr, dict) or not isinstance(pr.get("number"), int) or "updated_at" in pr:      # a full object (not the slim Events API one) already carries its facts: no read
        return False
    try:
        res = send("pr.get", repo, str(pr["number"]), {}, requester, poller.dume_key("feed-prget", repo, pr["number"], nonce), "feed: the draft state of an opened or ready PR", wait=90)
    except Exception:      # noqa: BLE001  (a failed read is NOT CHECKED in the Collector, never a crash of the poll)
        res = None
    d = res.get("detail") if isinstance(res, dict) and res.get("status") in kv_intake.OK else None
    p = d.get("pr") if isinstance(d, dict) else None
    if not isinstance(p, dict) or not isinstance(p.get("draft"), bool) or not isinstance(p.get("updated_at"), str):
        pr["draft"] = None      # the read failed or gave no boolean: the Collector sees a draft that is not a boolean, makes PR_OPENED only and lists one NOT CHECKED line
        return False
    pr["draft"], pr["updated_at"] = p["draft"], p["updated_at"]
    pr.setdefault("html_url", "https://github.com/%s/pull/%d" % (repo, pr["number"]))      # exit_tick reads the PR number from this evidence url
    if isinstance(p.get("title"), str):
        pr["title"] = p["title"]
    who = (pl.get("sender") or {}).get("login")
    if isinstance(who, str) and who:
        pr.setdefault("user", {"login": who})      # the opener of the PR is its author
    return True


def _apply_open(a, out, fetch, send, clock, kvl, state, store_reader=None):
    if send is None:
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        import dume_client
        send = dume_client.send
    get_send = _GetOnly(send)
    got = []
    col = Collector(emit=got.append, plan_repo=a.plan_repo)
    if a.run_log:      # row 2302: refused before anything is polled or created
        why = _run_log_problem(a.run_log)
        if why:
            out("NOT CHECKED: the run log %s is refused (%s), nothing polled, nothing written" % (a.run_log, why))
            return 2
    try:
        col.pr_row = _pr_row_of(state)      # row 2302: a READY_FOR_QA whose PR_OPENED came in an earlier poll still has its ticket
    except ValueError as e:
        out("NOT CHECKED: the state file pr_row is not usable (%s), nothing polled, nothing written" % e)
        return 2
    try:
        def ingest(item):      # row 2345: the opened PRs of this poll get their pr.get facts before the Collector reads them
            add_pr_facts(item, get_send, a.requester, a.repo or a.plan_repo, int(clock()))
            return col.ingest(item)
        r = poller.poll_once(fetch or poll_events.dume_fetch(a.requester), a.repo or a.plan_repo, state, ingest, reset=a.reset_cursor is not None)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: events.list raised %s, nothing created" % type(e).__name__)
        return 2
    nc = list(col.not_checked)      # row 2345: the Collector's own NOT CHECKED lines (an opened PR without a readable draft flag) are printed and make the run exit 2
    if r["status"] == "not_checked":
        out("feed intake poll=not_checked (%s)" % r["why"])
        return 2
    rc = gap_gate(a, out, state, r, clock)
    if rc is not None:
        return rc
    try:
        res = run_kv(kvl, got, intake=True, plan_repo=a.plan_repo)
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the KV read raised %s, nothing created" % type(e).__name__)
        return 2
    now = int(clock())
    closed_rc = record_closed(a, out, res["closed_by_hand"], now)      # row 2357: before the cursor moves; the creates below are idempotent, so a kept cursor reads them again
    run = [0]
    read_store = store_reader or default_store_reader
    sent = {}      # ticket -> (request time, reply)

    def get_title(t):
        run[0] += 1
        key = poller.dume_key("intake-get", a.plan_repo, t, now, run[0])
        started = clock()
        reply = get_send("issue.get", a.plan_repo, str(t), {}, a.requester, key, "feed intake: the title of a new ticket", wait=90)
        sent[t] = (started, reply)
        return reply

    def from_store(t):      # row 2241: the real consumer pops _data, the title is in the fresh stored copy
        started, reply = sent.get(t, (0, None))
        if not (isinstance(reply, dict) and reply.get("status") in kv_intake.OK):
            return None, "not read"
        try:
            doc = read_store(t)
        except Exception:      # noqa: BLE001
            doc = None
        return stored_title(doc, t, started)
    ap = kv_intake.apply_creates(kvl, res["creates"], get_title, a.plan_repo, a.max_creates, from_store, create=dume_create(send, a.requester))
    lines = nc + res["not_checked"] + ap["not_checked"]      # exit 2 when any
    out(intake_line(len(got), _kinds(got), res, " poll=%s polled=%d mapped=%d" % (r["status"], r["new"], r["mapped"]), "apply created=%d" % len(ap["created"])))
    _print_plan(res, out, "not recorded" if closed_rc else "recorded")
    for t, rev in ap["created"]:
        out("created KV row %s stage 0 (rev %s); %s" % (t, rev, OWNER_NOTE))
    for t in res["exists"] + ap["exists"]:
        out("exists: KV row %s, not touched" % t)
    for t in ap["deferred"]:
        out("deferred: ticket %s" % t)
    for x in nc + ap["not_checked"]:
        out(x)
    out("intake: created=%d deferred=%d not_checked=%d" % (len(ap["created"]), len(ap["deferred"]), len(lines)))
    if closed_rc:      # row 2357: the closed log is not set or not writable: the cursor stays where it was
        return closed_rc
    if not ap["transient"] and not res["unread_hit"] and not ap["deferred"]:      # a failed read or write, or an event skipped for an unread KV key, keeps the poll state: the event is read again next run (a create is idempotent)
        state["pr_row"] = {str(k): v for k, v in col.pr_row.items()}
        trig = [e for e in got if e.get("name") in feed.TRIGGERS]
        if a.run_log and trig:      # row 2302: ONE line for a poll that saw a trigger event, written BEFORE the cursor moves; a poll with none writes nothing
            count = {}
            for e in trig:
                feed._bump(count, e["name"])
            try:
                _append_run_log(a.run_log, dict(poll=r["status"], trigger=count, trigger_log=[{k: e.get(k) for k in RUN_LOG_KEYS} for e in trig], ts=now))
            except OSError as e:
                out("NOT CHECKED: the run log %s could not be written (%s), the cursor did not move" % (a.run_log, type(e).__name__))
                return 2
        try:
            tmp = a.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, a.state_file)
        except OSError:
            out("NOT CHECKED: the state file could not be written")
            return 2
    return 2 if lines else 0


def main(argv=None, fetch=None, out=print, clock=time.time, refresh=None, send=None, store_reader=None):
    rc = heartbeat.print_cron_if_asked("feed_events", argv, CHECKOUT, out)      # row 2033
    if rc is not None:
        return rc
    ap = argparse.ArgumentParser(description="W9-4e: one feed run")
    for a in ("--repo", "--db", "--state-file", "--lock-file", "--run-log"):
        ap.add_argument(a)      # required without --kv (checked below)
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; DRY plan only; tower python only")
    ap.add_argument("--events", help="with --kv: json list of Collector events made by the caller")
    ap.add_argument("--apply", action="store_true", help="with --kv: poll events.list (needs --state-file; --repo defaults to --plan-repo) and create the stage 0 KV row of each new ticket through the guarded write, create only; needs the env BIFROST_FEED_INTAKE_LIVE=1, else dry; no cron line with --apply until the owner has set it; dry without it")
    ap.add_argument("--max-creates", type=int, default=kv_intake.DEFAULT_MAX_CREATES, help="with --kv --apply: at most N rows created per run (default 20, below 1 is REFUSED); the rest are deferred and read again next run")
    ap.add_argument("--live-flag", help="with --kv --apply (row 2209): the live switch FILE (regular, not empty, checked each run) and the allow-list gate: FLOOR, label, source set; see the docstring")
    ap.add_argument("--floor", type=int, help="with --live-flag: sets min_number of the entry rule for this run (default: none; with no --entry-config either, the run is NOT CHECKED)")
    ap.add_argument("--entry-config", help="with --live-flag (row 2261): json file with the entry rule, keys min_number (required here or by --floor) and labels (optional); no min_number = NOT CHECKED, nothing sent")
    ap.add_argument("--board-items", help="with --live-flag (row 2371): the board feed json (items.json of the board tick); every open plan issue whose board status is '0 backlog' and that has no ledger row gets a stage 0 row each tick (no cursor, no floor)")
    ap.add_argument("--replay", metavar="N1,N2,...", help="with --kv (row 2261): a one-off list of issue numbers: dry plan (create / exists / refused per number, 0 sent) unless --replay-apply")
    ap.add_argument("--replay-apply", action="store_true", help="with --replay and --live-flag: send one ledger.create per planned number (key ledger-create-N)")
    ap.add_argument("--merge-events", help="with --live-flag: the json list FILE merge_tick reads; a MERGED event of the code repo is added once")
    ap.add_argument("--plan-repo", default="insyncalan/clark-plan", help="the repo whose new issues are tickets, not the polled repo")
    ap.add_argument("--closed-log", help="the closed-by-hand list, one JSON line per closed plan issue (default: closed-by-hand.jsonl next to --run-log)")
    ap.add_argument("--requester", default="poller")
    ap.add_argument("--reset-cursor", metavar="REASON", help="with --kv --apply (row 2237): when the saved last_id has left the 300-event window, move the cursor to the newest id seen ONCE, log one line (old id, new id, reason, time) to --run-log (default STATE.log); REASON is required (1 to 200 printable characters)")
    a = ap.parse_args(argv)
    if a.reset_cursor is not None:
        why = reset_reason_problem(a.reset_cursor)
        if why is None and not ((a.kv and a.apply and not a.events) or (not a.kv and not a.apply and not a.events)):
            why = "is for --kv --apply or the --db path only"
        if why:
            out("REFUSED: --reset-cursor %s, nothing polled, nothing changed" % why)
            return 1
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        return main_kv(a, out, fetch, send, clock, store_reader)
    if a.db:
        out(DB_RETIRED)
        return 2
    out("NOT CHECKED: --kv is required (the SQLite --db path is retired, row 2336), nothing opened, nothing written")
    return 2


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("feed_events", main, os.environ.get("BIFROST_HEARTBEATS")))
