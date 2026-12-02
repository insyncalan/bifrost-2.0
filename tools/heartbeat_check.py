#!/usr/bin/env python3
"""P0 (C14): the heartbeat check. One run reads the heartbeat file (--file or env BIFROST_HEARTBEATS) and prints one line; a job with no heartbeat for two of its intervals gets ONE escalation to Jarvis and Wanda.

    python3 tools/heartbeat_check.py --file FILE [--live]

Shadow first (plan O8): without --live the escalation is only PRINTED ("would escalate ..."), never sent. --live is refused until a real notifier is wired here: NOT CHECKED, no notifier seam exists in engine/bifrost yet.
Exit 0 = nothing missing, 1 = a job is missing, 2 = NOT CHECKED (no heartbeat file given, or a file that cannot be read or holds a bad beat)."""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
from bifrost import heartbeat  # noqa: E402


def main(argv=None, now=None, notify=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=os.environ.get("BIFROST_HEARTBEATS"))
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args(argv)
    if not a.file:
        print("heartbeat_check NOT CHECKED: no heartbeat file (--file or BIFROST_HEARTBEATS)")
        return 2
    if a.live and notify is None:
        print("heartbeat_check NOT CHECKED: --live has no notifier wired")
        return 2
    sent = notify or (lambda to, text: print("would escalate to %s: %s" % ("+".join(to), text)))
    try:
        missing = heartbeat.check(a.file, int(now if now is not None else time.time()), heartbeat.JOBS, sent, record=bool(notify))
        never = heartbeat.never_seen(a.file, heartbeat.JOBS)
    except heartbeat.BeatsUnreadable:
        print("heartbeat_check NOT CHECKED: heartbeat file unreadable")
        return 2
    print("heartbeat_check missing=%d never_seen=%d%s" % (len(missing), len(never), " (" + ",".join(missing) + ")" if missing else ""))
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
