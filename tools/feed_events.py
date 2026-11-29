#!/usr/bin/env python3
"""W9-4e: ONE feed run (poll -> Collector -> envelope -> inbox -> ledger append), for cron once a minute. The paths are arguments:

    flock-protected:  python3 tools/feed_events.py --repo owner/name --db LEDGER --state-file FILE --lock-file FILE --run-log FILE [--requester poller]

It is the ledger's writer's job (Dum-E identity on the tower): nothing else writes the ledger. The plan issues closed by hand (ISSUE_CLOSED, ruling B) are appended to closed-by-hand.jsonl next to the run log (--closed-log to move it), once each. One run line is printed and ONE JSON line (the counters + ts) is appended to --run-log for the shadow day job.
A second run while the lock is held does nothing and says so (exit 0). Exit 0 ok/unchanged/skipped, 1 gap (events may be missed, the daily drift covers them), 2 not checked (a failed read or an engine failure).
LIMIT: the live ledger path, the requester's allow rule and a real events.list reply are NOT CHECKED here (tests use fakes)."""
import argparse
import fcntl
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import db, feed, poller  # noqa: E402
import poll_events  # noqa: E402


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


def main(argv=None, fetch=None, out=print, clock=time.time, refresh=None):
    ap = argparse.ArgumentParser(description="W9-4e: one feed run")
    for a in ("--repo", "--db", "--state-file", "--lock-file", "--run-log"):
        ap.add_argument(a, required=True)
    ap.add_argument("--plan-repo", default="insyncalan/clark-plan", help="the repo whose new issues are tickets, not the polled repo")
    ap.add_argument("--closed-log", help="the closed-by-hand list, one JSON line per closed plan issue (default: closed-by-hand.jsonl next to --run-log)")
    ap.add_argument("--requester", default="poller")
    a = ap.parse_args(argv)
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
