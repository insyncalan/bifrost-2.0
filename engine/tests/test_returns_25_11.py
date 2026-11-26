"""25-11 06:46, the Head (M19973, M19974), PROVISIONAL, to the Human 08:00. N52: a real push at Ready to merge that lands below In reads is a return too: the second one holds the row. N63: a read that was voided never comes back when its head does."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

H3, H4 = "c" * 40, "d" * 40


def evidence(t, head, read=True, mapped=True):
    if mapped:
        t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    if read:
        t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
        t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})


def push(t, head, size, **kw):
    t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": size, **kw})


def merge(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})


class N52(unittest.TestCase):
    def test_lang_s_list(self):
        t = XT(6)
        push(t, H2, 100)
        evidence(t, H2)
        self.assertEqual((t.stage, t.s["flags"]["back_to_4_from_5"]), (5, 1))
        push(t, H3, 450)
        self.assertLess(t.stage, 4)
        self.assertEqual((t.s["flags"]["back_to_4_from_5"], t.s["flags"]["escalated"]["role"]), (2, "Head"))
        push(t, H4, 100)
        evidence(t, H4)
        self.assertIsNotNone(merge(t, H4))
        self.assertEqual(t.stage, 4)
        self.assertIn("escalated", t.s["blocked_by"])

    def test_the_first_may_be_the_low_one_and_one_alone_holds_nothing(self):
        t = XT(6)
        push(t, H2, 450)
        self.assertEqual(t.s["flags"]["back_to_4_from_5"], 1)
        self.assertNotIn("pushed_at_5", t.s["flags"])
        push(t, H3, 100)
        self.assertEqual(t.s["flags"]["back_to_4_from_5"], 1)                                         # from below: no return
        evidence(t, H3)
        self.assertEqual(t.stage, 5)
        self.assertIsNone(merge(t, H3))

    def test_what_is_no_push_is_no_return(self):
        for by, ev in (("Human", {"kind": "BODY_EDITED", "hash": "v2"}), ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("Head", {"kind": "BUILDER_RELEASED"}),
                       ("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 900, "pure_merge_of_main": True}), ("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 900}), ("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r9", "points": ["AP1"]})):
            t = XT(6)
            t.do(by, dict(ev))
            self.assertNotIn("back_to_4_from_5", t.s["flags"], ev)

    def test_a_row_held_below_is_not_returned_from_where_it_was_not_shown(self):
        t = XT(3)
        t.do("Head", {"kind": "SET_HOLD", "why": "x", "release_condition": "y"})
        evidence(t, H1, mapped=False)
        self.assertEqual(t.stage, 3)
        push(t, H2, 450)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_the_open_part_of_a_partial_row_is_as_before(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        evidence(t, H2)
        push(t, H3, 450)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])


class N63(unittest.TestCase):
    def test_lang_s_list(self):
        t = XT(5)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        push(t, H2, 100)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        push(t, H1, 100)
        evidence(t, H1, read=False)
        t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNotNone(merge(t, H1))
        self.assertIsNone(t.s["read"])

    def test_at_every_stage_there_and_back(self):
        for step in (5, 6):
            for size in (100, 450, 900):
                t = XT(step)
                push(t, H2, size)
                push(t, H1, 100)
                evidence(t, H1, read=False)
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertIsNotNone(merge(t, H1), (step, size))
                self.assertIsNone(t.s["read"])


if __name__ == "__main__":
    unittest.main()
