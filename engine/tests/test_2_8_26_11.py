"""Box 2.8 (DONE, 6 Merged to 7 Released), 26-11: the DONE_CHECK is a Product Manager event that carries acceptance_verified_sha; the row keeps it per point;
Merged only when all parts are merged. W1 (26-11): a DONE_CHECK with no acceptance_verified_sha was accepted at stage 6.
2.8 door rule (Wanda 26-11 07:37): the live door refuses a missing or blank acceptance_verified_sha, old logs still fold."""
import json
import unittest

from tests.xhelpers import XT, XE, H1, H2, POINTS
from bifrost.common import Rejected
from bifrost import ledger
from bifrost.ledger import row_for
from bifrost.xengine import view

SHA = "m" * 40


def done(head=H1, **kw):
    return {"kind": "DONE_CHECK", "head8": head[:8], **kw}


class DoneCheck28(unittest.TestCase):
    def test_c1_signed_by_the_product_manager_only(self):
        t = XT(7)
        self.assertIsNotNone(t.refused("Head", done(acceptance_verified_sha=SHA)))
        self.assertIsNone(t.refused("Product Manager", done(acceptance_verified_sha=SHA)))

    def test_c2_a_done_check_without_acceptance_verified_sha_is_refused(self):
        t = XT(7)
        why = t.refused("Product Manager", done())
        self.assertIsNotNone(why)
        self.assertIn("acceptance_verified_sha", why)
        self.assertIsNone(t.s["done"])
        self.assertIsNotNone(t.refused("Product Manager", done(acceptance_verified_sha=None)))

    def test_c3_acceptance_verified_sha_must_be_text(self):
        for bad in ("", "   ", 5):
            t = XT(7)
            why = t.refused("Product Manager", done(acceptance_verified_sha=bad))
            self.assertIsNotNone(why, bad)
            self.assertIn("acceptance_verified_sha", why, bad)

    def test_c4_the_row_holds_both_per_point(self):
        t = XT(7)
        t.do("Product Manager", done(acceptance_verified_sha=SHA))
        r = row_for("9", t._st)
        self.assertEqual(json.loads(r["acceptance_verified_sha"]), {p: SHA for p in POINTS})
        self.assertEqual(set(json.loads(r["merged_in_pr"])), set(POINTS))

    def test_c5_merged_only_when_all_parts_are_merged(self):
        p = XT(7, parts=(1, 2))
        self.assertEqual(p.stage, 5)
        self.assertIn("PARTIAL_ROW_RAISED", p.refused("Product Manager", done(acceptance_verified_sha=SHA)))
        p.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 100})
        p.do("FDE", {"kind": "MAP_DRAFTED", "points": {x: "Covered" for x in POINTS}})
        p.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        p.green(H2)
        p.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
        p.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        p.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual(p.stage, 5)
        p.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})
        self.assertEqual(p.stage, 6)
        self.assertIsNone(p.refused("Product Manager", done(head=H2, acceptance_verified_sha="n" * 40)))

    def test_c6_an_old_log_without_the_sha_still_folds(self):
        t = XT(7)
        try:
            st = XE.decide(t._st, "Product Manager", done(), t.ts + 60, fold=True)
        except Rejected as r:
            self.fail(f"an old log's DONE_CHECK no longer folds: {r.reason}")
        self.assertEqual(view(st)["done"]["head8"], H1[:8])

    def test_c7_a_stored_log_with_such_a_done_check_rebuilds_whole(self):
        """2.8 door rule (Wanda 26-11 07:37): old logs still fold. A log row written before the rule (raw, no acceptance_verified_sha) rebuilds to stage 7, nothing stopped;
        the same event sent live today is refused and changes no row."""
        from tests.test_late_old_log_25_11 import old
        from tests.test_rebuild_r2_25_11 import marks, rows, send
        con, t = old(7, ("Product Manager", done()), ("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}), ("Head", {"kind": "TAG_CHECK", "passed": True}))
        ledger.rebuild(con, XE)
        (r,) = rows(con)
        self.assertEqual((r["stage"], marks(con)), (7, []))
        self.assertEqual(view(ledger.load_state(con, "T"))["done"]["head8"], H1[:8])
        con2, _ = old(7)
        was = rows(con2)
        res = send(con2, done(), by="Product Manager")
        self.assertEqual(res["status"], "rejected")
        self.assertIn("acceptance_verified_sha", res["reason"])
        self.assertEqual(rows(con2), was)


if __name__ == "__main__":
    unittest.main()
