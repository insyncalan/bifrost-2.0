#!/usr/bin/env python3
"""merge_tick --kv --events FILE: the live merge tick (Alan via Wanda 14:21, NO SHADOW). FILE is a json list of collector events (the shape collector._ev makes); every github MERGED event is written to the KV
(merge_event.kv_merge_tick, live=True: one compare-and-set write per ticket, engine 5 + gh_state, never a raw overwrite, never sqlite). A merge the KV refuses (numbering-2 row, a stage the table cannot take to 5,
a guard refusal, a pr that is not the row's) is listed as not checked and retried next run; a ticket already merged writes 0. Exit 0 = every event written or already there, 2 = anything NOT CHECKED or the KV not reachable.
The KV is opened with kv_ledger.cli_open('merge-tick') (tower python); no KV = one line, exit 2, no fallback. Never calls GitHub. LIMIT: not run against the live KV (NOT CHECKED); shadow exists only as a test hook of kv_merge_tick."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, merge_event  # noqa: E402

NAME = "merge-tick"


def lines(rep):
    out = ["merge tick written=%d checked=%d ignored=%d not_checked=%d" % (rep["writes"], len(rep["checked"]), rep.get("ignored", 0), len(rep["not_checked"]))]
    out += ["NOT CHECKED: ticket %s: %s" % (x["ticket"], x["why"]) for x in rep["not_checked"]]
    return out


def main(argv=None, opener=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--kv", action="store_true")
    ap.add_argument("--db")
    ap.add_argument("--events")
    a = ap.parse_args(argv)
    if not a.kv:
        print("usage: --kv is required (this tool has no sqlite mode)", file=sys.stderr)
        return 2
    r = kv_ledger.refuse_cli(a.kv, a.db)
    if r is not None:
        return r
    if not a.events:
        print("usage: --events FILE is required", file=sys.stderr)
        return 2
    try:
        evs = json.load(open(a.events))
        if not isinstance(evs, list):
            raise ValueError("events must be a list")
    except (OSError, ValueError) as e:
        print("NOT CHECKED: events file: %s" % e, file=sys.stderr)
        return 2
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        rep = merge_event.kv_merge_tick(kvl, evs)
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    finally:
        kvl.close()
    print("\n".join(lines(rep)))
    return 2 if rep["not_checked"] else 0


if __name__ == "__main__":
    sys.exit(main())
