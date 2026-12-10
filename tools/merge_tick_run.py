#!/usr/bin/env python3
"""merge_tick_run: the one 5-minute entry that turns a poll into KV merge records and a board sweep (G11 row R1, plan row 1886). It decides nothing about WHICH pr merges (the queue label and the merge queue do that); it records merges that already happened.

    python3 tools/merge_tick_run.py --repo OWNER/NAME --state-dir DIR [--plan-repo OWNER/NAME] [--requester NAME] [--board-json FILE] [--options FILE] [--status-field ID] [--send] [--max-board-age-min N] [--first-run]
    python3 tools/merge_tick_run.py --print-cron --repo OWNER/NAME --state-dir DIR [--python PATH] [--logs-dir DIR] [--checkout DIR]

One run: (1) lock (a held lock = one line, exit 0, nothing done); (2) tools/poll_events.main with its state in DIR/poll.json: each event line is put into DIR/merge-events.json (a json list, dedup on event_id, newest 500 kept, atomic tmp + os.replace) AT THE MOMENT it is printed, i.e. before poll_events saves its own state, so a crash never loses an event;
(3) tools/merge_tick.main --kv --events DIR/merge-events.json [--board-json ...] (a merge already on the KV writes 0, a merge the KV refused is offered again); (4) the pending file is pruned: a MERGED event whose (ticket, merge sha) the KV rows show as merged AFTER the tick (just recorded, or recorded earlier = no change) is DROPPED, so a later run can never write it again (a row sent back to stage 2 for rework stays at 2); a CI_RESULT event is dropped only when its head sha belongs to a dropped merge and to no kept one (otherwise kept: it may arrive before its MERGED); every other event name (nothing reads it) is dropped; KEPT = a MERGED event the KV did not take (refused, not checked, bad fields); the KV not readable after the tick drops nothing; (5) one run line:
    merge-tick-run <ts Dubai> poll=<status> events=<n> written=<n> sweep_orders=<n> sent=<n> exit=<code>
The board sweep is DRY unless --send is given. The field id and the option ids are never in this file: --status-field and --options (default DIR/board-options.json); the items list is DIR/items.json (--board-json), filled by whoever reads the board (this tool never calls the board).
There is no way to send except the explicit --send flag; the printed cron line never carries --send (sending is a decision typed into the crontab by a person). A send problem (--send with no --status-field, an options file that is missing, empty or not a json object) NEVER stops the merge recording: the run still polls and records merges, skips only the board sweep, prints "REFUSED: sweep not sent ..." and exits 2.
With --send the items file must be fresh: its mtime older than --max-board-age-min (default 90) skips the sweep (merges still recorded), prints "NOT CHECKED: board items file is <n> min old (max <m>): sweep skipped, merges still recorded" and exits 2. A dry sweep (no --send) still reads an old file and prints "board items file is <n> min old (dry sweep, no max applied)".
--print-cron only PRINTS two lines, a comment line with the `mkdir -p LOGS` to run once by hand and the 5-minute crontab line (logs default DIR/logs); it installs nothing, opens nothing, writes nothing. A normal run creates DIR/logs (os.makedirs, exist_ok) and nothing else outside DIR; --logs-dir is never created by the runner.
Row 2183: a poll.json that is missing or empty is NOT CHECKED (exit 2, no poll, no priming, nothing dropped): a first poll that primes would silently drop every merge since the last poll. --first-run, given by hand once, lets a really new state file prime. A last_id that is not a whole number from 0 to 2**53-1 is NOT CHECKED with or without the flag.
An empty first poll writes no event and never touches an existing pending file; it says "poll returned no events" and records 0.
Exit 0 = ok (or lock held), 1 = REFUSED before anything is polled or written (bad arguments, --state-dir not a folder), 2 = anything NOT CHECKED (poll failed or gap, board items not read, the KV not reachable, a merge refused). A part that fails is NOT CHECKED for that part only; the others still run.
LIMIT: not run against the live KV, the live poll or the live board (NOT CHECKED here); the tower python, crontab and timezone are NOT CHECKED."""
import argparse
import contextlib
import datetime
import fcntl
import io
import json
import os
import re
import shlex
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, HERE)
from bifrost import back_move, kv_ledger, merge_event  # noqa: E402
import merge_tick  # noqa: E402
import poll_events  # noqa: E402
import shadow_daily  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
KEEP = 500          # newest events kept in the pending file
FUTURE_SLACK_S = 300   # row 2183: more than this ahead of now = in the future
CRON_MINUTE = "2-57/5"     # row 2314: every 5 minutes (minutes 2,7,...,57), the same as heartbeat.JOBS["merge_tick_run"]["at"]; "*/5" is ready_fix_tick's and both name items.json


