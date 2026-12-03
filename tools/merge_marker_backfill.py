#!/usr/bin/env python3
"""merge_marker_backfill --kv [--apply]: write the top-level merge_event marker {pr, merged_at, sha} on each merged KV row (engine 5/6) that has none, from its gh_state (merge_event.backfill_plan / backfill_apply).
Dry by default (lists the rows, writes nothing); --apply writes one compare-and-set write per row, only the merge_event key; a row that changed since the read is skipped. A row with missing facts is one NOT CHECKED line.
Exit 0 = ok, 2 = anything NOT CHECKED, a changed row or no KV. The KV is opened with kv_ledger.cli_open('merge-marker-backfill') (tower python). Never calls GitHub, never sqlite."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from bifrost import kv_ledger, merge_event  # noqa: E402

NAME = "merge-marker-backfill"


def main(argv=None, opener=None):
    ap = argparse.ArgumentParser(description="merge_event marker backfill (row 1937)")
    ap.add_argument("--kv", action="store_true", required=True, help="read the KV")
    ap.add_argument("--apply", action="store_true", help="write the markers (default: dry)")
    a = ap.parse_args(argv)
    kvl = (opener or kv_ledger.cli_open)(NAME)
    if kvl is None:
        return 2
    try:
        plan = merge_event.backfill_plan(kvl.rows())
        res = merge_event.backfill_apply(kvl, plan) if a.apply else {"changed": [], "not_checked": [], "lines": []}
        bad = list(plan["not_checked"]) + ["NOT CHECKED: %s" % x for x in kvl.failed_lines()]
    except kv_ledger.NotChecked as e:
        print(str(e))
        return 2
    except Exception as e:      # a raising KV read is one NOT CHECKED line, never a traceback (KeyboardInterrupt and SystemExit pass)
        print("NOT CHECKED: the KV read failed: %s" % type(e).__name__)
        return 2
    finally:
        kvl.close()
    print("\n".join(plan["lines"] + res["lines"] + bad))
    return 2 if bad or res["changed"] or res["not_checked"] else 0


if __name__ == "__main__":
    sys.exit(main())
