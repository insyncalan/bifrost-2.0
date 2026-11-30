#!/usr/bin/env python3
"""check_read_record: READ ONLY. For the given rows prints gh_state.head_sha[:8], the row's read_record and whether the gate (tower-patch/stage7_read_record.patch) would count it. No write.
Run on the tower with the tower python:   ~/wo/venv/bin/python engine/live_kv/check_read_record.py [rows...]
The pure rules (latest, report) are tested in engine/tests/test_check_read_record.py without NATS; main() is not (it needs the KV). It sees the row's own record only: WO reads on the same head are not read here (others=())."""
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import kv_ledger, read_record  # noqa: E402


def latest(reads):
    """PURE. The deciding verdict of [(at, verdict)] as the gate sorts them: the later `at` wins; EQUAL at falls to the verdict text, CHANGES sorts after APPROVE so CHANGES wins a tie. None for no reads."""
    return (sorted(reads) or [(None, None)])[-1][1]


def report(row, now=None, others=()):
    """PURE. (head8, read_record, counts: bool, why) for one row dict, the OLD row as it stands (never a row being written). counts follows the gate patch: record on the row's exact head (sha8 of 8 chars), verdict APPROVE|CHANGES, `by` present and not the owner, `commenter` equal to `by` (trimmed, case-insensitive), `at` a finite number (not bool, not text) > 0 and <= now, and the record is the deciding read: the later `at` wins, equal `at` CHANGES wins. others = [(at, verdict)] of other reads on the same head (WO reads), default none."""
    now = time.time() if now is None else now
    g = (row or {}).get("gh_state") if isinstance(row, dict) else None
    head = ((g or {}).get("head_sha") or "")[:8] or None if isinstance(g, dict) else None
    rr = row.get("read_record") if isinstance(row, dict) else None
    if not isinstance(rr, dict):
        return head, None, False, "no read_record"
    at = rr.get("at")
    ok = (isinstance(rr.get("sha8"), str) and len(rr["sha8"]) == 8 and rr.get("verdict") in read_record.VERDICTS
          and isinstance(rr.get("by"), str) and bool(rr["by"].strip())
          and isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) and 0 < at)
    if not ok:
        return head, rr, False, "record is not well-formed"
    if at > now:
        return head, rr, False, "at is in the future"
    if not isinstance(rr.get("commenter"), str) or rr["commenter"].strip().lower() != rr["by"].strip().lower():
        return head, rr, False, "commenter is missing or is not the reader (by)"
    if rr["by"].strip().lower() == str(row.get("owner") or "").strip().lower():
        return head, rr, False, "reader is the row's owner"
    if head is None or rr["sha8"] != head:
        return head, rr, False, "record is on head %s, the row's head is %s" % (rr["sha8"], head)
    if latest([(at, rr["verdict"])] + list(others)) != rr["verdict"]:
        return head, rr, False, "a later read (or an equal-time CHANGES) decides instead"
    return head, rr, True, "counts as a %s read on the exact head" % rr["verdict"]


def main(argv=None):
    tickets = list(argv if argv is not None else sys.argv[1:])
    if not tickets:
        print("usage: check_read_record.py ROW [ROW...]", file=sys.stderr)
        return 2
    kvl = kv_ledger.cli_open("check-read-record")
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
            head, rr, counts, why = report(got[0])
            print("%s: stage %s; head %s; read_record %s; %s: %s" % (t, got[0].get("stage"), head, rr, "COUNTS" if counts else "does not count", why))
        return rc
    finally:
        kvl.close()


if __name__ == "__main__":
    sys.exit(main())
