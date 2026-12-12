#!/usr/bin/env python3
"""sweep_tick: the one hourly entry that calls the sweep runner (G11, row 1915). It opens the KV ledger, loads engine/rules/sweep.json, builds the tickets from the rows and calls sweep_runner.run once, for every ticket in scope.

    python3 tools/sweep_tick.py --state-dir DIR [--events FILE] [--apply --state FILE]
    python3 tools/sweep_tick.py --state-dir DIR [--events FILE] --send-outbox FILE --requester ID
    python3 tools/sweep_tick.py --print-cron --state-dir DIR [--events FILE] [--python PATH] [--logs-dir DIR] [--checkout DIR]

CONTROLS: --controls DIR (else env BIFROST_CONTROLS_DIR, else ~/wo/state/bifrost-controls); with controls.live in it, sweep.pause stops the run (one line "sweep paused by <by>: <reason>", exit 0; an unreadable pause file is NOT CHECKED, exit 2; no lock, KV, gather or write) and a held ticket gets no rung and no write (listed on one "sweep held:" line).
DRY (shadow) by default: run(live=False), no writer, nothing written; one line per ticket and a last line
    sweep tick visits=N waiting=N pass=N fail=N not_checked=N would_write=N shadow=True
A fact this tool cannot read is None and is listed NOT CHECKED, never a pass. The KV row has no event log, so the stage clocks of stages 1 to 5 come from --events FILE: a json list of {"ticket": "<n>", "event": "<NAME>", "ts": <whole seconds>} made by the caller (read only, at most MAX_EVENTS_BYTES). Without --events, or when the file is missing, too big, not json, too deeply nested or has bad entries, the stage 1 to 5 tickets (and every ticket with no clock event) are NOT CHECKED, exit 2. Stage 0 counts from the row field `entered` (a whole number of 0 or more) when a tool has written it; none does yet, so stage 0 is NOT CHECKED. Output is bounded (SHOW lines of each kind, a count and the reasons for the rest) unless --verbose. Without a gather or verify passed in, the default ones read ONLY the KV rows: intake_check (stages 0, 1) and branch_exists (the row-<ticket> branch in the stored refs copy STATE/branch-refs.json; absent = NOT CHECKED, never fail); every other gather and verify returns None until a reader exists (each is its own row). With --verbose a `sweep gather <ticket> ...` line is printed per gathered ticket.
The rework row is made "4R" from sub_state. CLOSED BY HAND (row 2166): a ticket listed in STATE/closed-by-hand.jsonl (the feed's list, one json object per line with a ticket) or with the row field closed_by_hand exactly True gets no rung and one line "sweep skipped <ticket>: closed by hand (<file or row field>)"; any other non-empty closed_by_hand on a row is NOT CHECKED with a line and the ticket is swept; a missing or unreadable file is NOT CHECKED, exit 2, and nothing is skipped from it. A gather or verify that raises skips that ticket only. Anything else that raises (the opener, the rows, the runner) is NOT CHECKED, exit 2, never a traceback.
LIVE needs --apply AND --state FILE (a json file of the keys already written) AND an explicit ALLOWED list (row 2198: --allowed act:NAME,log:NAME, or a non-empty ALLOWED in this file); a missing --state or ALLOWED is NOT CHECKED, exit 2, nothing written; --state-dir has no default (argparse refuses a run without it); no flag = dry. Writes go only through guard.write of the one opened ledger, once per key ticket:hour:kind:value; ALLOWED lists the writes that may happen, an item it does not cover is listed NOT CHECKED and not written (ALLOWED ships empty).
KILL SWITCH: the file STATE/sweep-tick.off or the env BIFROST_SWEEP_OFF set to anything but unset, empty or the exact word 0 (it fails closed: true, yes, on, " 1" all kill) forces dry for that run even with --apply; it is read FIRST, so with it set no --state file is read or created (the lock file is still created by flock).
FIELD NOT RULED: the row field `sweep` that an allowed write sets is an invented default (one marker per ticket); ALLOWED ships EMPTY so nothing is written; it needs a ruling and an owner.
Even a dry run creates STATE/sweep-tick.lock (a local file). A state dir the run cannot write is NOT CHECKED, exit 2.
LOCK: a non-blocking flock on STATE/sweep-tick.lock; a held lock = one line, exit 0, the KV is not opened.
Exit 0 = swept (or lock held, or nothing in scope), 1 = REFUSED before anything ran (bad arguments, --state-dir not a folder, --state not a json object file: also too big, too deeply nested or not a regular file), 2 = anything NOT CHECKED (KV not reachable, an unread gather, a missing clock, a failed write). No fallback store: an unreachable KV is exit 2.
RED MARKER (row NEW-N11c): --board-outbox FILE (never in the cron line). Without it, or without --apply (row 2190: a dry run makes no file but the lock), a failed Build rung with the fail event BUILD_STOPPED prints `sweep marker would queue red <ticket>` and no file is opened. With it, with --apply and with no kill switch (read first) the orders are queued into that outbox FILE only (key BOARD_SET:<ticket>:marker:<value>:<seq>, a rerun is the same row), one `clear` per ticket whose newest marker order in the file is red and that left Build; last line `sweep markers orders=N queued=N shadow=<bool>`; the LAST line of the run then ends `kv_shadow=True outbox_queued=N` (and `outbox_sent=N` for --send-outbox), what was really written, in place of `shadow=True` (row 2167). The KV is not written, nothing is sent (tools/board_apply.py --marker-field sends). A file that cannot be used: one `NOT CHECKED: --board-outbox <reason>`, exit 2; a failed queue: `NOT CHECKED: ticket T: marker order not queued (<reason>)`.
--print-cron prints two lines and writes nothing; the line carries --events (default STATE/sweep-events.json) and never --apply, --state, --send-outbox or --requester.
FLAG MESSAGES (row NEW-N11b): the failed rungs become messages (engine/bifrost/sweep_flags.py). The tool records the gather data of each ticket for the intake flags. When the report has a fail, BEFORE the summary line it prints one line per message "sweep flag would send to <to>: <text>" (the text cut at 300) and "sweep flags messages=N sent=0 shadow=True", and sends nothing. It sends only when a person types the live line `--send-outbox FILE --requester ID` (never printed by --print-cron; one without the other is NOT CHECKED, exit 2; a bad --requester is REFUSED, exit 1): each message is one notifier.notify with the sender ready_fix_tick.wo_sender(ID), and the line is "sweep flags messages=N sent=N duplicate=N failed=N no_lead=N invalid=N shadow=False". FILE is any outbox file; a folder, a FIFO, a symlink, a file that is not sqlite, a folder that is not there or cannot be written, or a locked file is "NOT CHECKED: --send-outbox <reason>", exit 2, nothing sent. The kill switch (STATE/sweep-tick.off or BIFROST_SWEEP_OFF, the rule above) covers the send even without --apply: "sweep tick: kill switch set, flags not sent", no file opened, no sender called, the would-send lines still print. A failed send, a message with no recipient and a blank reason or deadline are each listed NOT CHECKED, exit 2; a pending sweep note of the same Dubai day is sent again, one of an earlier day is only counted. --apply and --send-outbox are independent; the send writes nothing to the KV and ALLOWED stays empty.
SWEEP.JSON is checked on load (rows 2167, 2190): rungs a non-empty list of objects with text gather, verify and act and no two with the same stage and hour, clocks an object of lists of names, stage a whole number or "4R", hour a whole number or {every: a whole number above 0, from: a whole number of 0 or more}, skip a non-empty list of known names (closed_by_hand); a file that is not so is one `NOT CHECKED: sweep.json: <why>`, exit 2, nothing swept. A verify that returns anything but True, False or None is NOT CHECKED for that ticket; a pause file that raises RecursionError is NOT CHECKED, counted as paused. A KeyboardInterrupt or SystemExit is not caught: it stops the run.
LIMIT: not run against the live KV; the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import fcntl
import json
import os
import re
import shlex
import sqlite3
import stat
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
import exit_tick  # noqa: E402  (the one copy of _load and safe_line)
from bifrost import controls, file_age, intake_check, kv_ledger, notifier, red_marker, sweep_flags, sweep_readers, sweep_runner  # noqa: E402
from release import in_tag  # noqa: E402

CRON_MINUTE = 17     # off the feed's 3,8,13 and the merge tick's 2-57/5 (every 5 minutes)
GIT = subprocess      # the one way git is run (in_tag.check_tag); a test swaps it
ALLOWED = frozenset()      # writes the live run may make, as "act:<name>", "log:<name>"; a "fail" item is never written
KILL_ENV = "BIFROST_SWEEP_OFF"
CLOSED_FILE = "closed-by-hand" + ".jsonl"      # the feed's list of plan issues closed by hand, in the state dir; READ ONLY here (the feed writes it), so the name is joined: the heartbeat file map counts quoted names as writes
KNOWN_SKIPS = ("closed_by_hand",)
SHOW = 50      # ticket lines printed per kind without --verbose
MAX_EVENTS_BYTES = 8 * 1024 * 1024
MAX_STAMP = 10 ** 11      # the bound of stage_events._stamp: a larger number is no time
MAX_STATE_BYTES = 1024 * 1024
MAX_BOX_BYTES = 64 * 1024 * 1024      # --board-outbox: a larger file is not opened
MAX_REQUESTER = 64
COMMENTS_MAX_AGE = 180 * 60      # row 2208: issue-comments.json older than this is NOT CHECKED: 3 times the hourly writer (tools/sweep_comments.py, minute 41)
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def tickets_from_rows(rows, events=None, closed=(), now=None, info=None, require_entered=False):
    """PURE. ({ticket: sweep ticket dict}, [NOT CHECKED line]) from {ticket: KV row}. stage = the engine stage, "4R" for sub_state rework; events = {ticket: [{event, ts}]} (none = no stage clock); entered = the row field of that name when a whole number of 0 or more; closed_by_hand = in `closed` or exactly True on the row (any other non-empty value is a NOT CHECKED line and the ticket is swept). require_entered (row 2233, the sweep passes True): a row with no valid entered (none, not a whole number, a bool, negative, after `now`) is a NOT CHECKED line and no ticket. The other callers (the events producer, the comments reader, the backfill planner) read the stage only and keep False."""
    out, notes = {}, []
    for t in sorted(rows, key=lambda x: (len(x), x)):
        r = rows[t]
        if require_entered and (not isinstance(t, str) or not re.fullmatch(r"[1-9][0-9]*", t, re.A)):      # row 2190 (the sweep only; the other callers read every key as before): a ticket is a whole number without a leading zero ("12.5", "row-12", "012", " 12" are no ticket)
            notes.append("NOT CHECKED: row key %s is not a ticket number, the row is not swept" % ascii(t)[:40])
            continue
        if not isinstance(r, dict):
            notes.append("NOT CHECKED: ticket %s: row is not an object (%s)" % (t, type(r).__name__))
            continue
        try:
            st = kv_ledger.row_engine_stage(r, t)[0]
        except (kv_ledger.NotChecked, ValueError) as e:      # a huge int stage raises ValueError: that ticket only
            notes.append("NOT CHECKED: %s" % (e if isinstance(e, kv_ledger.NotChecked) else "ticket %s: stage cannot be read (%s)" % (t, type(e).__name__)))
            continue
        if r.get("sub_state") == "rework":
            st = "4R"
        cbh = r.get("closed_by_hand")
        if cbh is not None and cbh != "" and cbh is not True:
            notes.append("NOT CHECKED: ticket %s: closed_by_hand is not exactly True (%s), the ticket is swept" % (t, type(cbh).__name__))
        ent = r.get("entered")
        bad = entered_why(ent, now) if require_entered else None      # row 2233: fail closed, a row with no valid entered is no ticket for the sweep (no event, order or count)
        if bad:
            notes.append("NOT CHECKED: ticket %s: %s" % (t, bad))
            continue
        evs = list((events or {}).get(t, []))
        if st != 0 and evs:
            evs, why, _ = fresh_events(t, evs, ent, now)
            if why:
                notes.append("NOT CHECKED: ticket %s: %s" % (t, why))
        evs = [{"event": e["event"], "ts": e["ts"]} for e in evs]
        out[t] = {"stage": st, "events": evs, "entered": ent if isinstance(ent, int) and not isinstance(ent, bool) and ent >= 0 else None,
                  "closed_by_hand": cbh is True or t in closed}
    return out, notes


def closed_of(path):
    """-> ({ticket}, [why]) from the feed's closed-by-hand.jsonl (one json object per line, "ticket" a whole number above 0, as a number or as ASCII digits without a leading zero). A file that is missing or cannot be read gives no ticket and a why (never "no closes"); a line that is no object with a ticket is counted in a why."""
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode):
            return set(), ["not a regular file, nothing is skipped from it"]
        if st.st_size > MAX_EVENTS_BYTES:
            return set(), ["larger than %d bytes, nothing is skipped from it" % MAX_EVENTS_BYTES]
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return set(), ["missing, nothing is skipped from it"]
    except (OSError, ValueError) as e:
        return set(), ["not readable (%s), nothing is skipped from it" % type(e).__name__]
    got, bad = set(), 0
    for ln in text.splitlines():
        if not ln.strip():
            continue
        try:
            o = json.loads(ln)
        except (ValueError, RecursionError):
            bad += 1
            continue
        t = o.get("ticket") if isinstance(o, dict) else None
        if isinstance(t, int) and not isinstance(t, bool) and t > 0:
            got.add(str(t))
        elif isinstance(t, str) and re.fullmatch(r"[1-9][0-9]*", t.strip(), re.A):
            got.add(t.strip())
        else:
            bad += 1
    return got, ["%d lines are not a json object with a ticket and were skipped" % bad] if bad else []


