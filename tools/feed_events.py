#!/usr/bin/env python3
"""W9-4e: ONE feed run (poll -> Collector -> envelope -> inbox -> ledger append), for cron once a minute. The paths are arguments:

    flock-protected:  python3 tools/feed_events.py --repo owner/name --db LEDGER --state-file FILE --lock-file FILE --run-log FILE [--requester poller]

It is the ledger's writer's job (Dum-E identity on the tower): nothing else writes the ledger. The plan issues closed by hand (ISSUE_CLOSED, ruling B) are appended to closed-by-hand.jsonl next to the run log (--closed-log to move it), once each. One run line is printed and ONE JSON line (the counters + ts) is appended to --run-log for the shadow day job.
A second run while the lock is held does nothing and says so (exit 0). Exit 0 ok/unchanged/skipped, 1 gap (events may be missed, the daily drift covers them), 2 not checked (a failed read or an engine failure).
--kv --apply --state-file FILE (row 1918, live ticket intake): polls events.list (GET) with the state file, reads the title with ONE issue.get per NEW ticket, and creates the stage 0 KV row (stage, title, src, by, ts; no owner, no stage_numbering) through the guarded write (mode create) ONLY, by feed-intake; a key that is there is `exists`, never touched; a failed read or write is NOT CHECKED for that ticket (the next is still done, exit 2, the poll state is kept so the event is read again); an events.list gap is NOT CHECKED. OPT-IN (row 1945): --apply creates rows ONLY when the env BIFROST_FEED_INTAKE_LIVE is exactly 1 (after strip); unset or any other text = dry: nothing polled, read or written, `intake: live switch not set, dry`, exit 0. No cron line with --apply is installed by anyone until this row is merged and the tower owner has set BIFROST_FEED_INTAKE_LIVE=1 on purpose. --max-creates N (default 20, below 1 is REFUSED, exit 1) caps the creates of one run: the rest are `deferred: ticket T` lines and the poll state is NOT advanced, so the next run reads them again. The stored title has control characters replaced by a space and is cut at 256 (NOT CHECKED note, the row is still created). The last line is `intake: created=N deferred=M not_checked=K`. KNOWN LIMIT (poison ticket): a ticket whose issue.get or write keeps failing keeps the poll state at the old last_id, so every run reads again from the same id and exits 2 until it is fixed; the tickets after it are still created (idempotent); a retry cap per ticket is a later row. Lock: STATE.lock (held = nothing done, exit 0). --apply with --events is not built (exit 2). --repo defaults to --plan-repo. Reads on a dry run: the events file and the KV rows (0 issue.get, 0 writes); it prints one `feed intake` shadow line (events, kinds, new, exists, not_checked, the first new ticket numbers).
--kv without --apply: the live KV (bucket ITEMS, kv_ledger.cli_open('feed-events'); tower python) instead of --db, DRY ONLY: --kv --events FILE (a json list of Collector events, made by the caller from GitHub: the tool never polls or calls GitHub) prints the plan it would make as guarded KV moves, one `plan:` line each, and writes nothing (no ledger, no state file, no lock, no run log, no closed log, no refresh). --kv with --db is REFUSED (exit 2); no readable --events is NOT CHECKED (exit 2). A failed-read key and a row with a stage outside 0..8 or a pair outside the rules are NOT CHECKED (exit 2). The move of an event is read from rules/transitions.json by the engine stage of the row (kv_ledger.row_engine_stage; sub_state rework = 4R): one target = a move (kv_ledger.plan_move), '=' or the same stage = no move, no matching row stage = outside the pipeline (feed.py: github_fact, no move), several targets = NOT CHECKED. The KV holds no event log: the event record itself is not written, a BODY_CHANGED is compared with the row's ready_hash (absent = NOT CHECKED), a TICKET_CREATED with no row is planned as a stage 0 create (row 1918; kv_plan without intake= keeps the old NOT CHECKED).
LIMIT: the live KV path is NOT CHECKED here (no NATS access); the live ledger path, the requester's allow rule and a real events.list reply are NOT CHECKED here (tests use fakes)."""
import argparse
import fcntl
import json
import os
import stat
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import db, feed, kv_intake, kv_ledger, poller  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
import poll_events  # noqa: E402
import exit_tick  # noqa: E402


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


