#!/usr/bin/env python3
"""W9-4b: one poll of a repo's events through the Dum-E READ op events.list, the new events printed one JSON line each (the Collector's events). Nothing is written to the ledger or the board here.

    python3 tools/poll_events.py --repo owner/name [--state-file FILE] [--requester NAME] [--dry-run]

State (etag, last_id) is kept in --state-file and moves only on a poll that handed everything on; --dry-run reads and prints but never saves it: use it for the FIRST REAL CALL (the shape of a real
reply is NOT CHECKED; the tests use a fake of the contract). Last line: poll <status> new=N mapped=M skipped=K. Exit 0 ok/unchanged, 1 gap, 2 not checked.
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
    """fetch(repo, etag, page) -> the events.list detail dict, or None when the op did not finish ok."""
    sys.path.insert(0, os.path.join(HERE, "..", "engine", "tower"))
    import dume_client

    def fetch(repo, etag, page):
        payload = {"repo": repo, "page": page}
        if etag:
            payload["etag"] = etag
        res = dume_client.send("events.list", repo, "", payload, requester, "poll:%s:%s:%d:%d" % (repo, etag or "-", page, int(time.time())))
        return res.get("detail") if dume_client.ok(res) and isinstance(res.get("detail"), dict) else None
    return fetch


def main(argv=None, fetch=None, out=print):
    ap = argparse.ArgumentParser(description="W9-4b: one events poll")
    ap.add_argument("--repo", required=True)
    ap.add_argument("--state-file")
    ap.add_argument("--requester", default="poller")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    try:
        state = json.load(open(a.state_file)) if a.state_file and os.path.isfile(a.state_file) else {}
        if not isinstance(state, dict):
            raise ValueError("state")
    except (OSError, ValueError):
        out("poll not_checked new=0 mapped=0 skipped=0 (the state file is not readable)")
        return 2
    col = Collector(emit=lambda e: out(json.dumps(e, sort_keys=True)), plan_repo=a.repo)
    try:
        r = poller.poll_once(fetch or dume_fetch(a.requester), a.repo, state, col.ingest)
    except Exception as e:      # noqa: BLE001  (a crash is not_checked, never "no change")
        out("poll not_checked new=0 mapped=0 skipped=0 (crash: %s)" % type(e).__name__)
        return 2
    if a.state_file and not a.dry_run and r["status"] in ("ok", "unchanged", "gap"):
        json.dump(state, open(a.state_file, "w"))
    out("poll %s new=%d mapped=%d skipped=%d collector_skipped=%d%s" % (r["status"], r["new"], r["mapped"], len(r["skipped"]), len(col.skipped), (" (%s)" % r["why"]) if r["why"] else ""))
    return {"ok": 0, "unchanged": 0, "gap": 1}.get(r["status"], 2)


if __name__ == "__main__":
    sys.exit(main())