def kill_on(env):
    """The env kill switch fails CLOSED: unset, empty or the exact word 0 is off; any other value is on."""
    v = env.get(KILL_ENV)
    return v is not None and v != "" and v != "0"


def _whole(v, low=0):
    return isinstance(v, int) and not isinstance(v, bool) and v >= low


def sweep_why(sw):
    """-> None when sweep.json has the shape the runner needs, else why not (a bad shape would switch checks off silently)."""
    if not isinstance(sw, dict):
        return "not a json object"
    rungs = sw.get("rungs")
    if not isinstance(rungs, list) or not rungs:
        return "rungs is not a non-empty list"
    for i, r in enumerate(rungs):
        if not isinstance(r, dict):
            return "rung %d is not an object" % i
        if not (_whole(r.get("stage"), -10**9) or r.get("stage") == "4R"):
            return "rung %d: stage is not a whole number or 4R" % i
        h = r.get("hour")
        if not (_whole(h, -10**9) or isinstance(h, dict) and _whole(h.get("every"), 1) and _whole(h.get("from"))):
            return "rung %d: hour is not a whole number or {every: a whole number above 0, from: 0 or more}" % i
    seen = set()
    for i, r in enumerate(rungs):
        for k in ("gather", "verify", "act"):
            if not isinstance(r.get(k), str) or not r.get(k):
                return "rung %d: %s is not text" % (i, k)
        key = json.dumps([r["stage"], r["hour"]], sort_keys=True)
        if key in seen:
            return "rung %d: the same stage and hour as an earlier rung (it would run twice)" % i
        seen.add(key)
    cl = sw.get("clocks")
    if not isinstance(cl, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in cl.values()):
        return "clocks is not an object of lists of event names"
    sk = sw.get("skip")
    if not isinstance(sk, list) or not sk or any(x not in KNOWN_SKIPS for x in sk):
        return "skip is not a non-empty list of known names"
    return None


