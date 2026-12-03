#!/usr/bin/env python3
"""rework_jobs (row N8c): the producer of the --jobs json that tools/rework_extra.py reads.

    python3 tools/rework_jobs.py --out FILE     (the KV is only read; the one file written is FILE)

One entry per ticket at 4R (rework_tick.kv_tickets): {"pr": gh_state.pr, "failed_head": rework_job.head, "fixed_head": gh_state.head_sha}.
The PR is a plain int (not a bool, float or text) from 1 to 10**9, the heads 40 lowercase hex. A ticket with a fact that cannot be read is left out and listed
"NOT CHECKED: ticket <t>: <reason>"; so is a key whose read failed. The write is atomic (pickup_queue.write_list); on a failed read or write the old file stays.
Exit: 0 every ticket complete, 2 any ticket NOT CHECKED or the KV/file could not be read or written. Nothing is written to the KV, GitHub or any outbox.
LIMIT: not run against the live KV (NOT CHECKED)."""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
import exit_tick  # noqa: E402  (safe_line)
import pickup_queue  # noqa: E402  (write_list: the one atomic writer)
import rework_prs  # noqa: E402  (live_reader, SHA)
import rework_tick  # noqa: E402  (kv_tickets)

PR_MAX = 10 ** 9


def _obj(x):
    return x if isinstance(x, dict) else {}


def jobs_of(rows, failed):
    """PURE. ({ticket: {pr, failed_head, fixed_head}}, [NOT CHECKED lines]) over the rows at 4R plus every key whose read failed."""
    tickets, _ = rework_tick.kv_tickets(rows, {})
    jobs, nc = {}, []
    for t in tickets:
        r = rows[t]
        gh, job = _obj(r.get("gh_state")), _obj(r.get("rework_job"))
        pr, fixed, failed_head = gh.get("pr"), rework_prs._sha(gh.get("head_sha")), rework_prs._sha(job.get("head"))
        why = None
        if type(pr) is not int or not 0 < pr <= PR_MAX:
            why = "no PR number in gh_state.pr"
        elif fixed is None:
            why = "no fixed head in gh_state.head_sha"
        elif failed_head is None:
            why = "no failed head in rework_job.head"
        if why:
            nc.append("NOT CHECKED: ticket %s: %s" % (exit_tick.safe_line(t), why))
        else:
            jobs[t] = {"pr": pr, "failed_head": failed_head, "fixed_head": fixed}
    for t, cls in sorted((failed or {}).items(), key=lambda kv: str(kv[0])):
        nc.append("NOT CHECKED: ticket %s: read of the ticket failed: %s" % (exit_tick.safe_line(str(t)), exit_tick.safe_line(str(cls))))
    return jobs, nc


def main(argv=None, reader=None, out=print):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, metavar="FILE")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    try:
        rows, failed = (reader or rework_prs.live_reader)()
        jobs, nc = jobs_of(rows, failed)
        pickup_queue.write_list(os.path.abspath(a.out), json.dumps(jobs, indent=1, sort_keys=True, allow_nan=False) + "\n")
    except Exception as e:      # noqa: BLE001  any error: one line, rc 2 (cron), never a traceback; KeyboardInterrupt and SystemExit pass
        out("NOT CHECKED: rework_jobs did not run (%s)" % type(e).__name__)
        return 2
    for ln in nc:
        out(ln)
    out("rework-jobs entries=%d not_checked=%d written=%s" % (len(jobs), len(nc), exit_tick.safe_line(os.path.abspath(a.out))))
    return 2 if nc else 0


if __name__ == "__main__":
    sys.exit(main())
