"""25-11, Lang's list 18 no. 1 (ap 2 and 3; DR9, firm; INFERRED for a part the row does not hold and for a second scope change) and ruling i (M20421, PROVISIONAL); released by ALAN 10:28. A scope change of a merged row marks the builder of that moment
as the old scope's; every way a merge is taken back (a revert or a drift, also of a part the row does not hold, a y raised) takes that builder away; a builder given after it stays; a second scope change marks that one too. A part that is dropped
keeps what the row knew of the old scope."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

H3 = "c" * 40


def up(t, head, reader="r9"):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    r = t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return r


def merge(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40})


def stamp(t):
    h = t.s["body_hash"]
    t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True})
    t.do("Product Manager", {"kind": "READY_SIGNED", "hash": h})


def builder(t, who="fde-7"):
    return t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})


def two():
    t = XT(7, parts=(1, 2))                                                                           # 2100 at H1
    t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
    up(t, H2)
    assert merge(t, H2) is None
    return t


class OldScope(unittest.TestCase):
    def test_a_revert_or_a_drift_of_any_part(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for pr in (2100, 2200, None):
                for first in (True, False):
                    t = two()
                    t.do("Head", {"kind": "SCOPE_CHANGE"})
                    if first:
                        stamp(t)
                    t.do("CI", {"kind": kind, **({"pr": pr} if pr else {})})
                    if not first:
                        stamp(t)
                    what = (kind, pr, first)
                    self.assertIsNone(t.s["builder"], what)
                    t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
                    up(t, H3)
                    self.assertIsNotNone(merge(t, H3), what)
                    self.assertIsNone(builder(t), what)
                    t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9})
                    up(t, H3)
                    self.assertIsNone(merge(t, H3), what)

    def test_a_builder_given_after_it_stays(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for pr in (2100, 2200):
                t = two()
                t.do("Head", {"kind": "SCOPE_CHANGE"})
                stamp(t)
                self.assertIsNone(builder(t))
                t.do("CI", {"kind": kind, "pr": pr})
                self.assertEqual(bool(t.s["builder"]), not (kind == "PR_REVERTED" and pr == 2200), (kind, pr))      # (a revert of the PR the row holds takes every builder: M20136 C)

    def test_a_second_scope_change_takes_that_one_too(self):
        for how in ("PR_REVERTED", "DRIFT_DETECTED", "parts"):
            t = XT(7)
            t.do("Head", {"kind": "SCOPE_CHANGE"})
            stamp(t)
            self.assertIsNone(builder(t))
            t.do("Head", {"kind": "SCOPE_CHANGE"})
            stamp(t)
            if how == "parts":
                for _ in (1, 2):
                    t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"})
            else:
                t.do("CI", {"kind": how})
            self.assertIsNone(t.s["builder"], how)
            self.assertIsNone(builder(t, "fde-8"), how)
            self.assertEqual(t.s["builder"]["actor"], "fde-8")

    def test_without_a_scope_change_as_before(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for pr in (2100, 2200):
                t = two()
                t.do("CI", {"kind": kind, "pr": pr})
                self.assertEqual(t.s["builder"]["actor"], "fde-9", (kind, pr))

    def test_a_drop_keeps_the_old_scope(self):
        t = XT(7)                                                                                      # merged whole, then the scope changes, then a part more is planned and dropped
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        stamp(t)
        for _ in (1, 2):
            t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"})
        self.assertIsNone(builder(t))
        self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2):
            t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        self.assertEqual((t.s["pr"]["number"], t.s["pr"].get("old_scope")), (2100, True))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertIsNone(t.s["builder"])                                                              # as a revert of a PR of the old scope does
        t2 = XT(7, parts=(1, 2))                                                                       # and without a scope change nothing is marked
        t2.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})
        t2.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2):
            t2.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        self.assertNotIn("old_scope", t2.s["pr"])

    def test_a_drop_takes_over_the_mark_of_the_part_it_goes_back_to_and_no_other(self):
        t = XT(7, parts=(1, 3))                                                                        # 2100 merged, then the scope changes: 2100 is of the old scope
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        stamp(t)
        self.assertIsNone(builder(t))
        self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9}))
        up(t, H2)
        self.assertIsNone(merge(t, H2))
        self.assertIsNone(t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H3, "size": 9}))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2):
            t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"})
        self.assertEqual((t.s["pr"]["number"], t.s["pr"].get("old_scope")), (2200, None))

    def test_live_and_rebuilt(self):
        t = L(7)
        for by, ev in (("Head", {"kind": "SCOPE_CHANGE"}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}),
                       ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"}), ("Head", {"kind": "SCOPE_CHANGE"}), ("CI", {"kind": "DRIFT_DETECTED"})):
            self.assertIsNone(t.do(by, ev), ev)
        self.assertIsNone(t.s["builder"])
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