def _stamp(v):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < MAX_STAMP


def entered_why(ent, now=None):
    """Row 2233, PURE. None when `ent` is a usable stage entry (a whole number of 0 up to MAX_STAMP, no bool, not after `now` when given), else the reason."""
    if ent is None:
        return "the row has no entered, no clock"
    if not _stamp(ent):
        return "the row's entered is not a whole number of 0 up to the limit, no clock"
    if isinstance(now, int) and not isinstance(now, bool) and ent > now:
        return "the row's entered (%d) is after now (%d), no clock" % (ent, now)
    return None


def fresh_events(t, evs, ent, now=None):
    """PURE (rows 2168 and 2233, fail closed). (the events whose file entry is current, why or None, False: the third value is kept for the callers, there is no LIMIT any more). The file entry carries `entered` (the stage entry its ts is) and `written` (when the file was made): the marker (row 2168). An entry is current only when both are whole numbers of 0 up to MAX_STAMP (no bool, no NaN, no text), neither is after `now` (when given), and neither is before the row's stage entry `ent` (never the row ts). An entry without the marker, and a row without a usable `ent`, are NOT CHECKED (row 2233: the old LIMIT is gone). One reason for the ticket, no entry kept."""
    why = entered_why(ent, now)
    if why:
        return [], why, False
    for e in evs:
        en, wr = e.get("entered"), e.get("written")
        if not (_stamp(en) and _stamp(wr)):
            return [], "the events file entry has no usable entered and written (whole numbers), no clock", False
        if now is not None and max(en, wr, ent) > now:
            return [], "a stage entry or events file time is after now (%d), no clock" % now, False
        if min(en, wr) < ent:
            return [], "the events file entry is older than the row's stage entry (%d), no clock" % ent, False
    return list(evs), None, False


def limit_out(line):
    """The LIMIT line goes to stderr, not to the tool's own output: the main tests of the sweep and of build_results compare that output line for line (R4), so it must not carry a new line."""
    print(exit_tick.safe_line(line), file=sys.stderr)


def pr_of(row):
    """The PR number a KV row holds: row["pr"], gh_state.pr and live_gates.pr. A value that is absent (None, or no such key) is not there; a value that is there must be a whole number above 0 (not a bool), else the row is malformed = not read (None).
    One number, or the same number in several places, is that PR; two different numbers = not read: the row does not say which PR is meant."""
    if not isinstance(row, dict):
        return None
    vals = [row.get("pr")]
    for k in ("gh_state", "live_gates"):
        vals.append(row[k].get("pr") if isinstance(row.get(k), dict) else None)
    got = set()
    for v in vals:
        if v is None:
            continue
        if not (isinstance(v, int) and not isinstance(v, bool) and v > 0):
            return None      # a malformed value is a conflict with the rest, never ignored
        got.add(v)
    return got.pop() if len(got) == 1 else None


def build_results_of(path):
    """-> (the results object {ticket: entry}, None) or (None, why); why "missing" when the file is not there. One read with exit_tick._load (regular file only, at most exit_tick.MAX_INPUT bytes)."""
    try:
        v = exit_tick._load(path)
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        return None, "%s: %s" % (type(e).__name__, e)
    if not isinstance(v, dict):
        return None, "not a json object"
    return v, None


def _head_of(row):
    gs = row.get("gh_state") if isinstance(row, dict) else None
    h = gs.get("head_sha") if isinstance(gs, dict) else None
    return h if isinstance(h, str) else None