def atomic_write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, sort_keys=True)
    os.replace(tmp, path)


def _key(e):
    return e.get("event_id") if isinstance(e, dict) and e.get("event_id") is not None else json.dumps(e, sort_keys=True)


def load_pending(path):
    """-> the list, [] when the file is not there yet; raises ValueError when it is there and not a json list (never overwritten then)."""
    if not os.path.isfile(path):
        return []
    try:
        with open(path) as f:
            v = json.load(f)
    except RecursionError:      # row 2183: nested too deep
        raise ValueError("json nested too deep") from None
    if not isinstance(v, list):
        raise ValueError("not a list")
    return v


def add_event(pending, ev):
    """dedup on the event id (a repeat replaces nothing); keep the newest KEEP events that are not MERGED. True when it was new.
    A MERGED event is never dropped by the cap (row 1893 AP2): one still here is one the KV has not taken (refused); prune() drops it once the KV shows the merge."""
    if any(_key(x) == _key(ev) for x in pending):
        return False
    pending.append(ev)
    rest = [i for i, x in enumerate(pending) if not _is_merged(x)]
    drop = set(rest[:-KEEP]) if len(rest) > KEEP else set()
    if drop:
        pending[:] = [x for i, x in enumerate(pending) if i not in drop]
    return True


class _Probe:
    """Wraps the KV the tick opened: at close it reads the rows once more (after the tick's writes) and keeps which (ticket, merge sha) are merged; everything else goes to the real KV object. None stays None."""
    def __new__(cls, kvl, probe):
        if kvl is None:
            return None
        return super().__new__(cls)

    def __init__(self, kvl, probe):
        self._kvl, self._probe = kvl, probe

    def __getattr__(self, name):
        return getattr(self._kvl, name)

    def close(self):
        try:
            rows = self._kvl.rows()
            self._probe["done"] = merge_event.kv_done(rows)
            self._probe["rows"] = rows
            self._probe["merged"] = merged_tickets(rows)
        except Exception:      # noqa: BLE001  (KV not readable after the tick: nothing is dropped)
            self._probe["done"] = None
        return self._kvl.close()


def merged_tickets(rows):
    """{ticket} of the KV rows now at engine 5/6, with or without a merge sha (kv_done needs the sha; an older merge has none). The writer never writes a MERGED event onto such a row, so the event is dead weight and, once the row is sent back, a wrong write."""
    from bifrost import kv_ledger
    out = set()
    for t, r in rows.items():
        try:
            if kv_ledger.row_engine_stage(r, t)[0] in (5, 6):
                out.add(str(t).strip())
        except kv_ledger.NotChecked:
            continue
    return out


def _is_merged(e):
    return isinstance(e, dict) and e.get("name") == "MERGED" and e.get("source") == "github"


def _hs(e):
    """The event's head_sha when it is a str, else None (a list or other unhashable head must not crash a set; None never matches an event)."""
    h = e.get("head_sha") if isinstance(e, dict) else None
    return h if isinstance(h, str) else None


def _marked(done, e):
    """True when a row's merge_event marker (in `done`, any stage) has this event's identity (ticket, pr, merged_at, sha)."""
    x = merge_event.event_of_collector(e)
    return merge_event.marker_recorded(done, str(e.get("ticket")).strip(), x["pr"] if merge_event._int(x["pr"]) else None, x["merged_at"], x["sha"] if merge_event._text(x["sha"]) else None)


def revert_live(sd):
    """Row 2220: the PR_REVERTED step writes only when DIR/revert-live is a regular file (no link, no folder), checked at each run; anything else is dry."""
    try:
        return stat.S_ISREG(os.lstat(os.path.join(sd, "revert-live")).st_mode)
    except OSError:
        return False


def live_requester(a):
    """Row 2220: the requester a T34 request goes through: Dum-E ticket.request on the plan repo, named by --requester (the name the poll step uses). LIMIT: the live op name and the allow rule for this requester are NOT CHECKED."""
    def send(op, payload, key):
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        import dume_client
        return dume_client.send(op, a.plan_repo or "plan", "0", payload, a.requester, key)
    return send


