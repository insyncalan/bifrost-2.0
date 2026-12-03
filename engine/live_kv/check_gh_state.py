#!/usr/bin/env python3
"""check_gh_state: READ ONLY. For the given rows (default 1518 1581 1584 1293 1702 1703 1713) prints the Merged gate (KV 7) inputs the row has in gh_state and which are missing (gh_state_writer.missing_for_stage7). No write.
The READ APPROVE on the head lives outside the row and is not checked here. Run on the tower with the tower python:   ~/wo/venv/bin/python engine/live_kv/check_gh_state.py [rows...]
Written without NATS access: the author could not run it. Not a test file."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import gh_state_writer, kv_ledger  # noqa: E402

ROWS = ["1518", "1581", "1584", "1293", "1702", "1703", "1713"]


def report(row):
    """PURE. (have: text, missing: [gate messages]) for one row dict."""
    g = (row or {}).get("gh_state") if isinstance(row, dict) else None
    g = g if isinstance(g, dict) else {}
    have = "pr=%s pr_state=%s merged_at=%s head_sha=%s merge_sha=%s tests_runs=%d" % (
        (row or {}).get("pr"), g.get("pr_state"), g.get("merged_at"), (g.get("head_sha") or "")[:8] or None, (g.get("merge_sha") or "")[:8] or None,
        len((g.get("checks") or {}).get("runs") or []) if isinstance(g.get("checks"), dict) else 0)
    return have, gh_state_writer.missing_for_stage7(row)


def main(argv=None):
    tickets = list(argv if argv is not None else sys.argv[1:]) or ROWS
    kvl = kv_ledger.cli_open("check-gh-state")
    if kvl is None:
        return 2
    try:
        rc = 0
        for t in tickets:
            try:
                got = kvl.get(t)
            except kv_ledger.NotChecked as e:
                print("%s: %s" % (t, e))
                rc = 2
                continue
            if not got:
                print("%s: NOT CHECKED: no row" % t)
                rc = 2
                continue
            have, miss = report(got[0])
            print("%s: stage %s; %s" % (t, got[0].get("stage"), have))
            for m in miss:
                print("    missing: %s" % m)
            if not miss:
                print("    gate inputs in the row: complete (the read APPROVE is outside the row, not checked)")
        return rc
    finally:
        kvl.close()


if __name__ == "__main__":
    sys.exit(main())
