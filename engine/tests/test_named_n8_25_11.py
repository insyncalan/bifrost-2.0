"""25-11 13:48, the Head (M21119, PROVISIONAL, to ALAN 14:00), N8: the parts are to be named a second time only when a PR was open, or a part merged, since they were last named (07:24, M20061, by its letter; it was asked whenever the row had ever had a PR). Nothing since: a changed count is taken as it is. READING: a part dropped between the parts is named twice whatever came since (ruling g). [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 5: 'N8: yes, no second naming when no PR was open and nothing merged since.' (alan-answers-14-31-25-11.md:6 (Alan approved 'exactly these 7')); Lang stale-labels-6a3ee89]
A row stored before this was kept is asked as before."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from test_rulings_0737_25_11 import merge, parts, up  # noqa: E402
from xhelpers import H1, H2, XT  # noqa: E402

SAYS = "titles and row disagree"
H3 = "c" * 40


def opened(t, pr, head):
    return t.refused("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


def closed_and_named():
    """A row of two parts whose only PR was closed and whose parts were named again since."""
    t = XT(4, parts=(1, 2))
    t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
    assert parts(t, 1, 2) is None
    return t


class Nothing(unittest.TestCase):
    def test_a_changed_count_after_a_naming_with_nothing_since(self):
        for y in (3, 5):
            t = closed_and_named()
            self.assertIsNone(parts(t, 1, y))
            self.assertNotIn(SAYS, t.s["blocked_by"] or "")
            self.assertIsNone(opened(t, 2300, H2))
            up(t, H2)
            self.assertIsNone(merge(t, H2), y)
            self.assertEqual(len(t.s["parts"]["merged"]), 1)

    def test_the_event_with_nothing_since(self):
        t = closed_and_named()
        self.assertIsNone(t.refused("CI", {"kind": "PART_COUNT_CHANGED"}))
        opened(t, 2300, H2)
        up(t, H2)
        self.assertIsNone(merge(t, H2))

    def test_before_any_pr_as_before(self):
        t = XT(2)
        for y in (2, 3):
            self.assertIsNone(parts(t, 1, y))
        opened(t, 2100, H1)
        up(t, H1)
        self.assertIsNone(merge(t, H1))


class Since(unittest.TestCase):
    def test_a_pr_open_or_opened_since(self):
        for close in (False, True):
            for number in (2300, 2100):                                                                # another PR, or the closed one opened again
                t = closed_and_named()
                self.assertIsNone(opened(t, number, H2))
                if close:
                    t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                parts(t, 1, 3)
                if close:
                    opened(t, 2400, H3)
                up(t, H3 if close else H2)
                self.assertIn(SAYS, merge(t, H3 if close else H2) or "", (close, number))
                self.assertIsNone(parts(t, 1, 3))
                self.assertIsNone(merge(t, H3 if close else H2), (close, number))

    def test_one_open_when_they_were_named(self):
        t = XT(4, parts=(1, 2))
        self.assertIsNone(parts(t, 1, 2))
        parts(t, 1, 3)
        up(t, H1)
        self.assertIn(SAYS, merge(t, H1) or "")

    def test_a_part_merged_since(self):
        t = XT(7, parts=(1, 2))
        parts(t, 1, 3)
        opened(t, 2300, H2)
        up(t, H2)
        self.assertIn(SAYS, merge(t, H2) or "")
        self.assertIsNone(parts(t, 1, 3))
        self.assertIsNone(merge(t, H2))

    def test_a_merge_taken_back_since(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            t = XT(7, parts=(1, 2))
            parts(t, 1, 2)
            t.do("CI", {"kind": kind})
            parts(t, 1, 3)
            opened(t, 2300, H2)
            up(t, H2)
            self.assertIn(SAYS, merge(t, H2) or "", kind)

    def test_the_drop_between_the_parts_still_needs_two(self):
        t = XT(7, parts=(1, 2))
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual(t.stage, 5)
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual(t.stage, 6)
        t = XT(7, parts=(1, 2))                                                                        # also when nothing came since the last naming
        self.assertIsNone(parts(t, 1, 2))
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual(t.stage, 5)
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual(t.stage, 6)

    def test_the_drop_with_another_void_between(self):
        for ev in ({"kind": "SCOPE_CHANGE", "hash": "v2", "points": ["AP1", "AP2"]}, {"kind": "POINTS_EDITED"}):
            t = XT(7, parts=(1, 2))
            parts(t, 1, 2)
            self.assertIsNone(parts(t, 1, 1))
            t.refused("Head", dict(ev))
            t.refused("FDE", dict(ev))
            self.assertIn(SAYS, t.s["blocked_by"] if t.stage == 5 else SAYS)
            self.assertIsNone(parts(t, 1, 1), ev)

    def test_a_row_stored_before_it_was_kept(self):
        t = closed_and_named()
        for k in ("prs", "named"):
            t._st["context"].pop(k, None)
        parts(t, 1, 3)
        opened(t, 2300, H2)
        up(t, H2)
        self.assertIn(SAYS, merge(t, H2) or "")

    def test_live_and_rebuilt_n8(self):
        t = L(4)
        for by, ev in (("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}),
                       ("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T9"}), ("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})):
            self.assertIsNone(t.do(by, dict(ev)), ev)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