def revert_step(sd, pending, opener, out, requester=None):
    """Row 2220: the PR_REVERTED events of the pending file -> back_move.run_reverts on the KV (opened as 'back-move'), dry unless revert_live(sd). Request keys already made are kept in DIR/revert-requests.json.
    -> (events still to keep, rc). No PR_REVERTED event = nothing opened."""
    evs = [e for e in pending if isinstance(e, dict) and e.get("name") == "PR_REVERTED"]
    if not evs:
        return [], 0
    live = revert_live(sd)
    rp = os.path.join(sd, "revert-requests.json")
    try:
        try:
            if not stat.S_ISREG(os.lstat(rp).st_mode):
                raise ValueError("not a regular file")      # a folder, link or pipe there: the keys could never be saved after a request
        except FileNotFoundError:
            pass
        keys = load_pending(rp)
        if not all(isinstance(k, str) for k in keys):
            raise ValueError("a key is not text")
        keys = set(keys)
    except BaseException as e:      # noqa: BLE001  (OSError, ValueError, TypeError, RecursionError, any other: NOT CHECKED, every event stays, nothing requested or written)
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        out("NOT CHECKED: revert events kept: request file %s not read (%s), nothing requested, nothing written" % (rp, type(e).__name__))
        return evs, 2
    try:
        kvl = (opener or kv_ledger.cli_open)(back_move.REVERT_BY)
    except Exception as e:      # noqa: BLE001
        kvl = None
        out("NOT CHECKED: revert events kept: the KV was not opened (%s)" % type(e).__name__)
    if kvl is None:
        return evs, 2
    try:
        rep = back_move.run_reverts(kvl, evs, apply=live, requester=requester, done=keys)
    except Exception as e:      # noqa: BLE001  (a crash is NOT CHECKED, every event stays)
        out("NOT CHECKED: revert events kept: %s" % type(e).__name__)
        return evs, 2
    finally:
        try:
            kvl.close()
        except Exception:      # noqa: BLE001
            pass
    for ln in rep["lines"] + rep["not_checked"]:
        out(ln)
    if rep["requested"]:
        atomic_write(rp, sorted(keys | set(rep["requested"])))
    out("revert step %s: moved=%d requested=%d kept=%d" % ("live" if live else "dry", len(rep["moved"]), len(rep["requested"]), len(evs) - len(rep["handled"])))
    return [e for e in evs if not any(e is h for h in rep["handled"])], 2 if rep["not_checked"] else 0


def _bad_evidence(e):
    """Row 2183: a MERGED event whose evidence is not a 40-hex str: merge_tick refuses it (told once) and it can never be written, so it is dropped, not kept for ever."""
    return _is_merged(e) and not merge_tick.good_evidence(e.get("evidence"))


def prune(pending, done, merged_rows=(), keep_events=()):
    """-> the events still pending, or None when `done` is None (KV not read after the tick: drop nothing). Dropped: a MERGED event whose (ticket, evidence sha) is in done (the KV shows it merged: recorded now or earlier), or whose identity (ticket, pr, merged_at, sha) equals the merge_event marker of its row at any stage (a row sent back for rework keeps the marker), or whose ticket row is merged now with no merge sha (`merged_rows`); a CI_RESULT whose head sha belongs to such a dropped merge and to no kept one; every other event name (nothing reads it). Kept: a MERGED event the KV did not take, and every other CI_RESULT (it may arrive before its MERGED). Row 2220: a PR_REVERTED event in keep_events (the revert step did not finish it) is also kept."""
    if done is None:
        return None
    merged = [e for e in pending if _is_merged(e)]
    kept = [e for e in merged if not _bad_evidence(e) and (str(e.get("ticket")).strip(), e.get("evidence")) not in done and not _marked(done, e) and str(e.get("ticket")).strip() not in merged_rows]
    gone = {_hs(e) for e in merged if e not in kept} - {_hs(e) for e in kept} - {None}
    ci = [e for e in pending if isinstance(e, dict) and e.get("name") == "CI_RESULT" and e.get("source") == "github" and (_hs(e) is None or _hs(e) not in gone)]
    keep = set(map(id, kept + ci + [e for e in keep_events if any(e is p for p in pending)]))
    return [e for e in pending if id(e) in keep]