def _print_plan(res, out):
    for x in res["not_checked"]:
        out(x)
    for m in res["moves"]:
        out("plan: ticket %s %s move KV %s -> %s%s (guarded move, not written)" % (m["ticket"], m["event"], m["frm"], m["to"], " sub_state=%s" % m["sub"] if m["sub"] else ""))
    for c in res["closed_by_hand"]:
        out("closed_by_hand: ticket %s (%s) for the closed log, not written" % (c["ticket"], c["actor"]))


def main_kv(a, out, fetch=None, send=None, clock=time.time):
    if a.apply and a.events:
        print("NOT CHECKED: --apply is not built for --kv", file=sys.stderr)      # --apply polls GitHub itself; a caller's events file is dry only
        return 2
    if a.apply:
        return main_kv_apply(a, out, fetch, send, clock)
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


def main_kv_apply(a, out, fetch, send, clock):
    """--kv --apply --state-file FILE: poll events.list (GET), read the title with one issue.get per NEW ticket, create the stage 0 row through guard.write mode create ONLY. Exit 0 clean, 1 REFUSED before anything ran, 2 NOT CHECKED."""
    if not a.state_file:
        out("NOT CHECKED: --apply needs --state-file")
        return 2
    if a.max_creates < 1:
        out("REFUSED: --max-creates must be 1 or more")
        return 1
    if os.environ.get(KILL_ENV, "").strip() != LIVE_VALUE:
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
        return _apply_locked(a, out, fetch, send, clock)
    except Exception as e:      # noqa: BLE001  (a crash is NOT CHECKED, never a traceback)
        out("NOT CHECKED: feed intake crashed: %s" % type(e).__name__)
        return 2
    finally:
        lock.close()


def _apply_locked(a, out, fetch, send, clock):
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
        return _apply_open(a, out, fetch, send, clock, kvl, state)
    finally:
        _close(kvl)


def _apply_open(a, out, fetch, send, clock, kvl, state):
    if send is None:
        sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
        import dume_client
        send = dume_client.send
    get_send = _GetOnly(send)
    got = []
    col = Collector(emit=got.append, plan_repo=a.plan_repo)
    try:
        r = poller.poll_once(fetch or poll_events.dume_fetch(a.requester), a.repo or a.plan_repo, state, col.ingest)
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: events.list raised %s, nothing created" % type(e).__name__)
        return 2
    nc = []
    if r["status"] == "not_checked":
        out("feed intake poll=not_checked (%s)" % r["why"])
        return 2
    if r["status"] == "gap":
        nc.append("NOT CHECKED: events.list gap: events may have been missed between polls, no row is created for what was not seen (the daily drift check covers it)")
    try:
        res = run_kv(kvl, got, intake=True, plan_repo=a.plan_repo)
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    except Exception as e:      # noqa: BLE001
        out("NOT CHECKED: the KV read raised %s, nothing created" % type(e).__name__)
        return 2
    now = int(clock())
    run = [0]

    def get_title(t):
        run[0] += 1
        key = poller.dume_key("intake-get", a.plan_repo, t, now, run[0])
        return get_send("issue.get", a.plan_repo, str(t), {}, a.requester, key, "feed intake: the title of a new ticket", wait=90)
    ap = kv_intake.apply_creates(kvl, res["creates"], get_title, a.plan_repo, a.max_creates)
    lines = nc + res["not_checked"] + ap["not_checked"]      # exit 2 when any
    out(intake_line(len(got), _kinds(got), res, " poll=%s polled=%d mapped=%d" % (r["status"], r["new"], r["mapped"]), "apply created=%d" % len(ap["created"])))
    _print_plan(res, out)
    for t, rev in ap["created"]:
        out("created KV row %s stage 0 (rev %s); %s" % (t, rev, OWNER_NOTE))
    for t in res["exists"] + ap["exists"]:
        out("exists: KV row %s, not touched" % t)
    for t in ap["deferred"]:
        out("deferred: ticket %s" % t)
    for x in nc + ap["not_checked"]:
        out(x)
    out("intake: created=%d deferred=%d not_checked=%d" % (len(ap["created"]), len(ap["deferred"]), len(lines)))
    if not ap["transient"] and not res["unread_hit"] and not ap["deferred"]:      # a failed read or write, or an event skipped for an unread KV key, keeps the poll state: the event is read again next run (a create is idempotent)
        try:
            tmp = a.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump(state, f)
            os.replace(tmp, a.state_file)
        except OSError:
            out("NOT CHECKED: the state file could not be written")
            return 2
    return 2 if lines else 0


