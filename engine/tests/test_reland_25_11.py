"""25-11 09:17, ruling e (M20417, M20434, PROVISIONAL; it ends our READING 'a merged part bars nobody' for a part that did not stay merged); released by ALAN 10:28: who fixed or pushed to a part whose merge was taken back (a revert or a drift, also of a part the
row does not hold) does not read its re-land under another number; of a part that stays merged they may read the next part, as before."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_builder_rule_25_11 import builder, merge, opened, up  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

H3, H4 = "c" * 40, "d" * 40


def two(y=2):
    t = XT(4, parts=(1, y))                                                                           # fde-9 builds 2100
    t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
    up(t, H2, "r8")
    assert merge(t, H2) is None
    builder(t, "fde-7")
    assert opened(t, 2200, H3) is None
    up(t, H3, "r8")
    return t


class Reland(unittest.TestCase):
    def test_a_part_the_row_does_not_hold(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for who, ok in (("r2", False), ("fde-9", False), ("r9", True)):
                t = two()
                self.assertIsNone(merge(t, H3))
                t.do("CI", {"kind": kind, "pr": 2100})
                builder(t, "fde-5")
                self.assertIsNone(opened(t, 2300, H4))
                self.assertEqual(up(t, H4, who) is None, ok, (kind, who))
                if not ok:
                    self.assertIsNotNone(merge(t, H4))

    def test_the_part_the_row_holds(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for who, ok in (("fde-7", False), ("r9", True)):
                t = two()
                self.assertIsNone(merge(t, H3))
                t.do("CI", {"kind": kind, "pr": 2200})
                builder(t, "fde-5")
                self.assertIsNone(opened(t, 2300, H4))
                self.assertEqual(up(t, H4, who) is None, ok, (kind, who))

    def test_of_a_part_that_stays_merged_they_may_read_the_next(self):
        for who in ("r2", "fde-9"):
            t = two()
            self.assertIsNone(up(t, H3, who), who)
        t = two(3)                                                                                     # 2200 is taken back, 2100 stays
        self.assertIsNone(merge(t, H3))
        t.do("CI", {"kind": "PR_REVERTED", "pr": 2200})
        builder(t, "fde-5")
        self.assertIsNone(opened(t, 2300, H4))
        self.assertIsNone(up(t, H4, "r2"))

    def test_the_open_part_beside_it(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):                                                 # 2100 is taken back while 2200 is open: 2200 is the same work's next PR, its fixer reads it no more
            t = two()
            was = t.s["pr"]
            self.assertIsNone(up(t, H3, "r2"))
            t.do("CI", {"kind": kind, "pr": 2100})
            self.assertEqual(t.s["pr"], was, kind)
            self.assertIsNotNone(merge(t, H3), kind)
            self.assertIsNone(up(t, H3, "r9"))
            self.assertIsNone(merge(t, H3), kind)

    def test_the_same_pr_merged_again_is_a_merged_part_again(self):
        t = two(3)                                                                                     # 2200 is open, 2100 merged by a head that r2 fixed
        self.assertIsNone(merge(t, H3))
        t.do("CI", {"kind": "PR_REVERTED", "pr": 2200})                                                # it is open again, and merges again
        self.assertIsNone(up(t, H3, "r9"))
        self.assertIsNone(merge(t, H3))
        builder(t, "fde-5")
        self.assertIsNone(opened(t, 2300, H4))
        self.assertIsNone(up(t, H4, "fde-7"))                                                          # the builder of a part that stays merged

    def test_two_taken_back_one_after_the_other(self):
        for who, ok in (("r2", False), ("fde-7", False), ("r9", True)):
            t = two(3)
            self.assertIsNone(merge(t, H3))
            for pr in (2100, 2200):
                t.do("CI", {"kind": "PR_REVERTED", "pr": pr})
            builder(t, "fde-5")
            self.assertIsNone(opened(t, 2300, H4))
            self.assertEqual(up(t, H4, who) is None, ok, who)

    def test_written_as_text_and_its_re_land_merges(self):
        t = two(3)
        self.assertIsNone(merge(t, H3))
        t.do("CI", {"kind": "PR_REVERTED", "pr": "2100"})
        builder(t, "fde-5")
        self.assertIsNone(opened(t, 2300, H4))
        self.assertIsNotNone(up(t, H4, "r2"))
        self.assertIsNone(up(t, H4, "r9"))
        self.assertIsNone(merge(t, H4))
        self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2200, 2300])


if __name__ == "__main__":
    unittest.main()