LIVE_FLAG = "done-check.live"
DC_STATE = "done-check-state.json"
SAY_ENV = "DONE_CHECK_SAY_SH"


def live_flag(sd):
    """Row 2219: True only when DIR/done-check.live is a regular, non-empty file (checked at every run; a symlink, a directory, an empty file or a missing file is dry)."""
    try:
        st = os.lstat(os.path.join(sd, LIVE_FLAG))
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size > 0


def _dc_doc_of(repo):
    """The stored Dum-E pr doc (prdiff_reader, as engine/tower/done_check.py reads it): no GitHub call here; a doc that is not there is NOT CHECKED."""
    def doc_of(pr):
        sys.path.insert(0, os.path.expanduser("~/wo"))
        import prdiff_reader  # noqa: E402
        d, note = prdiff_reader.pr_doc(pr, "merge_tick_run", repo=repo)
        if d is None:
            raise RuntimeError(note)
        return d
    return doc_of


def _dc_sender(env=None):
    """The existing say.sh sender of rework_notify_run (every notice goes to wanda), named by DONE_CHECK_SAY_SH; None when it is unset or not an executable file."""
    path = (os.environ if env is None else env).get(SAY_ENV) or ""
    if not (path and os.path.isfile(path) and os.access(path, os.X_OK)):
        return None
    import rework_notify_run  # noqa: E402
    return rework_notify_run.say_sender(path)


def _done_check(a, sd, merged, opener, sender, doc_of, check_of, out, now):
    """Row 2219 (T28): after the merge write, the done-check of each merge this run recorded. -> True when something is NOT CHECKED (live or dry). Dry unless live_flag; --no-done-check turns it off. It never touches the merge: the merge is already on the KV."""
    if not merged:      # nothing recorded this run: nothing to check, and a box without the Dum-E reader modules must not fail an empty tick
        return False
    from bifrost import notifier
    from tower import done_check
    live = live_flag(sd)
    state_p = os.path.join(sd, DC_STATE)
    state = {}
    if live:
        try:
            state = load_state(state_p)
        except (OSError, ValueError) as e:
            out("NOT CHECKED: done-check state file %s: %s (not overwritten, nothing checked)" % (state_p, e))
            return True
        if sender is None:
            sender = _dc_sender()
        if sender is None:
            out("NOT CHECKED: done-check is live but no sender (%s unset or not an executable file): nothing written, nothing sent" % SAY_ENV)
            return True
    kvl = con = None
    try:
        record = notify = None
        if live:
            kvl = (opener or merge_tick.kv_ledger.cli_open)(merge_tick.NAME)
            if kvl is None:
                out("NOT CHECKED: done-check: the KV is not reachable, nothing written")
                return True
            record = merge_event.kv_done_check_writer(kvl)
            con = notifier.open_outbox(os.path.join(sd, "done-check-outbox.db"))
            ts = int((now or datetime.datetime.now(DUBAI)).timestamp())

            def notify(ticket, reason, key):
                return notifier.notify(con, {"ticket": ticket, "reason": reason, "lead": "Wanda"}, ts, sender, deadline=merge_event.DC_DEADLINE, key=key)["status"]
        rep = merge_event.done_check_wire(merged, state, doc_of or _dc_doc_of(a.repo), check_of or (lambda d, pr, t, head=None: done_check.check_merged(d, pr, t, head=head, repo=a.repo)),
                                          live=live, record=record, notify=notify, save=(lambda s: atomic_write(state_p, s)) if live else None)
    finally:
        if con is not None:
            con.close()
        if kvl is not None:
            kvl.close()
    for ln in rep["lines"]:
        out(ln)
    return rep["not_checked"] > 0      # row 2219: a NOT CHECKED is rc 2 in a dry run too (a dry run still writes nothing)


def load_state(path):
    """-> the done-check state dict, {} when the file is not there; raises ValueError when it is there and not a json object (never overwritten then)."""
    if not os.path.isfile(path):
        return {}
    with open(path) as f:
        v = json.load(f)
    if not isinstance(v, dict):
        raise ValueError("not an object")
    return v


