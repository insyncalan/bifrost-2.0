#!/usr/bin/env python3
"""check_read_record: READ ONLY. For the given rows prints gh_state.head_sha[:8], the row's read_record and whether the gate (tower-patch/stage7_read_record.patch) would count it. No write.
Run on the tower with the tower python:   ~/wo/venv/bin/python engine/live_kv/check_read_record.py [rows...]
Written without NATS access: the author could not run it. Not a test file."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import kv_ledger, read_record  # noqa: E402


def report(row):
    """PURE. (head8, read_record, counts: bool, why) for one row dict; counts follows the gate patch: well-formed record on the row's head, reader not the owner."""
    g = (row or {}).get("gh_state") if isinstance(row, dict) else None
    head = ((g or {}).get("head_sha") or "")[:8] or None if isinstance(g, dict) else None
    rr = row.get("read_record") if isinstance(row, dict) else None
    if not isinstance(rr, dict):
        return head, None, False, "no read_record"
    ok = (isinstance(rr.get("sha8"), str) and len(rr["sha8"]) == 8 and rr.get("verdict") in read_record.VERDICTS
          and isinstance(rr.get("by"), str) and rr["by"].strip() and read_record.at_value(rr.get("at")) is not None)
    if not ok:
        return head, rr, False, "record is not well-formed"
    if rr["by"].strip().lower() == str(row.get("owner") or "").lower():
        return head, rr, False, "reader is the row's owner"
    if head is None or rr["sha8"] != head:
        return head, rr, False, "record is on head %s, the row's head is %s" % (rr["sha8"], head)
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
