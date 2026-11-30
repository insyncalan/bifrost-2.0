#!/usr/bin/env python3
"""W9-4e: ONE feed run (poll -> Collector -> envelope -> inbox -> ledger append), for cron once a minute. The paths are arguments:

    flock-protected:  python3 tools/feed_events.py --repo owner/name --db LEDGER --state-file FILE --lock-file FILE --run-log FILE [--requester poller]

It is the ledger's writer's job (Dum-E identity on the tower): nothing else writes the ledger. The plan issues closed by hand (ISSUE_CLOSED, ruling B) are appended to closed-by-hand.jsonl next to the run log (--closed-log to move it), once each. One run line is printed and ONE JSON line (the counters + ts) is appended to --run-log for the shadow day job.
A second run while the lock is held does nothing and says so (exit 0). Exit 0 ok/unchanged/skipped, 1 gap (events may be missed, the daily drift covers them), 2 not checked (a failed read or an engine failure).
--kv: the live KV (bucket ITEMS, kv_ledger.cli_open('feed-events'); tower python) instead of --db, DRY ONLY: --kv --events FILE (a json list of Collector events, made by the caller from GitHub: the tool never polls or calls GitHub) prints the plan it would make as guarded KV moves, one `plan:` line each, and writes nothing (no ledger, no state file, no lock, no run log, no closed log, no refresh). --kv with --db is REFUSED (exit 2); --kv with --apply is "NOT CHECKED: --apply is not built for --kv" (exit 2); no readable --events is NOT CHECKED (exit 2). A failed-read key and a row with a stage outside 0..8 or a pair outside the rules are NOT CHECKED (exit 2). The move of an event is read from rules/transitions.json by the engine stage of the row (kv_ledger.row_engine_stage; sub_state rework = 4R): one target = a move (kv_ledger.plan_move), '=' or the same stage = no move, no matching row stage = outside the pipeline (feed.py: github_fact, no move), several targets = NOT CHECKED. The KV holds no event log: the event record itself is not written, a BODY_CHANGED is compared with the row's ready_hash (absent = NOT CHECKED), a TICKET_CREATED has no create path (NOT CHECKED).
LIMIT: the live KV path is NOT CHECKED here (no NATS access); the live ledger path, the requester's allow rule and a real events.list reply are NOT CHECKED here (tests use fakes)."""
import argparse
import fcntl
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import db, feed, kv_ledger, poller  # noqa: E402
import poll_events  # noqa: E402


with open(os.path.join(HERE, "..", "rules", "transitions.json")) as _f:
    _RULES = json.load(_f)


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


def kv_plan(rows, events):
    """PURE. The dry plan of the Collector `events` (list of dicts, in order) over rows = {ticket: KV row dict}. Nothing is written, `rows` is not changed (events of a ticket chain on a working copy).
    -> {moves: [{ticket, event, frm, to, sub}], no_move, outside, body_same, body_ignored, trigger, fact, not_in_list, ticket_less, closed_by_hand, not_checked: [text]}."""
    out = dict(moves=[], no_move=0, outside=0, body_same=0, body_ignored={}, trigger={}, fact={}, not_in_list={}, ticket_less={}, closed_by_hand=[], not_checked=[])
    work = {str(t): r for t, r in rows.items()}
    for ev in events:
        name = ev.get("name") if isinstance(ev, dict) else None
        if not isinstance(name, str):
            out["not_checked"].append("NOT CHECKED: an event has no name: %r" % (ev,))
            continue
        if name == "ISSUE_CLOSED":
            out["closed_by_hand"].append({k: ev.get(k) for k in ("ticket", "actor", "time", "event_id", "evidence")})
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


def run_kv(kvl, events):
    """I/O wrapper: the one read is kvl.rows(); keys it could not read come first as NOT CHECKED lines. Writes nothing."""
    rows = kvl.rows()
    out = kv_plan(rows, events)
    out["not_checked"] = kvl.failed_lines() + out["not_checked"]
    return out


def main_kv(a, out):
    if a.apply:
        print("NOT CHECKED: --apply is not built for --kv", file=sys.stderr)
        return 2
    try:
        if not a.events:
            raise KeyError("--events not given")
        with open(a.events) as f:
            events = json.load(f)
        if not isinstance(events, list) or not all(isinstance(x, dict) for x in events):
            raise ValueError("not a list of events")
    except KeyError:
        out("NOT CHECKED: --events not given (the tool never polls GitHub)")
        return 2
    except (OSError, ValueError):
        out("NOT CHECKED: the events file could not be read")
        return 2
    kvl = kv_ledger.cli_open("feed-events")
    if kvl is None:
        return 2
    try:
        res = run_kv(kvl, events)
    except kv_ledger.NotChecked as x:
        out(str(x))
        return 2
    finally:
        kvl.close()
    out(kv_line(res))
    for x in res["not_checked"]:
        out(x)
    for m in res["moves"]:
        out("plan: ticket %s %s move KV %s -> %s%s (guarded move, not written)" % (m["ticket"], m["event"], m["frm"], m["to"], " sub_state=%s" % m["sub"] if m["sub"] else ""))
    for c in res["closed_by_hand"]:
        out("closed_by_hand: ticket %s (%s) for the closed log, not written" % (c["ticket"], c["actor"]))
    return 2 if res["not_checked"] else 0


def main(argv=None, fetch=None, out=print, clock=time.time, refresh=None):
    ap = argparse.ArgumentParser(description="W9-4e: one feed run")
    for a in ("--repo", "--db", "--state-file", "--lock-file", "--run-log"):
        ap.add_argument(a)      # required without --kv (checked below)
    ap.add_argument("--kv", action="store_true", help="the live KV (bucket ITEMS) instead of --db; DRY plan only; tower python only")
    ap.add_argument("--events", help="with --kv: json list of Collector events made by the caller")
    ap.add_argument("--apply", action="store_true", help="not built for --kv")
    ap.add_argument("--plan-repo", default="insyncalan/clark-plan", help="the repo whose new issues are tickets, not the polled repo")
    ap.add_argument("--closed-log", help="the closed-by-hand list, one JSON line per closed plan issue (default: closed-by-hand.jsonl next to --run-log)")
    ap.add_argument("--requester", default="poller")
    a = ap.parse_args(argv)
    rc = kv_ledger.refuse_cli(a.kv, a.db)
    if rc is not None:
        return rc
    if a.kv:
        return main_kv(a, out)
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
            state = json.load(open(a.state_file)) if os.path.isfile(a.state_file) else {}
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