def prune_resolved(pending, probe, keep_events=()):
    """Row 2197: prune() on the events with the ticket the tick used (the KV row whose pr field equals the event's pr, merge_tick.resolve_tickets), so a merge found by its pr field is dropped once the KV shows it, not kept for ever with no ticket. The pending file keeps the ORIGINAL events (same order); keep_events (row 2220) = PR_REVERTED events the revert step did not finish, kept as in prune(); None when the KV was not read after the tick.
    A blocked event (disagreement, two rows, no row) was never offered to the writer: it is NOT given to prune() (its own ticket being merged proves nothing) and its CI_RESULT is kept. It stays NOT CHECKED, but is dropped once every row its clash names is merged (probe["merged"]): the PR's merge is then on the KV and the event cannot wedge every tick for ever. A clash that names no row (no row holds the pr) stays."""
    if probe["done"] is None:
        return None
    try:
        resolved, blocked = merge_tick.resolve_tickets(pending, probe["rows"])
    except merge_tick.kv_ledger.NotChecked:      # rows that are not a mapping: nothing is dropped
        return None
    live = [r for i, r in enumerate(resolved) if i not in blocked]
    rk = [r for e, r in zip(pending, resolved) if any(e is k for k in keep_events)]      # row 2220: the same events, as prune() sees them (resolved)
    keep = set(map(id, prune(live, probe["done"], probe["merged"], rk)))
    stale = {i for i, v in blocked.items() if v.get("rows") and all(t in probe["merged"] for t in v["rows"])}
    held = {_hs(pending[i]) for i in blocked if i not in stale and isinstance(pending[i], dict)} - {None}
    freed = {_hs(pending[i]) for i in stale if isinstance(pending[i], dict)} - held - {_hs(r) for r in live if id(r) in keep and _is_merged(r)} - {None}
    out = []
    for i, (e, r) in enumerate(zip(pending, resolved)):
        ci = isinstance(e, dict) and e.get("name") == "CI_RESULT" and e.get("source") == "github"
        if _bad_evidence(e):
            ok = False
        elif i in blocked:
            ok = i not in stale
        elif ci:
            ok = (id(r) in keep and _hs(e) not in freed) or (_hs(e) is not None and _hs(e) in held)      # a blocked event's checks are never dropped
        else:
            ok = id(r) in keep
        if ok:
            out.append(e)
    return out


POLL_ID_MAX = 2 ** 53


def poll_state_problem(path, first_run):
    """Row 2183. -> None when a poll may run on the state file, else why not. Missing, empty or without last_id = a poll would prime and drop every merge since the last poll: refused unless first_run. A last_id that is not an int from 0 to 2**53-1 is refused whatever the flag. An unreadable file is left to poll_events (it says NOT CHECKED itself)."""
    if not os.path.isfile(path):
        return None if first_run else "the state file %s is missing" % path
    try:
        with open(path) as f:
            st = json.load(f)
    except (OSError, ValueError, RecursionError, MemoryError):
        return None
    if not isinstance(st, dict):
        return None
    if "last_id" not in st or st["last_id"] is None:
        return None if first_run and not st else "the state file %s has no last_id" % path
    v = st["last_id"]
    if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < POLL_ID_MAX:
        return "last_id in %s is not a whole number from 0 to 2**53-1" % path
    return None


def logs_dir(a):
    return a.logs_dir or os.path.join(a.state_dir, "logs")


def cron_lines(a):
    """-> [comment line with the one-time mkdir, the crontab line]."""
    return ["# once, by hand, before installing the line below: mkdir -p %s" % shlex.quote(logs_dir(a)), cron_line(a)]


def cron_line(a):
    lock = os.path.join(a.state_dir, "merge-tick.cron.lock")
    logs = logs_dir(a)
    tool = os.path.join(a.checkout or os.path.dirname(HERE), "tools", "merge_tick_run.py")
    cmd = "%s %s --repo %s --state-dir %s" % (shlex.quote(a.python), shlex.quote(tool), shlex.quote(a.repo), shlex.quote(a.state_dir))
    return "%s * * * * flock -n %s timeout -k 10 600 %s >> %s 2>&1 || echo \"NOT CHECKED: merge-tick did not run or did not finish (lock held, timeout or error)\" >> %s" % (CRON_MINUTE, shlex.quote(lock), cmd, shlex.quote(os.path.join(logs, "merge-tick.out")), shlex.quote(os.path.join(logs, "merge-tick.out")))


def counters(text):
    w = re.search(r"merge tick written=([0-9]+)", text)
    s = re.search(r"board sweep (?:send|dry-run) orders=([0-9]+) sent=([0-9]+)", text)
    return (w.group(1) if w else "-", s.group(1) if s else "-", s.group(2) if s else "-")


