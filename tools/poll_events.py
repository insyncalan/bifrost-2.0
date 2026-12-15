#!/usr/bin/env python3
"""W9-4b: one poll of a repo's events through the Dum-E READ op events.list, the new events printed one JSON line each (the Collector's events). Nothing is written to the ledger or the board here.

    python3 tools/poll_events.py --repo owner/name [--plan-repo owner/name] [--since ID] [--state-file FILE] [--requester NAME] [--dry-run]

State (etag, last_id) is kept in --state-file (tmp + os.replace) and moves only on a poll that handed everything on, and is saved AFTER the events were printed (at-least-once delivery); --dry-run reads and prints but never saves it: use it for the FIRST REAL CALL (the shape of a real
reply is NOT CHECKED; the tests use a fake of the contract). A first poll with no state PRIMES (records the newest id, hands nothing on, status primed); --since ID starts from an id. Last line: poll <status> new=N mapped=M skipped=K. Exit 0 ok/unchanged, 1 gap, 2 not checked.
LIMIT: the events are printed, not yet put in the ledger: the step from a Collector event to a ledger envelope is not in main (NOT CHECKED who owns it)."""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
from bifrost import poller  # noqa: E402
from bifrost.collector import Collector  # noqa: E402


def dume_fetch(requester):
    """fetch(repo, etag, page[, per_page]) -> the events.list detail dict, or None when the op did not finish ok. per_page (1-100, the op default is 30) is sent only when given. The real client never raises: an
    over-size page comes back as status 'failed' with 'page too large' in detail.error; that is handed on as {"status": 413, ...} so the poller steps down. The real op's per_page field is NOT live yet (NOT CHECKED)."""
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    import dume_client

    def fetch(repo, etag, page, per_page=None):
        payload = {"repo": repo, "page": page}
        if per_page is not None:
            payload["per_page"] = per_page
        if etag:
            payload["etag"] = etag
        res = dume_client.send("events.list", repo, "", payload, requester, poller.dume_key("poll", repo, etag or "-", page, *(() if per_page is None else (per_page,))) + ":%d" % int(time.time()))
        if poller.too_large(res):
            return {"status": 413, "detail": res.get("detail")}
        return res.get("detail") if dume_client.ok(res) and isinstance(res.get("detail"), dict) else None
    return fetch


def main(argv=None, fetch=None, out=print):
    ap = argparse.ArgumentParser(description="W9-4b: one events poll")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--state-file")
    ap.add_argument("--plan-repo", default="insyncalan/clark-plan", help="the repo whose new issues are tickets (the Collector's plan_repo), not the polled repo")
    ap.add_argument("--since", type=int, help="first poll only: hand on the events newer than this id instead of priming")
    ap.add_argument("--requester", default="poller")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        state = {}
        if a.state_file and os.path.isfile(a.state_file):
            with open(a.state_file) as f:
                state = json.load(f)
        if not isinstance(state, dict):
            raise ValueError("state")
    except (OSError, ValueError, RecursionError, MemoryError):      # row 2183
        out("poll not_checked new=0 mapped=0 skipped=0 (the state file is not readable)")
        return 2
    got = []
    col = Collector(emit=got.append, plan_repo=a.plan_repo)
    if a.since is not None and state.get("last_id") is None:
        state["last_id"] = a.since
    try:
        r = poller.poll_once(fetch or dume_fetch(a.requester), a.repo, state, col.ingest)
    except Exception as e:      # noqa: BLE001  (a crash is not_checked, never "no change")
        out("poll not_checked new=0 mapped=0 skipped=0 (crash: %s)" % type(e).__name__)
        return 2
    for e in got:      # print FIRST, then save: at-least-once (a crash between them prints the events again; the Collector and the ledger drop an id they already have), never lost
        out(json.dumps(e, sort_keys=True))
    if a.state_file and not a.dry_run and r["status"] in ("ok", "unchanged", "primed", "gap"):
        tmp = a.state_file + ".tmp"
        with open(tmp, "w") as f:
            json.dump(state, f)
        os.replace(tmp, a.state_file)
    out("poll %s new=%d mapped=%d skipped=%d collector_skipped=%d other_repo=%d%s" % (r["status"], r["new"], r["mapped"], len(r["skipped"]), len(col.skipped), r["other_repo"], (" (%s)" % r["why"]) if r["why"] else ""))
    return {"ok": 0, "unchanged": 0, "primed": 0, "gap": 1, "ahead": 2}.get(r["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
