#!/usr/bin/env python3
"""Replay engine/bifrost/merge_path.engine_events over collector events and print one JSON line per merge.
Usage: python3 tools/replay_p7_d1.py EVENTS.jsonl [EVENTS2.jsonl ...]   (files are read in order as one stream; one collector event, a JSON object, per line)
Output per MERGED: {"pr", "merge_sha", "tree", "tested_sha", "outside_pipeline", "sha_mismatch"}. Read only, stdlib plus the engine's merge_path, no network."""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "engine"))
from bifrost import merge_path  # noqa: E402


def load(paths):
    events = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if line.strip():
                    try:
                        e = json.loads(line)
                    except ValueError as ex:
                        raise SystemExit("%s line %d: not JSON (%s)" % (p, n, ex))
                    if not isinstance(e, dict):
                        raise SystemExit("%s line %d: not a JSON object" % (p, n))
                    events.append(e)
    return events


def replay(events):
    merged_in = [e for e in events if e.get("name") == "MERGED"]
    out = [e for e in merge_path.engine_events(events) if e["type"] == "MERGED"]
    for src, e in zip(merged_in, out):      # engine_events gives one MERGED per input MERGED, in order
        yield {"pr": e["ticket"], "merge_sha": e["merge_sha"], "tree": src.get("tree"), "tested_sha": e["tested_sha"],
               "outside_pipeline": e["outside_pipeline"], "sha_mismatch": e["sha_mismatch"]}


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    for row in replay(load(argv)):
        print(json.dumps(row))


if __name__ == "__main__":
    main(sys.argv[1:])