def main(argv=None, fetch=None, opener=None, client=None, out=print, now=None, sender=None, doc_of=None, check_of=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, help="the repo whose events are polled")
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--plan-repo")
    ap.add_argument("--requester", default="poller")
    ap.add_argument("--board-json", help="default STATE/items.json")
    ap.add_argument("--options", help="default STATE/board-options.json")
    ap.add_argument("--status-field", type=int)
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--max-board-age-min", type=int, default=90, help="with --send: the oldest items file (minutes) a sweep may use")
    ap.add_argument("--no-done-check", action="store_true", help="row 2219: the done-check after a recorded merge is off")
    ap.add_argument("--first-run", action="store_true", help="once, by hand: a missing or empty poll.json may prime (every merge before it is then not recorded)")
    ap.add_argument("--print-cron", action="store_true")
    ap.add_argument("--python", default="python3")
    ap.add_argument("--logs-dir")
    ap.add_argument("--checkout")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 1
    if a.max_board_age_min < 1:
        out("REFUSED: --max-board-age-min must be 1 or more")
        return 1
    if a.print_cron:
        for ln in cron_lines(a):
            out(ln)
        return 0
    sd = a.state_dir
    pend_p, board_p = os.path.join(sd, "merge-events.json"), a.board_json or os.path.join(sd, "items.json")
    opt_p = a.options or os.path.join(sd, "board-options.json")
    if not os.path.isdir(sd):
        out("REFUSED: --state-dir %s is not a folder" % sd)
        return 1
    if not a.logs_dir:
        os.makedirs(os.path.join(sd, "logs"), exist_ok=True)      # the default logs dir only; --logs-dir is never created here
    lock = open(os.path.join(sd, "merge-tick.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("merge-tick-run busy: another run holds the lock, nothing done")
        lock.close()
        return 0
    try:
        return _run(a, a.send, pend_p, board_p, opt_p, fetch, opener, client, out, now, sender, doc_of, check_of)
    finally:
        lock.close()


def _run(a, send, pend_p, board_p, opt_p, fetch, opener, client, out, now, sender=None, doc_of=None, check_of=None):
    sd = a.state_dir
    rc = 0
    sweep_on = True
    if send:      # a send problem never stops the merge recording: it only switches the sweep off
        opts = shadow_daily.load_json(opt_p) if os.path.isfile(opt_p) else None
        if a.status_field is None or not isinstance(opts, dict) or not opts:
            out("REFUSED: sweep not sent: --send needs --status-field and a readable, non-empty options file %s (merges are still recorded, board sweep skipped, NOT CHECKED)" % opt_p)
            sweep_on, rc = False, 2
    if sweep_on and os.path.isfile(board_p):
        try:
            raw = (now or datetime.datetime.now(DUBAI)).timestamp() - os.path.getmtime(board_p)
            age = max(0, int(raw // 60))
        except OSError:
            raw = age = None
        if send and raw is not None and raw < -FUTURE_SLACK_S:      # row 2183: a file from the future is not fresh
            out("NOT CHECKED: board items file is in the future (modified %d min ahead of now): sweep skipped, merges still recorded" % (-raw // 60))
            sweep_on, rc = False, 2
        elif age is not None and not send:
            out("board items file is %d min old (dry sweep, no max applied)" % age)
        elif age is not None and age > a.max_board_age_min:
            out("NOT CHECKED: board items file is %d min old (max %d): sweep skipped, merges still recorded" % (age, a.max_board_age_min))
            sweep_on, rc = False, 2
    try:
        pending = load_pending(pend_p)
    except (OSError, ValueError) as e:
        out("NOT CHECKED: pending events file %s: %s (not overwritten, nothing polled, nothing written)" % (pend_p, e))
        out("merge-tick-run %s poll=- events=- written=- sweep_orders=- sent=- exit=2" % datetime.datetime.now(DUBAI).strftime("%Y-%m-%d %H:%M"))
        return 2
    # 1. poll: every event line goes into the pending file BEFORE poll_events saves its state
    status = {"v": "not_checked"}

    def take(line):
        if line.startswith("{"):
            try:
                ev = json.loads(line)
            except ValueError:
                out("NOT CHECKED: one poll line is not json, that event skipped")
                return
            if isinstance(ev, dict) and add_event(pending, ev):
                atomic_write(pend_p, pending)
        elif line.startswith("poll "):
            status["v"] = line.split()[1]
    pargv = ["--repo", a.repo, "--state-file", os.path.join(sd, "poll.json"), "--requester", a.requester] + (["--plan-repo", a.plan_repo] if a.plan_repo else [])
    why = poll_state_problem(os.path.join(sd, "poll.json"), a.first_run)
    try:
        if why:
            out("NOT CHECKED: poll state: %s (no poll, no priming; the pending file is still processed; --first-run by hand once if the file is really new)" % why)
            prc = 2
        else:
            prc = poll_events.main(pargv, fetch=fetch, out=take)
    except Exception as e:      # noqa: BLE001  (a crashed poll is NOT CHECKED, the pending file still runs)
        out("NOT CHECKED: poll crashed (%s)" % type(e).__name__)
        prc = 2
    if prc != 0:
        out("NOT CHECKED: poll %s (exit %s): this run's new events may be missing; the pending file is still processed" % (status["v"], prc))
        rc = 2
    if not os.path.isfile(pend_p):
        atomic_write(pend_p, pending)
    if prc == 0 and not pending:
        out("poll returned no events: nothing recorded")
    # 2. tick, with the board only when its items are readable (a bad board file must not stop the merges)
    targv = ["--kv", "--events", pend_p]
    items = shadow_daily.load_json(board_p) if os.path.isfile(board_p) else None
    if not sweep_on:
        pass
    elif shadow_daily.board_from_items(items) is None:
        out("NOT CHECKED: board items not read, sweep skipped")
        rc = 2
    else:
        targv += ["--board-json", board_p]
        if os.path.isfile(opt_p):
            targv += ["--options", opt_p]
        if a.status_field is not None:
            targv += ["--status-field", str(a.status_field)]
        if send:
            targv.append("--send")
    buf = io.StringIO()
    probe = {"done": None, "merged": (), "rows": None}
    with contextlib.redirect_stdout(buf):
        trc = merge_tick.main(targv, opener=lambda name: _Probe((opener or merge_tick.kv_ledger.cli_open)(name), probe), client=client)
    text = buf.getvalue()
    rkeep, rrc = revert_step(sd, pending, opener, out, client or live_requester(a))      # a revert event the step did not finish stays for the next run
    kept = prune_resolved(pending, probe, rkeep)
    written = False      # row 2219: the pending file is written AFTER the done-check (below), never before it
    if text:
        out(text.rstrip("\n"))
    if kept is not None and not a.no_done_check:      # row 2219: after the merge write, before the run line; a problem here never changes the merge
        try:      # row 2197 + 2219: the done-check takes the ticket the tick used (the KV pr field), never an event's missing own ticket; a blocked event was never recorded
            res, blk = merge_tick.resolve_tickets(pending, probe["rows"])
        except merge_tick.kv_ledger.NotChecked:
            res, blk = pending, {i: None for i in range(len(pending))}
        recorded = [r for i, (e, r) in enumerate(zip(pending, res)) if i not in blk and _is_merged(e) and e not in kept]
        try:
            if _done_check(a, sd, recorded, opener, sender, doc_of, check_of, out, now):
                rc = 2
            elif live_flag(sd):      # completed live with nothing NOT CHECKED: now the pending file may drop the handled events
                if len(kept) != len(pending):
                    atomic_write(pend_p, kept)
                written = True
        except Exception as e:      # noqa: BLE001
            out("NOT CHECKED: done-check did not run (%s: %s), the merge stays recorded" % (type(e).__name__, " ".join(str(e).split())[:200]))
            rc = 2
    if kept is not None and not written and (a.no_done_check or not any(_is_merged(e) for e in pending)) and len(kept) != len(pending):
        atomic_write(pend_p, kept)      # no done-check to wait for (it is off, or no merge event is pending)
    rc = max(rc, rrc)
    if trc == 1:
        rc = max(rc, 1)
    elif trc != 0:
        rc = 2
    w, so, sn = counters(text)
    ts = (now or datetime.datetime.now(DUBAI)).strftime("%Y-%m-%d %H:%M")
    out("merge-tick-run %s poll=%s events=%d written=%s sweep_orders=%s sent=%s exit=%d" % (ts, status["v"], len(pending), w, so, sn, rc))
    return rc


if __name__ == "__main__":
    import os  # noqa: E402
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("merge_tick_run", main, os.environ.get("BIFROST_HEARTBEATS")))