def default_gather(rows, facts, build_results=None, kv=None, cut=None, repo=None, run=None, queue_read=None, refs=None, comments=None, clocks=None, reasons=None):
    """The real gather of a shadow run: -> gather(name, ticket) reading ONLY the KV rows (no GitHub, no file, no write). Returns exactly the facts the existing rungs read that a row holds:
    intake_check = intake_check.kv_decide for the ticket (flags, not_checked); branch_exists = sweep_readers.branch_data of `refs` (the stored Dum-E copy of the repo refs, read once by the caller: a json object whose keys are branch names; PROPOSED shape, row 2129) for the branch "row-<ticket>": there = True; not there = None = NOT CHECKED, never False (ticket AP3, PM ruling Q2); no copy, one that is not an object, or an empty one (an empty copy is not a read) = None too. A row that names its PR twice with two numbers, or with a malformed value, is None too (contradictory row). No gh call.
    build_progress = sweep_readers.build_data of the entry of `build_results` ({ticket: entry}, read once by the caller; None = no file) for the ticket, with the sweep clock `clocks` ({ticket: (hour, since)}, row 2153; a ticket with none, or no `clocks`, is judged as before) and the row's head; checks = sweep_readers.checks_data of the row (gh_state.head_sha and row["qa"]).
    merge_queue = sweep_readers.queue_data of a FRESH `kv.get(ticket)` plus pr_of; queued/queue_reason = sweep_readers.queue_state of `queue_read(pr)` (an injected reader of the stored Dum-E checks copy of the PR head; None or a failing reader = NOT CHECKED, never not queued); cut = sweep_readers.cut_data of the `cut` object (the --cut file, read once by the caller), the row and `repo`, git only through in_tag.check_tag with `run`, at most one call per ticket.
    donecheck = sweep_readers.donecheck_data of the stored `comments` ({"version": 2, "comments": {ticket: [{"author", "created_at", "body"}, ...]}}, the v2 envelope of tools/sweep_comments.py, read once by the caller from --comments; no gh call); no stored copy of the ticket = None.
    Anything else is None = not read = NOT CHECKED. A line per gathered ticket is appended to `facts`."""
    def gather(name, t):
        if name == "intake_check":
            flags, nc, _ = intake_check.kv_decide(rows, tickets=[t])
            data = {"flags": [f for f in flags if str(f.get("ticket")) == t], "not_checked": nc}
            facts.append("sweep gather %s intake_check flags=%d not_checked=%d" % (t, len(data["flags"]), len(nc)))
            return data
        if name == "branch_exists":
            pr = pr_of(rows.get(t))
            r = rows.get(t)
            vals = ([r.get("pr")] + [r[k].get("pr") for k in ("gh_state", "live_gates") if isinstance(r.get(k), dict)]) if isinstance(r, dict) else []
            data = sweep_readers.branch_data(refs, t, pr, pr_conflict=pr is None and any(v is not None for v in vals))
            if data is not None:
                facts.append("sweep gather %s branch_exists branch=%s exists=%s pr=%s" % (t, data["branch"], "yes" if data["branch_exists"] else "no", "-" if pr is None else pr))
            return data
        if name == "build_progress":
            data = sweep_readers.build_data(build_results.get(t), (clocks or {}).get(t), _head_of(rows.get(t))) if isinstance(build_results, dict) else None
            if data is not None:
                facts.append("sweep gather %s build_progress count=%d last=%s" % (t, data["count"], "-" if data["last"] is None else data["last"]))
            return data
        if name == "checks":
            data = sweep_readers.checks_data(rows.get(t))
            if data is not None:
                facts.append("sweep gather %s checks head=%s results=%d" % (t, data["head"][:8], len(data["results"])))
            return data
        if name == "merge_queue":
            try:
                got = kv.get(t) if kv is not None else None
            except Exception:      # noqa: BLE001  (a failed read is not read)
                return None
            pr = pr_of(got[0]) if isinstance(got, tuple) and len(got) == 2 and isinstance(got[0], dict) else None
            data = sweep_readers.queue_data(got)
            if data is None:
                return None
            data["pr"] = pr
            in_lane = data["stage"] == 4 or data["stage"] == "4R"
            if in_lane and queue_read is not None and pr is not None:
                try:
                    qd = queue_read(pr)
                except Exception:      # noqa: BLE001  (a failed read is not read)
                    qd = None
                data = dict(sweep_readers.queue_data(got, qd), pr=pr)
            elif in_lane and queue_read is not None:
                data["queue_reason"] = "no PR"
            line = "sweep gather %s merge_queue stage=%s pr=%s" % (t, data["stage"], "-" if pr is None else pr)
            if in_lane:      # a PR that left stage 4 is not judged by the queue: no queue words, no queue read
                line += " " + sweep_readers.queue_words(data)
            facts.append(line)
            return data
        if name == "cut":
            if t not in seen:
                w = []
                seen[t] = sweep_readers.cut_data(cut, t, rows.get(t), repo, lambda r, tag, rp: in_tag.check_tag(r, tag, rp, run=run or GIT), why=w)
                if w and isinstance(reasons, dict):
                    reasons[("gather", "cut", t)] = w[0]      # row 2326
                if seen[t] is not None:
                    facts.append("sweep gather %s cut tag=%s in_tag=%s" % (t, seen[t]["tag"], "yes" if seen[t]["in_tag"] else "no"))
            return seen[t]
        if name == "donecheck":
            data = sweep_readers.donecheck_data(t, comments, (rows.get(t) or {}).get("entered") if isinstance(rows.get(t), dict) else None)
            if data is not None:
                facts.append("sweep gather %s donecheck verdict=%s" % (t, data["verdict"] or "none"))
            return data
        return None
    seen = {}
    return gather


def default_verify(name, t, data):
    """The real verify of a shadow run: intake_clean = intake_check.clean (a flag is False, anything not checked is None); branch_exists = the gathered bool; movement = sweep_readers.movement; blocking_checks_have_result = sweep_readers.blocking_verdict (False or None, never True); every other verify: None = no verdict."""
    if name == "intake_clean":
        return intake_check.clean(data)
    if name == "branch_exists":
        v = data.get("branch_exists") if isinstance(data, dict) else None
        return v if isinstance(v, bool) else None
    if name == "movement":
        return sweep_readers.movement(data)
    if name == "blocking_checks_have_result":
        return sweep_readers.blocking_verdict(data)
    if name == "left_stage":
        return sweep_readers.left_stage(data)
    if name == "not_left_out_of_a_cut":
        return sweep_readers.not_left_out_of_a_cut(data)
    if name == "done_check_passes":
        return sweep_readers.donecheck_verdict(data)
    return None


def recording(g, store):
    """-> a gather that keeps the data of intake_check by ticket in `store` (a None records nothing; a raise passes through to `safe`)."""
    def rec(name, t):
        d = g(name, t)
        if name == "intake_check" and d is not None:
            store[t] = d
        return d
    return rec


def requester_why(r):
    """-> None when r is a good requester id, else why not."""
    if not isinstance(r, str) or not r.strip():
        return "is empty"
    if _CTRL.search(r):
        return "has a newline or a control character"
    if len(r) > MAX_REQUESTER:
        return "is longer than %d characters" % MAX_REQUESTER
    return None


def open_outbox_safe(path):
    """-> (con, None) or (None, why). The path is checked with lstat first (a FIFO is never opened); a probe read finds a file that is not sqlite or is locked; never a traceback."""
    probe = None
    try:
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            st = None
        if st is not None:
            if stat.S_ISLNK(st.st_mode):
                return None, "is a symlink"
            if stat.S_ISDIR(st.st_mode):
                return None, "is a folder"
            if not stat.S_ISREG(st.st_mode):
                return None, "is not a regular file"
            if not os.access(path, os.R_OK | os.W_OK):
                return None, "cannot be written"
        else:
            parent = os.path.dirname(os.path.abspath(path))
            if not os.path.isdir(parent):
                return None, "is in a folder that does not exist"
            if not os.access(parent, os.W_OK | os.X_OK):
                return None, "is in a folder that cannot be written"
        probe = sqlite3.connect(path, timeout=2, uri=False)
        probe.execute("PRAGMA schema_version").fetchall()
        probe.close()
        probe = None
        return notifier.open_outbox(path), None
    except sqlite3.OperationalError as e:
        return None, "is locked" if "locked" in str(e) else "cannot be opened (OperationalError)"
    except sqlite3.DatabaseError:
        return None, "is not a sqlite database"
    except (OSError, ValueError) as e:
        return None, "cannot be opened (%s)" % type(e).__name__
    finally:
        if probe is not None:
            probe.close()


def _once_sent(con, m):
    prefix = "NOTIFY:%s:%s:%s:" % (m["ticket"], str(m["to"]).strip(), m["key"])
    for (k,) in con.execute("SELECT idem_key FROM outbox WHERE kind = 'NOTIFY' AND ticket = ? AND status = 'sent'", (str(m["ticket"]),)):
        if k.startswith(prefix) and ":" not in k[len(prefix):]:
            return True
    return False


def _has_to(m):
    return isinstance(m.get("to"), str) and bool(m["to"].strip())


def _pending(con, day, skip, held):
    """-> ([message of a pending sweep note of this Dubai day], earlier-day count). A held ticket's note is left alone."""
    mine, old = [], 0
    for r in con.execute("SELECT ticket, idem_key, payload FROM outbox WHERE kind = 'NOTIFY' AND status = 'pending' ORDER BY id").fetchall():
        k = r[1]
        if ":sweep-" not in k:
            continue
        if k.rsplit(":", 1)[1] != day:
            old += 1
            continue
        try:
            p = json.loads(r[2])
            lead = str(p["lead"]).strip()
            pre = "NOTIFY:%s:%s:" % (r[0], lead)
            if not k.startswith(pre) or k in skip or str(r[0]) in held:
                continue
            mine.append({"ticket": r[0], "to": lead, "reason": p["reason"], "deadline": p["deadline"], "key": k[len(pre):-len(day) - 1], "once": False})
        except (ValueError, KeyError, TypeError):
            continue
    return mine, old


