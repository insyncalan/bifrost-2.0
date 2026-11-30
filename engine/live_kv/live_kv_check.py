#!/usr/bin/env python3
"""live_kv_check: read-only checks of the LIVE KV (bucket ITEMS), run on the tower with the tower python (~/wo/venv/bin/python). NOT a test file.
It never writes, never prints a credential, and says NOT CHECKED (exit 2) when the KV cannot be reached. Written without NATS access: this path has not been run by its author.

  ~/wo/venv/bin/python engine/live_kv/live_kv_check.py pickup 1388 1389 --quote "<pickup words>" [--queue q.json ... the pickup_path input files]
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import kv_ledger  # noqa: E402
import pickup_path  # noqa: E402


def check_pickup(kvl, tickets, quote="live_kv_check", head=None, inputs=None):
    """Read the live rows and print the pickup plan for `tickets` (dry: apply is never passed). -> the run_kv result (also printed as JSON)."""
    head = head or subprocess.run(["git", "-C", ROOT, "rev-parse", "origin/main"], capture_output=True, text=True, check=True).stdout.strip()
    out = pickup_path.run_kv(kvl, [str(t) for t in tickets], head, quote, inputs or {}, apply=False)
    print(json.dumps(out, indent=1, sort_keys=True))
    for r in out["rows"]:
        print("%s: %s%s" % (r["ticket"], r["action"], " (%s)" % r["skipped"] if r.get("skipped") else ""))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("what", choices=["pickup"])
    ap.add_argument("tickets", nargs="+")
    ap.add_argument("--quote", default="live_kv_check")
    ap.add_argument("--head")
    for k in pickup_path.INPUTS:
        ap.add_argument("--" + k.replace("_", "-"), dest=k)
    a = ap.parse_args(argv)
    try:
        kvl = kv_ledger.open_live(by="live-kv-check")
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    try:
        out = check_pickup(kvl, a.tickets, a.quote, a.head, {k: getattr(a, k) for k in pickup_path.INPUTS})
    finally:
        kvl.close()
    return pickup_path.kv_exit(out)


if __name__ == "__main__":
    sys.exit(main())
