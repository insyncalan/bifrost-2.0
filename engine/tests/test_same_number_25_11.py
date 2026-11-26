"""25-11 09:17, ruling f (M20417, PROVISIONAL; M20044 (7) says 'a NEW PR number'); released by ALAN 10:28: after a revert the slot is free for a new PR number only: the same number is still the open PR of the row. An old log folds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_told_order_25_11 import DRIFT, REVERT  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402


def opened(t, pr, head):
    return t.refused("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


class Same(unittest.TestCase):
    def test_the_same_number_is_still_open(self):
        for events in ((REVERT,), (REVERT, DRIFT)):
            for head in (H1, H2):
                t = XT(7)
                for ev in events:
                    t.do("CI", dict(ev))
                was = t.s["pr"]
                self.assertIn("still open", opened(t, 2100, head) or "", (len(events), head))
                self.assertEqual(t.s["pr"], was)
                self.assertIsNone(opened(t, 2300, head))

    def test_a_closed_one_may_be_opened_again_as_before(self):
        t = XT(7)
        t.do("CI", dict(REVERT))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIsNone(opened(t, 2100, H2))

    def test_of_a_partial_row(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", dict(REVERT))
        self.assertIn("still open", opened(t, 2100, H2) or "")
        self.assertIsNone(opened(t, 2300, H2))

    def test_an_old_log_folds(self):
        t = XT(7)
        t.do("CI", dict(REVERT))
        self.assertEqual(t.E.decide(t._st, "CI", {"kind": "PR_OPENED", "pr": 2100, "head": H2, "size": 9}, t.ts + 1, fold=True)["context"]["pr"]["head"], H2)


if __name__ == "__main__":
    unittest.main()