def send_flags(con, msgs, now, sender, held, out):
    """Each message through notifier.notify. -> (counts line, rc). A once message already sent on any day is a duplicate; the pending sweep notes of this Dubai day are tried again; the earlier-day ones are counted."""
    day = notifier._day(now)
    c = {"sent": 0, "duplicate": 0, "failed": 0, "no_lead": 0, "invalid": 0}
    rc = 0
    skip = {"NOTIFY:%s:%s:%s:%s" % (m["ticket"], str(m["to"]).strip(), m["key"], day) for m in msgs if _has_to(m)}
    retry, old = _pending(con, day, skip, held)
    for m in msgs + retry:
        if m.get("once") and _has_to(m) and _once_sent(con, m):
            c["duplicate"] += 1
            continue
        try:
            st = notifier.notify(con, {"ticket": m["ticket"], "reason": m["reason"], "lead": m["to"] if _has_to(m) else None}, now, sender, deadline=m["deadline"], key=m["key"])["status"]
        except Exception:      # noqa: BLE001  (one message that raises is listed, the rest go on)
            st = "failed"
        c[st] = c.get(st, 0) + 1
        who = "ticket %s: flag %s" % (m["ticket"], m["key"])
        if st == "failed":
            out("NOT CHECKED: %s not sent to %s" % (who, m["to"]))
            rc = 2
        elif st == "no_lead":
            out("NOT CHECKED: %s has no recipient" % who)
            rc = 2
        elif st == "invalid":
            out("NOT CHECKED: %s is invalid (a blank reason or deadline)" % who)
            rc = 2
    if old:
        out("NOT CHECKED: %d sweep notes of an earlier day are still pending" % old)
        rc = 2
    line = "sweep flags messages=%d sent=%d duplicate=%d failed=%d no_lead=%d invalid=%d shadow=False" % (len(msgs) + len(retry), c["sent"], c["duplicate"], c["failed"], c["no_lead"], c["invalid"])
    return line, rc, bool(msgs or retry), c["sent"]


def _guarded(sender):
    def send(to, text, key):
        if not isinstance(to, str) or not to.strip():
            raise ValueError("no recipient")
        return sender(to, text, key)
    return send


def flag_part(a, rep, rows, recorded, held, t_now, out):
    """The flag lines, printed before the summary line. -> rc (2 when anything is NOT CHECKED)."""
    live = a.send_outbox is not None
    if live:
        a.outbox_sent = 0
    fails = sum(1 for i in rep["items"] if i["rung"] is not None and i["result"] == "fail")
    rc = 0
    if live and a.kill_send:
        out("sweep tick: kill switch set, flags not sent")
        live = False
    msgs = []
    if fails:
        msgs, nc = sweep_flags.messages(rep, rows, recorded)
        for ln in nc:
            out(ln)
        rc = 2 if nc else 0
    if not live:
        for m in msgs:
            if _has_to(m):
                out("sweep flag would send to %s: %s" % (m["to"].strip(), sweep_flags._clean(notifier._text(m["ticket"], m["reason"], m["deadline"]))))
            else:
                out("NOT CHECKED: ticket %s: flag %s has no recipient" % (m["ticket"], m["key"]))
                rc = 2
        if fails:
            out("sweep flags messages=%d sent=0 shadow=True" % len(msgs))
        return rc
    sender = a.sender_override
    if sender is None:
        try:
            if HERE not in sys.path:
                sys.path.insert(0, HERE)
            import ready_fix_tick
            sender = ready_fix_tick.wo_sender(a.requester)
        except Exception as e:      # noqa: BLE001
            out("NOT CHECKED: --send-outbox the sender is not available (%s)" % type(e).__name__)
            return 2
    con, why = open_outbox_safe(a.send_outbox)
    if con is None:
        out("NOT CHECKED: --send-outbox %s" % why)
        return 2
    try:
        line, src, any_, a.outbox_sent = send_flags(con, msgs, t_now, _guarded(sender), held, out)
    except sqlite3.Error as e:
        out("NOT CHECKED: --send-outbox cannot be read (%s)" % type(e).__name__)
        return 2
    finally:
        con.close()
    if any_ or fails:
        out(line)
    return max(rc, src)


def cron_lines(a):
    logs = a.logs_dir or os.path.join(a.state_dir, "logs")
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs), cron_line(a, logs)]


def cron_line(a, logs=None):
    logs = logs or a.logs_dir or os.path.join(a.state_dir, "logs")
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "sweep_tick.py")
    ev = a.events or os.path.join(a.state_dir, "sweep-events.json")
    cmd = "%s %s --state-dir %s --events %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.state_dir), shlex.quote(ev))
    if getattr(a, "build_results", None):
        cmd += " --build-results %s" % shlex.quote(a.build_results)
    for flag, val in (("--cut", getattr(a, "cut", None)), ("--repo", getattr(a, "repo", None))):
        if val:
            cmd += " %s %s" % (flag, shlex.quote(val))
    return "%d * * * * flock -n %s %s >> %s 2>&1" % (CRON_MINUTE, shlex.quote(os.path.join(a.state_dir, "sweep-tick.cron.lock")), cmd, shlex.quote(os.path.join(logs, "sweep-tick.out")))


