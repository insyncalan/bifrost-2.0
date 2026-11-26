"""25-11 10:45, ALAN (the other product faults of Lang's read of 4a2ae7b): finding 21 (LOW): a close, a revert or a drift that names its PR by a number no PR has and no store keeps whole (1e20, or its digits) was taken as another PR's, and the fact was lost without a
word; it is refused at the door, as every other form that cannot be read (a MERGE_STATE so told is refused or counts). An old log folds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

KINDS = ("PR_CLOSED_UNMERGED", "PR_REVERTED", "DRIFT_DETECTED")
BIG = (1e20, "99999999999999999999", "9007199254740993", 2.0 ** 53)


class Big(unittest.TestCase):
    def test_refused_at_the_door(self):
        for step in (4, 6, 7, 8):
            for kind in KINDS:
                for pr in BIG:
                    self.assertIn("pr must be a PR number", XT(step).refused("CI", {"kind": kind, "pr": pr}) or "", (step, kind, pr))

    def test_on_a_closed_row_too(self):
        for kind in KINDS:
            t = L(8)
            t.do("Head", dict(CLOSE))
            self.assertIsNotNone(t.do("CI", {"kind": kind, "pr": 1e20}), kind)
            self.assertIsNone(t.s["late_alarm"])
            t.do("Head", {"kind": "REOPEN"})
            self.assertTrue(t.s["merged"])
            self.assertTrue(t.rebuilt_equal())

    def test_a_number_is_as_before_and_an_old_log_folds(self):
        for pr in (2100, "2100", 99, "99", 2 ** 53 - 1, str(2 ** 53 - 1)):
            self.assertIsNone(XT(7).refused("CI", {"kind": "PR_REVERTED", "pr": pr}), pr)
        t = XT(7)
        self.assertTrue(XE.decide(t._st, "CI", {"kind": "PR_REVERTED", "pr": 1e20}, t.ts + 1, fold=True)["context"]["merged"])


if __name__ == "__main__":
    unittest.main()
