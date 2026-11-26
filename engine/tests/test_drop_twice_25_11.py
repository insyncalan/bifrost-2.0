"""25-11 09:17, ruling g (M20417, PROVISIONAL; adds to M20108); released by ALAN 10:28: a part that is dropped with no second PR (between the parts) needs two PARTS_SET as one with a closed PR does: the one that lowers y to the merged count, and the one that
names the parts again. Until then the row stays at 5 and says why; it is not Merged. After the event PART_COUNT_CHANGED the first one names them (08:30, 07:37)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from test_rulings_0737_25_11 import merge, parts, up  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

SAYS = "part count changed: titles and row disagree"
DONE = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}


class Twice(unittest.TestCase):
    def test_between_the_parts(self):
        t = XT(7, parts=(1, 2))
        was = t.s["pr"]
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual((t.stage, SAYS in t.s["blocked_by"]), (5, True))
        self.assertIn("not every part merged", t.refused("Product Manager", dict(DONE)) or "")        # (as on any partial row)
        self.assertEqual(t.stage, 5)
        self.assertIsNotNone(t.refused("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"}))
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["pr"]), (6, "waiting for the done-check on the merged head", was))
        self.assertIsNone(t.refused("Product Manager", dict(DONE)))
        self.assertIn("settled", parts(t, 1, 1) or "")

    def test_it_may_be_raised_again_instead(self):
        t = XT(7, parts=(1, 2))
        parts(t, 1, 1)
        self.assertIsNone(parts(t, 2, 2))
        self.assertEqual(t.stage, 5)
        self.assertIsNone(parts(t, 2, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        up(t, H2)
        self.assertIsNone(merge(t, H2))
        self.assertEqual(t.stage, 6)

    def test_after_the_event_once(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PART_COUNT_CHANGED"})
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual(t.stage, 6)

    def test_three_to_two_and_after_a_revert_of_one_of_two(self):
        t = XT(7, parts=(1, 3))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        up(t, H2)
        self.assertIsNone(merge(t, H2))
        self.assertIsNone(parts(t, 2, 2))
        self.assertEqual(t.stage, 5)
        self.assertIsNone(parts(t, 2, 2))
        self.assertEqual(t.stage, 6)
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            u = XT(7, parts=(1, 2))
            u.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
            up(u, H2)
            self.assertIsNone(merge(u, H2))
            u.do("CI", {"kind": kind, "pr": 2100})
            self.assertEqual(u.stage, 5)
            self.assertIsNone(parts(u, 1, 1))
            self.assertEqual(u.stage, 5, kind)
            self.assertIsNone(parts(u, 1, 1))
            self.assertEqual(u.stage, 6, kind)

    def test_a_drop_with_a_closed_pr_is_as_before(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIsNone(parts(t, 1, 1))
        self.assertLess(t.stage, 6)
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual(t.stage, 6)

    def test_a_revert_before_the_second_one(self):
        t = XT(7, parts=(1, 2))
        parts(t, 1, 1)
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual((t.s["merged"], t.s["parts"]["merged"], t.stage < 5), (None, [], True))
        up(t, H1)
        self.assertIn(SAYS, merge(t, H1) or "")
        self.assertIsNone(parts(t, 1, 1))
        self.assertIsNone(merge(t, H1))
        self.assertEqual(t.stage, 6)

    def test_live_and_rebuilt(self):
        t = L(7)
        for by, ev in (("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}), ("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})):
            self.assertIsNone(t.do(by, ev))
        self.assertEqual(t.s["stage"], 5)
        self.assertTrue(t.rebuilt_equal())
        self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}))
        self.assertEqual(t.s["stage"], 6)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