def main(argv=None, fetch=None, out=print, clock=time.time, refresh=None, send=None):
    ap = argparse.ArgumentParser(description="W9-4e: one feed run")
    for a in ("--repo", "--db", "--state-file", "--lock-file", "--run-log"):
        ap.add_argument(a)      # required without --kv (checked below)
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; DRY plan only; tower python only")
    ap.add_argument("--events", help="with --kv: json list of Collector events made by the caller")
    ap.add_argument("--apply", action="store_true", help="with --kv: poll events.list (needs --state-file; --repo defaults to --plan-repo) and create the stage 0 KV row of each new ticket through the guarded write, create only; needs the env BIFROST_FEED_INTAKE_LIVE=1, else dry; no cron line with --apply until the owner has set it; dry without it")
    ap.add_argument("--max-creates", type=int, default=kv_intake.DEFAULT_MAX_CREATES, help="with --kv --apply: at most N rows created per run (default 20, below 1 is REFUSED); the rest are deferred and read again next run")
    ap.add_argument("--plan-repo", default="insyncalan/clark-plan", help="the repo whose new issues are tickets, not the polled repo")
    ap.add_argument("--closed-log", help="the closed-by-hand list, one JSON line per closed plan issue (default: closed-by-hand.jsonl next to --run-log)")
    ap.add_argument("--requester", default="poller")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        return main_kv(a, out, fetch, send, clock)
    if a.apply or a.events:
        ap.error("--apply and --events are for --kv")
    for k in ("repo", "db", "state_file", "lock_file", "run_log"):
        if not getattr(a, k):
            ap.error("--%s is required (or --kv)" % k.replace("_", "-"))
    lock = open(a.lock_file, "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        out("feed skipped: another run holds the lock")
        return 0
    try:
        if not os.path.isfile(a.db):
            out("feed poll=not_checked (the ledger file is not there)")
            return 2
        try:
            state = _read_json(a.state_file) if os.path.isfile(a.state_file) else {}
            if not isinstance(state, dict):
                raise ValueError("state")
        except (OSError, ValueError):
            out("feed poll=not_checked (the state file is not readable)")
            return 2

        def save(s):
            tmp = a.state_file + ".tmp"
            with open(tmp, "w") as f:
                json.dump(s, f)
            os.replace(tmp, a.state_file)
        con = db.migrate(db.connect(a.db))
        now = int(clock())
        c = feed.run_once(con, fetch or poll_events.dume_fetch(a.requester), a.repo, state, now, save, a.plan_repo, refresh or dume_refresh(a.plan_repo, a.requester))
        closed_log = a.closed_log or os.path.join(os.path.dirname(os.path.abspath(a.run_log)), "closed-by-hand.jsonl")
        append_closed(closed_log, c["closed_by_hand"], now)
        with open(a.run_log, "a") as f:
            f.write(json.dumps(dict(c, ts=now), sort_keys=True) + "\n")
        out(feed.line(c))
        return 2 if c["poll"] == "not_checked" or c["engine_error"] else 1 if c["poll"] == "gap" else 0
    except Exception as e:      # noqa: BLE001  (a crash is not_checked, never "no change")
        out("feed poll=not_checked (crash: %s)" % type(e).__name__)
        return 2
    finally:
        lock.close()


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
    from bifrost import heartbeat  # noqa: E402
    sys.exit(heartbeat.run("feed_events", main, os.environ.get("BIFROST_HEARTBEATS")))
