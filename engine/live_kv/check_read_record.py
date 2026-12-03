#!/usr/bin/env python3
"""check_read_record: READ ONLY. For the given rows prints gh_state.head_sha[:8], the row's read_record and whether the gate (tower-patch/stage7_read_record.patch) would count it. No write.
Run on the tower with the tower python:   ~/wo/venv/bin/python engine/live_kv/check_read_record.py [rows...]
The pure rules (latest, report, keeper_changes_on_head) are tested in engine/tests/test_check_read_record.py without NATS; main() is not (it needs the KV). It sees the row's own record only: WO reads on the same head are not read here (others=())."""
import json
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


def keeper_changes_on_head(ks, pr, head8):
    """PURE. True when the keeper state ks ({"reads": {"by_cid": {cid: [[pr, sha8, verdict], ...]}}}) holds a CHANGES for PR pr on exactly head8 (ruling (a)). Same scan as the gate patch's rank-0 reads; not readable = False (the caller says NOT CHECKED)."""
    if not isinstance(ks, dict) or not head8:
        return False
    for ls in ((ks.get("reads") or {}).get("by_cid") or {}).values():
        for l in ls or []:
            if isinstance(l, (list, tuple)) and len(l) >= 3 and str(l[0]) == str(pr) and str(l[1])[:8] == head8 and l[2] == "CHANGES":
                return True
    return False


def report(row, now=None, others=(), keeper_changes=False):
    """PURE. (head8, read_record, counts: bool, why) for one row dict, the OLD row as it stands (never a row being written). counts follows the gate patch: record on the row's exact head (sha8 of 8 chars), verdict APPROVE|CHANGES, `by` present and not the owner, `by` and `commenter` valid logins after read_record.norm_name (NFKC, format characters stripped, casefold, ASCII only; else NOT CHECKED, not counted) and equal, `at` a finite number (not bool, not text) > 0 and <= now, and the record is the deciding read: the later `at` wins, equal `at` CHANGES wins. others = [(at, verdict)] of other reads on the same head (WO reads), default none. ruling (a): keeper_changes=True (a keeper-state CHANGES, rank 0, on the row's final head) blocks a record APPROVE whatever its `at` (safe side, no time needed); a record CHANGES is not blocked by it; a keeper APPROVE counts for nothing newer than a rank-1 CHANGES (the `at` rule above stays for rank 1)."""
    now = time.time() if now is None else now
    g = (row or {}).get("gh_state") if isinstance(row, dict) else None
    head = ((g or {}).get("head_sha") or "")[:8] or None if isinstance(g, dict) else None
    rr = row.get("read_record") if isinstance(row, dict) else None
    if not isinstance(rr, dict):
        return head, None, False, "no read_record"
    at = rr.get("at")
    good_at = isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) and 0 < at
    blocker = rr.get("verdict") == "CHANGES" and not (good_at and at <= now)      # row 1892: like the tower patch, a CHANGES with no readable (or a future, zero, negative) time is a BLOCKER, never 'does not count'
    ok = (isinstance(rr.get("sha8"), str) and len(rr["sha8"]) == 8 and rr.get("verdict") in read_record.VERDICTS
          and isinstance(rr.get("by"), str) and bool(rr["by"].strip())
          and (good_at or blocker))
    if not ok:
        return head, rr, False, "record is not well-formed"
    if at is not None and good_at and at > now and not blocker:
        return head, rr, False, "at is in the future"
    kind = read_record.signer_kind(rr["by"])      # row 1892: the gate's rule: an APPROVE by a relay login (any spelling, [bot] form) never counts, a CHANGES by a relay or non-plain name still blocks
    if kind == "relay" and rr["verdict"] == "APPROVE":
        return head, rr, False, "read_record by %s (a relay login) does not count" % rr["by"]
    if not (kind and rr["verdict"] == "CHANGES"):
        by_n, com_n = read_record.norm_name(rr["by"]), read_record.norm_name(rr.get("commenter"))
        if by_n is None or com_n is None:
            return head, rr, False, "by or commenter is missing or is not a plain GitHub login (NFKC, format characters stripped, ASCII only)"
        if com_n != by_n:
            return head, rr, False, "commenter is missing or is not the reader (by)"
        owner = str(row.get("owner") or "")
        if by_n == (read_record.norm_name(owner) or owner.strip().casefold()):
            return head, rr, False, "reader is the row's owner"
    if head is None or rr["sha8"] != head:
        return head, rr, False, "record is on head %s, the row's head is %s" % (rr["sha8"], head)
    if blocker:
        return head, rr, True, "READ CHANGES by %s has no readable time: blocks the Merged gate (KV 7)" % rr["by"]
    if latest([(at, rr["verdict"])] + list(others)) != rr["verdict"]:
        return head, rr, False, "a later read (or an equal-time CHANGES) decides instead"
    if keeper_changes and rr["verdict"] == "APPROVE":
        return head, rr, False, "a keeper CHANGES on the same head blocks a record APPROVE (ruling (a))"
    return head, rr, True, "counts as a %s read on the exact head" % rr["verdict"]


def main(argv=None):
    tickets = list(argv if argv is not None else sys.argv[1:])
    if not tickets:
        print("usage: check_read_record.py ROW [ROW...]", file=sys.stderr)
        return 2
    ks = None
    if os.environ.get("KEEPER_STATE"):
        try:
            with open(os.environ["KEEPER_STATE"]) as f:
                ks = json.load(f)
        except (OSError, ValueError):
            ks = None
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
            row = got[0]
            g = row.get("gh_state") if isinstance(row.get("gh_state"), dict) else {}
            head8 = (g.get("head_sha") or "")[:8]
            kc = keeper_changes_on_head(ks, row.get("pr"), head8) if ks is not None else False
            head, rr, counts, why = report(row, keeper_changes=kc)
            if ks is None:
                why += "; keeper CHANGES NOT CHECKED (set KEEPER_STATE to the keeper-state.json path)"
            print("%s: stage %s; head %s; read_record %s; %s: %s" % (t, got[0].get("stage"), head, rr, "COUNTS" if counts else "does not count", why))
        return rc
    finally:
        kvl.close()


if __name__ == "__main__":
    sys.exit(main())
