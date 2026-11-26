"""25-11 05:59, the Head (M19838 no. 1, FINAL; DR9 'a scope change voids everything'): a SCOPE_CHANGE on a merged row leaves it merged (an alarm), but when that merge is reverted the scan, the checks, the map, the read and the
builder of the old scope do not come back. LIMIT: POINTS_EDITED and the other text events on a merged row are not ruled here; a revert with no scope change keeps its evidence as before (DONE.json: the checks and a read again)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

SCOPE = {"kind": "SCOPE_CHANGE"}
MAP = {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}


def restamp(t, builder=True):
    h = t.s["body_hash"]
    t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True})
    t.refused("Product Manager", {"kind": "READY_SIGNED", "hash": h})
    if builder:
        t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": h})


def read_and_merge(t, head=H1):
    t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40}) is None


class ScopeAfterMerge(unittest.TestCase):
    def test_the_old_scope_s_evidence_does_not_come_back_with_the_revert(self):
        for step in (7, 8):
            t = XT(step)
            at = t.stage
            t.do("Head", dict(SCOPE))
            self.assertEqual((t.stage, bool(t.s["edit_alarm"]), t.s["builder"]["actor"]), (at, True, "fde-9"))
            t.do("CI", {"kind": "PR_REVERTED"})
            self.assertEqual((t.s["builder"], t.s["map"], t.s["ci_scan"], t.s["checks"], t.s["pt_ok"], t.s["read"], t.s["merge_state"]), (None, None, None, {}, None, None, None))
            self.assertEqual((t.s["pr"]["state"], t.s["pr"]["head"]), ("open", H1))
            restamp(t)
            self.assertFalse(read_and_merge(t), step)

    def test_with_everything_given_again_it_merges_and_the_next_revert_is_an_ordinary_one(self):
        t = XT(7)
        t.do("Head", dict(SCOPE))
        t.do("CI", {"kind": "PR_REVERTED"})
        restamp(t)
        t.do("FDE", dict(MAP))
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1, [*REQ, "Scan"])
        self.assertTrue(read_and_merge(t))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertIsNotNone(t.s["ci_scan"])

    def test_a_revert_with_no_scope_change_keeps_its_evidence(self):
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.s["ci_scan"]["head"], len(t.s["checks"]) >= len(REQ), t.s["read"]), (H1, True, None))

    def test_on_a_partial_row_the_part_that_is_reverted(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("Head", dict(SCOPE))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.s["ci_scan"], t.s["checks"], t.s["map"]), (None, {}, None))

    def test_a_part_opened_after_the_scope_change_keeps_its_own_evidence_when_another_is_reverted(self):
        t = XT(6, parts=(1, 3))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        first = t.s["merged"]["pr"]
        t.do("Head", dict(SCOPE))
        restamp(t)
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 9})
        t.do("FDE", dict(MAP))
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.do("CI", {"kind": "PR_REVERTED", "pr": first})
        self.assertEqual(t.s["ci_scan"]["head"], H2)
        t.green(H2, [*REQ, "Scan"])
        self.assertTrue(read_and_merge(t, H2))
        t.do("CI", {"kind": "PR_REVERTED", "pr": 2101})
        self.assertEqual(t.s["ci_scan"]["head"], H2)                                        # this one was merged on the new scope

    def test_the_ledger_rebuilds_the_same(self):
        t = XT(7)
        t.do("Head", dict(SCOPE))
        t.do("CI", {"kind": "PR_REVERTED"})
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        was = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT * FROM tickets")], was)


if __name__ == "__main__":
    unittest.main()