def lock(state_dir):
    path = os.path.join(state_dir, "sweep-tick.lock")
    if os.path.lexists(path) and not stat.S_ISREG(os.stat(path).st_mode):      # a FIFO would block the open for ever
        raise NotADirectoryError("%s is not a regular file" % path)
    f = open(path, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def item_key(w, hour):
    for kind in ("act", "log", "fail"):
        if kind in w:
            v = w[kind]
            if kind == "fail" and isinstance(v, dict):
                v = v.get("event") or v.get("job")
            return kind, str(v), "%s:%s:%s" % (w["ticket"], hour, v)
    return None, None, None


class Writer:
    """The only write path: guard.write of the one opened ledger. Once per key (the state file); an item ALLOWED does not cover raises, and the runner lists it NOT CHECKED."""
    def __init__(self, kv, state_path, hours, allowed=None):
        self.kv, self.path, self.hours = kv, state_path, hours
        self.allowed = ALLOWED if allowed is None else allowed
        self.done, why = read_json(state_path, MAX_STATE_BYTES)
        if why or not isinstance(self.done, dict):
            raise ValueError("--state file not read: %s" % why)

    def write(self, w):
        kind, val, key = item_key(w, self.hours.get(w["ticket"]))
        if kind is None or kind == "fail" or "%s:%s" % (kind, val) not in self.allowed:
            raise ValueError("not an allowed write")
        if key in self.done:
            return
        got = self.kv.get(w["ticket"])
        if got is None:
            raise ValueError("no row")
        new = dict(got[0])
        new["sweep"] = {"kind": kind, "name": val, "hour": self.hours.get(w["ticket"])}
        self.kv._run(self.kv.guard.write(self.kv.b, str(w["ticket"]), new, by=self.kv.by, cmd="sweep-tick " + key, mode="update", last=got[1], old=got[0], reason="sweep tick " + key, log_path=self.kv.log_path))
        self.done[key] = True
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(self.done, f, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:      # row 2233: a failed state write leaves the earlier file as it was and no half file
            self.done.pop(key, None)
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


_ITEM = re.compile(r"\A(act|log):[A-Za-z0-9_.-]{1,80}\Z")


def allowed_of(text):
    """Row 2198. -> (frozenset of "act:<name>"/"log:<name>", None) or (None, why). The list is the --allowed text when given, else the ALLOWED of this file; an empty list, a blank item or an item of another form is NOT CHECKED: a live run has no implicit allow."""
    if text is None:
        got = frozenset(ALLOWED)
        return (got, None) if got else (None, "--apply needs an explicit ALLOWED list (--allowed act:NAME,log:NAME; the ALLOWED of this file is empty)")
    items = [x.strip() for x in text.split(",")]
    bad = [x for x in items if not _ITEM.match(x)]
    if bad or not items:
        return None, "--allowed item %r is not act:<name> or log:<name>" % (bad[0] if bad else text)
    return frozenset(items), None


def line_of(it):
    if it["rung"] is None:
        return "sweep %s stage %s hour %s waiting" % (it["ticket"], it["stage"], it["hour"])
    return "sweep %s stage %s hour %s rung %s %s" % (it["ticket"], it["stage"], it["hour"], it["rung"]["gather"], it["result"])


def read_json(path, limit):
    """-> (value, None) or (None, why); why "missing" when the file is not there. Read only, at most `limit` bytes, a too deep nesting is a why, never a traceback."""
    try:
        st = os.stat(path)
        if not stat.S_ISREG(st.st_mode):      # a FIFO or a device would block the open for ever, with the lock held
            return None, "not a regular file"
        if st.st_size > limit:
            return None, "larger than %d bytes" % limit
        with open(path) as f:
            return json.load(f), None
    except FileNotFoundError:
        return None, "missing"
    except RecursionError:
        return None, "too deeply nested"
    except (OSError, ValueError, MemoryError) as e:
        return None, "not readable json (%s)" % type(e).__name__


def events_from_file(path):
    """-> ({ticket: [{event, ts}]}, [why]); a bad entry is counted, not guessed."""
    if os.path.islink(path):      # row 2233: a symlink is never followed, the file is NOT CHECKED
        return {}, ["a symbolic link, not read"]
    v, why = read_json(path, MAX_EVENTS_BYTES)
    if why is not None:
        return {}, [why]
    if not isinstance(v, list):
        return {}, ["not a json list"]
    out, bad = {}, 0
    marked = any(isinstance(e, dict) and ("entered" in e or "written" in e) for e in v)      # row 2168: a file made by the producer that writes them
    if v and not marked:      # row 2233: an unmarked file (the old producers) is NOT CHECKED whole, never read
        return {}, ["unmarked file: no entry carries entered or written, NOT CHECKED whole"]
    for e in v:
        if isinstance(e, dict) and isinstance(e.get("ticket"), (str, int)) and not isinstance(e.get("ticket"), bool) and isinstance(e.get("event"), str) and isinstance(e.get("ts"), int) and not isinstance(e.get("ts"), bool) and e["ts"] >= 0:
            out.setdefault(str(e["ticket"]).strip(), []).append(dict({"event": e["event"], "ts": e["ts"]}, **({k: e[k] for k in ("entered", "written") if k in e} or ({"entered": None} if marked else {}))))      # raw: fresh_events judges them; a bare entry in a marked file is NOT CHECKED
        else:
            bad += 1
    return out, ["%d events skipped (each needs a ticket, an event name and a whole ts of 0 or more)" % bad] if bad else []


def state_usable(path):
    """Row 2198, read only. True when prep_state would accept the --state file: a json object, or a missing file in a folder that is there and writable."""
    v, why = read_json(path, MAX_STATE_BYTES)
    if why == "missing":
        d = os.path.dirname(os.path.abspath(path))
        return os.path.isdir(d) and os.access(d, os.W_OK)
    return why is None and isinstance(v, dict)


def prep_state(path, out):
    """-> None when the state file is a json object (created as {} when missing), else the exit code (1 refused, 2 not checked)."""
    v, why = read_json(path, MAX_STATE_BYTES)
    if why is not None and why != "missing" or why is None and not isinstance(v, dict):
        out("REFUSED: --state %s is not a json object file" % path)
        return 1
    if why == "missing":
        try:
            with open(path, "w") as f:
                f.write("{}")
        except OSError as e:
            out("NOT CHECKED: --state %s cannot be created: %s" % (path, type(e).__name__))
            return 2
    return None


def main(argv=None, opener=None, gather=None, verify=None, now=None, out=print, env=None, events=None, sender=None):
    env = os.environ if env is None else env
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--state")
    ap.add_argument("--allowed", help="row 2198: the writes a live run may make, comma separated act:<name> / log:<name>; live (--apply) needs this or a non-empty ALLOWED in this file, else NOT CHECKED, exit 2, nothing written")
    ap.add_argument("--events", help="a json list of {ticket, event, ts}: the stage clocks (made by the caller)")
    ap.add_argument("--build-results", help="--build-results FILE: the named-test results of the Build tickets (default STATE/build-results.json)")
    ap.add_argument("--refs", help="--refs FILE: the stored Dum-E copy of the repo refs, a json object keyed by branch name (default STATE/branch-refs.json); branch_exists reads row-<ticket> in it")
    ap.add_argument("--comments", help="--comments FILE: the stored issue comments, a json object {ticket: [comment body, ...]} (default STATE/issue-comments.json; never in the cron line)")
    ap.add_argument("--cut", help="--cut FILE: the cut file of tools/cut_run.py (a stage 5 ticket is read against it)")
    ap.add_argument("--repo", help="--repo DIR: the git checkout that holds the cut tag")
    ap.add_argument("--verbose", action="store_true", help="print every ticket line (default: the first %d of each kind, then a count)" % SHOW)
    ap.add_argument("--controls", help="the controls folder (default env BIFROST_CONTROLS_DIR, else ~/wo/state/bifrost-controls); with controls.live a held ticket gets no rung and sweep.pause stops the run")
    ap.add_argument("--board-outbox", help="an outbox FILE that gets the red marker orders of a failed Build hour 5 rung and the clear of a ticket that left Build; without it the run is dry and opens no file. Never in the cron line")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    ap.add_argument("--send-outbox", help="live flag messages: the outbox file (needs --requester); without it the flag messages are only printed")
    ap.add_argument("--requester", help="the id that signs the flag messages (needs --send-outbox)")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    a.outbox_queued = a.outbox_sent = None      # set when --board-outbox / --send-outbox ran: the last line says what was written
    for k in ("cut", "repo"):
        if getattr(a, k):
            setattr(a, k, os.path.abspath(getattr(a, k)))
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    if a.requester is not None and requester_why(a.requester):
        out("REFUSED: --requester %s" % requester_why(a.requester))
        return 1
    if a.send_outbox is not None and a.requester is None:
        out("NOT CHECKED: --send-outbox needs --requester")
        return 2
    if a.requester is not None and a.send_outbox is None:
        out("NOT CHECKED: --requester needs --send-outbox")
        return 2
    if a.send_outbox is not None and (not a.send_outbox.strip() or a.send_outbox.strip() == ":memory:" or a.send_outbox.strip().lower().startswith("file:")):
        out("NOT CHECKED: --send-outbox is not a file name (blank, :memory: or file:)")
        return 2
    a.kill_send = os.path.lexists(os.path.join(sd, "sweep-tick.off")) or kill_on(env)      # covers the send even without --apply
    a.sender_override = sender
    a.controls = controls.controls_dir(a.controls, env, os.path.expanduser("~"))
    try:
        verdict, clines = controls.pause_view(a.controls, "sweep")
    except RecursionError:      # a pause file nested too deep: it cannot be read, so it counts as paused (NOT CHECKED); a KeyboardInterrupt or SystemExit is NOT caught anywhere here, it stops the run
        verdict, clines = "unreadable", ["NOT CHECKED: sweep: the pause file cannot be read (RecursionError), counted as paused"]
    for ln in clines:
        out(ln)
    if verdict != "run":      # a paused sweep (or a pause that cannot be read): no lock, no KV, no gather, no write
        return 0 if verdict == "paused" else 2
    a.marker_kill = kill_set(sd, env)      # the switch for --board-outbox, with or without --apply
    kill = a.apply and (os.path.lexists(os.path.join(sd, "sweep-tick.off")) or kill_on(env))
    if a.apply and not kill and a.state is None:      # the kill switch is read first
        out("NOT CHECKED: --apply needs --state")
        return 2
    try:
        lk = lock(sd)
    except OSError as e:
        out("NOT CHECKED: %s (nothing done)" % (e if isinstance(e, NotADirectoryError) else "cannot take the lock in %s: %s" % (sd, type(e).__name__)))
        return 2
    if lk is None:
        out("sweep-tick busy: another run holds the lock, nothing done")
        return 0
    try:
        if a.allowed is not None and not a.apply:      # row 2198: the list is checked in a dry run too, so a typo shows before --apply
            _, why = allowed_of(a.allowed)
            if why:
                out("NOT CHECKED: %s (dry run, nothing done)" % why)
                return 2
        if a.apply and not kill:      # the state file is read or created only now: kill switch read, lock held
            a.allowed_set, why = allowed_of(a.allowed)      # row 2198: live needs an explicit ALLOWED list; none is implied
            if why and state_usable(a.state):      # a state file that is itself refused keeps its own line and exit code
                out("NOT CHECKED: %s (nothing written)" % why)
                return 2
            rc = prep_state(a.state, out)
            if rc is not None:
                return rc
        return _run(a, kill, opener, gather, verify, now, out, events)
    finally:
        lk.close()


def _run(a, kill, opener, gather, verify, now, out, events):
    live = a.apply and not kill
    if kill:
        out("sweep tick: kill switch set, dry")
    rc = 0
    if events is None:
        events = {}
        if a.events:
            events, whys = events_from_file(a.events)
            for w in whys:
                out("NOT CHECKED: --events %s: %s" % (a.events, w))
                rc = 2
    try:
        kv = (opener or kv_ledger.cli_open)("sweep-tick")
    except Exception as e:      # noqa: BLE001  (an opener that raises is NOT CHECKED, never a traceback)
        out("NOT CHECKED: opening the KV raised %s" % type(e).__name__)
        return 2
    if kv is None:
        return 2
    code = _with_kv(a, kv, rc, live, gather, verify, now, out, events)
    try:
        kv.close()
    except Exception as e:      # noqa: BLE001  (a close that raises is NOT CHECKED, never a traceback)
        out("NOT CHECKED: closing the KV raised %s" % type(e).__name__)
        code = 2
    return code


def _with_kv(a, kv, rc, live, gather, verify, now, out, events):
    try:
        rows = kv.rows()
    except kv_ledger.NotChecked as e:
        out(str(e))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: reading the rows raised %s" % type(e).__name__)
        return 2
    if not isinstance(rows, dict):
        out("NOT CHECKED: the rows are not a table (%s)" % type(rows).__name__)
        return 2
    try:
        return max(rc, _sweep(a, kv, rows, live, gather, verify, now, out, events))
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the sweep raised %s" % type(e).__name__)
        return 2


def _sweep(a, kv, rows, live, gather, verify, now, out, events):
    failed = list(kv.failed_lines())
    t_now = int(time.time()) if now is None else now
    info = []
    closed, cwhys = closed_of(os.path.join(a.state_dir, CLOSED_FILE))
    tickets, notes = tickets_from_rows(rows, events, closed, now=t_now, info=info, require_entered=True)
    for ln in info:
        limit_out(ln)
    rc = 2 if failed or notes or cwhys else 0
    for w in cwhys:
        out("NOT CHECKED: %s: %s" % (CLOSED_FILE, w))
    skipped = ["sweep skipped %s: closed by hand (%s)" % (t, CLOSED_FILE if t in closed else "row field closed_by_hand") for t in sorted(tickets) if tickets[t]["closed_by_hand"]]
    sw = sweep_runner.load()
    why = sweep_why(sw)
    if why:      # a file of a bad shape is never a quiet waiting
        out("NOT CHECKED: sweep.json: %s" % why)
        return 2
    raised = []

    def safe(fn, what, *args):
        try:
            return fn(*args)
        except Exception as e:      # noqa: BLE001  (one bad ticket skips that ticket, not the run)
            raised.append("NOT CHECKED: ticket %s: %s raised %s" % (args[1], what, type(e).__name__))
            return None
    facts = []
    reasons = {}      # row 2326: (kind, name, ticket) -> why an input was not read, filled by the gather and verify below
    bres = None
    if gather is None:      # the results file is read once per run, only for the default gather
        bres, why = build_results_of(a.build_results or os.path.join(a.state_dir, "build-results.json"))
        if why is not None and why != "missing":
            out(exit_tick.safe_line("NOT CHECKED: --build-results %s: %s" % (a.build_results or os.path.join(a.state_dir, "build-results.json"), why)))
            rc = 2
    refs = None
    if gather is None:      # the stored copy of the repo refs is read once per run, only for the default gather
        rp = getattr(a, "refs", None) or os.path.join(a.state_dir, "branch-refs.json")
        refs, why = build_results_of(rp)
        if why == "missing":
            out(exit_tick.safe_line("no refs copy at %s" % rp))      # branch_exists is NOT CHECKED for every ticket
        elif why is not None:
            out(exit_tick.safe_line("NOT CHECKED: --refs %s: %s" % (rp, why)))
            rc = 2
    cutobj = None
    if gather is None and a.cut:      # the cut file is read once per run, only for the default gather
        try:
            cutobj = exit_tick._load(a.cut)
        except (OSError, ValueError, RecursionError, MemoryError) as e:
            out(exit_tick.safe_line("NOT CHECKED: --cut %s: %s: %s" % (a.cut, type(e).__name__, e)))
            rc = 2
    cmts = None
    if gather is None:      # the stored comments are read once per run, only for the default gather
        cpath = a.comments or os.path.join(a.state_dir, "issue-comments.json")
        try:
            cmts = exit_tick._load(cpath)
            if not isinstance(cmts, dict):
                raise ValueError("not a json object")
            why = file_age.stale_line("issue-comments.json", cmts, t_now, COMMENTS_MAX_AGE)      # row 2208: a stale or unmarked copy is never read as current
            if why is not None:
                cmts = None
                out(exit_tick.safe_line("%s (%s)" % (why, cpath)))
                rc = 2
        except FileNotFoundError:
            cmts = None      # not there: its own line, and the donecheck rung is NOT CHECKED per ticket
            out(exit_tick.safe_line("NOT CHECKED: --comments %s: missing" % cpath))
            if a.comments:      # a file a person named and that is not there: exit 2; the default path missing (nothing writes it yet) is the line only, so the hourly dry run is not an error
                rc = 2
        except (OSError, ValueError, RecursionError, MemoryError) as e:
            cmts = None
            out(exit_tick.safe_line("NOT CHECKED: --comments %s: %s: %s" % (cpath, type(e).__name__, e)))
            rc = 2
    recorded = {}
    clocks = {}
    for t, d in tickets.items():
        h = sweep_runner.hour_of(sw, d, t_now)
        ts = [e["ts"] for e in d.get("events") or [] if isinstance(e, dict) and e.get("event") in sw["clocks"].get(str(d.get("stage")), []) and isinstance(e.get("ts"), int)]
        if h is not None and ts:
            clocks[t] = (h, max(ts))
    g = recording(gather or default_gather(rows, facts, bres, kv=kv, cut=cutobj, repo=a.repo, refs=refs, comments=cmts, clocks=clocks, reasons=reasons), recorded)
    v0 = verify or default_verify

    def v(n, t, d):
        r = v0(n, t, d)
        if r is None and n == "intake_clean":
            reasons[("verify", n, t)] = intake_check.unclean_why(d)      # row 2326
        if r is None or isinstance(r, bool):
            return r
        raised.append("NOT CHECKED: ticket %s: verify %s returned %s, not True, False or None" % (t, n, type(r).__name__))
        return None
    wr = None
    if live:
        hours = {t: sweep_runner.hour_of(sw, d, t_now) for t, d in tickets.items()}
        wr = Writer(kv, a.state, hours, a.allowed_set)
    held, hlines = controls.hold_view(a.controls, rows, sorted(tickets))      # live: a held ticket gets no rung; shadow: only the WOULD HOLD lines
    for ln in hlines:
        out(ln)
    rep = sweep_runner.run(tickets, t_now, lambda n, t: safe(g, "gather", n, t), (lambda n, t, d: safe(v, "verify", n, t, d)), sweep=sw, writer=wr, live=live, held=set(held), reason_of=lambda kind, n, t: reasons.get((kind, n, t)))
    if rep["held"]:
        out("sweep held: %s" % " ".join(rep["held"]))
    kinds = [("gather lines", [exit_tick.safe_line(x) for x in facts] if a.verbose else []), ("read-failed lines", failed), ("outside-the-rules lines", notes), ("sweep lines", [line_of(it) for it in rep["items"]]), ("NOT CHECKED lines", raised + ["NOT CHECKED: ticket %s: %s" % (n["ticket"], n["why"]) for n in rep["not_checked"]]), ("closed-by-hand lines", skipped)]
    cut = False
    for what, lines in kinds:
        for ln in (lines if a.verbose else lines[:SHOW]):
            out(ln)
        if len(lines) > SHOW and not a.verbose:
            out("and %d more %s not shown (--verbose prints them)" % (len(lines) - SHOW, what))
            cut = True
    if cut:      # a bounded print still counts every reason
        why = {}
        for ln in failed + notes + kinds[4][1]:
            k = re.sub(r"ticket [^\s:]+", "ticket T", ln)
            why[k] = why.get(k, 0) + 1
        for k in sorted(why):
            out("%d x %s" % (why[k], k))
    rc = max(rc, _markers(a, rep, tickets, sw, t_now, out, a.marker_kill))
    frc = flag_part(a, rep, rows, recorded, held, t_now, out)
    its = rep["items"]
    res = [i["result"] for i in its if i["rung"] is not None]
    wrote = "".join(" %s=%d" % (k, n) for k, n in (("outbox_queued", a.outbox_queued), ("outbox_sent", a.outbox_sent)) if n is not None)
    out("sweep tick visits=%d waiting=%d pass=%d fail=%d not_checked=%d would_write=%d %s=%s%s" % (
        len(rep["visits"]), sum(1 for i in its if i["rung"] is None), res.count("pass"), res.count("fail"), len(rep["not_checked"]) + len(notes) + len(failed), len(rep["writes"]), "kv_shadow" if wrote else "shadow", rep["shadow"], wrote))
    return 2 if rep["not_checked"] or rc or frc else 0


def kill_set(sd, env):
    return os.path.lexists(os.path.join(sd, "sweep-tick.off")) or kill_on(env)


def _box_why(path):
    """None when --board-outbox may be opened, else the reason (lstat only: nothing is opened, a FIFO cannot block)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return None if os.path.isdir(os.path.dirname(os.path.abspath(path))) else "the folder does not exist"
    except OSError as e:
        return "cannot be read (%s)" % type(e).__name__
    if stat.S_ISLNK(st.st_mode):
        return "is a symlink"
    if not stat.S_ISREG(st.st_mode):
        return "is not a regular file"
    return "is larger than %d bytes" % MAX_BOX_BYTES if st.st_size > MAX_BOX_BYTES else None


def _open_box(path):
    """-> (con, rows, None) or (None, [], why). rows = the BOARD_SET rows of the file, oldest first (read only)."""
    why = _box_why(path)
    if why:
        return None, [], why
    con = None
    try:
        con = red_marker.open_box(path)
        return con, red_marker.box_rows(con), None
    except Exception as e:      # noqa: BLE001  (a locked, not-a-database or read-only file is NOT CHECKED, never a traceback)
        if con is not None:
            con.close()
        return None, [], "%s (%s)" % (str(e).splitlines()[0][:100] if str(e) else "cannot be opened", type(e).__name__)


def _markers(a, rep, tickets, sw, now, out, kill):
    """The red marker orders (row NEW-N11c). Dry without --board-outbox, without --apply or with the kill switch (row 2190): one `would queue` line per order, no file made or opened. With --board-outbox and --apply: queued into that file only, never the KV, never the board. -> 0 or 2."""
    con, rows, rc = None, [], 0
    dry = kill or not a.apply      # row 2190 (ruled): no --apply = no file made or opened, the plan is printed only
    if a.board_outbox and not dry:
        con, rows, why = _open_box(a.board_outbox)
        if why:
            out("NOT CHECKED: --board-outbox %s" % why)
            rc = 2
    orders, nc = sweep_flags.marker_orders(rep, tickets, rows, sw)
    for ln in nc:
        out(ln)
    queued = 0
    try:
        if dry or (con is None and not rc and not a.board_outbox):
            for o in orders:
                out("sweep marker would queue %s %s" % (o["value"], o["ticket"]))
        elif con is not None:
            for o in orders:
                try:
                    queued += bool(red_marker.queue_order(con, o["ticket"], o["value"], o["seq"], now))
                except Exception as e:      # noqa: BLE001  (one failed queue is listed, the others still go)
                    out("NOT CHECKED: ticket %s: marker order not queued (%s)" % (o["ticket"], (str(e).splitlines() or [type(e).__name__])[0][:100]))
                    rc = 2
    finally:
        if con is not None:
            con.close()
    if a.board_outbox:
        a.outbox_queued = queued
        out("sweep markers orders=%d queued=%d shadow=%s" % (len(orders), queued, rep["shadow"]))
    return 2 if rc or nc else 0


if __name__ == "__main__":
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run_exit1_ok("sweep_tick", main, os.environ.get("BIFROST_HEARTBEATS")))
