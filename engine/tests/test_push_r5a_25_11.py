"""25-11 12:47, ALAN (M20967, M20971), R5a: a push on a row at In reads (4) is as one at Ready to merge: the row lands at 4 and waits there for the scan and the checks of the new head; a row at 3 stays at 3 (PT_MAP_CI), the scan is owed there. (It replaces CI_SCAN.json's 2 for a row at 3 and 4.) Over the size band it lands as from 5, at 3 it
stays. The open part of a PARTIAL row: as before. A push at 4 or 3 is no return from Ready to merge (R3)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import readapi  # noqa: E402
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

H3 = "c" * 40
MERGE = {"kind": "MERGED", "head": H2, "merge_sha": "m" * 40}


def push(t, head=H2, size=50, **over):
    return t.refused("CI", {"kind": "NEW_COMMIT", "head": head, "size": size, **over})


def scan(t, head=H2):
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})


def greens(t, head=H2):
    for n in (*REQ, "Scan"):
        t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})


def read(t, head=H2):
    return t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})


class AtFour(unittest.TestCase):
    def test_it_waits_at_4_as_from_5(self):
        for step in (4, 5, 6):                                                                         # at 4, at 4 with a read waiting for the scan check, at 5
            t = XT(step)
            self.assertIn(t.stage, (4, 5))
            self.assertIsNone(push(t))
            u = XT(6)
            push(u)
            self.assertEqual((t.stage, t.s["blocked_by"], t.s["new_head_at_5"], t.s["read"], t.s["ci_scan"]), (4, u.s["blocked_by"], H2, None, None), step)
            self.assertIsNotNone(read(t), step)                                                        # no read before the scan and the checks
            scan(t)
            self.assertEqual(t.stage, 4)
            self.assertIsNotNone(read(t), step)
            greens(t)
            self.assertIsNone(read(t), step)
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIsNone(t.refused("Head", dict(MERGE)), step)

    def test_a_red_on_the_new_head_lands_at_3(self):
        t = XT(4)
        push(t)
        scan(t)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2, "cause": "x"})
        self.assertEqual(t.stage, 3)

    def test_a_second_push_in_the_wait(self):
        for step in (4, 6):
            t = XT(step)
            push(t)
            push(t, H3)
            self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H3), step)
            scan(t, H3)
            greens(t, H3)
            self.assertIsNone(read(t, H3))

    def test_it_counts_no_return(self):
        t = XT(4)
        push(t)
        push(t, H3)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_over_the_size_band_as_from_5(self):
        for size in (500, 900):
            t, u = XT(4), XT(6)
            push(t, size=size)
            push(u, size=size)
            self.assertEqual((t.stage, t.s["new_head_at_5"]), (u.stage, u.s["new_head_at_5"]), size)

    def test_a_pure_merge_of_main_keeps_everything(self):
        for over in ({"pure_merge_of_main": True}, {"identical_patch": True}):
            t = XT(4)
            push(t, **over)
            self.assertEqual((t.stage, t.s["new_head_at_5"], t.s["ci_scan"]["carried_from"]), (4, None, H1))
            t = XT(4)
            push(t)
            push(t, H3, **over)                                                                        # in the wait: still the same wait
            self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H3))

    def test_held_by_its_changes_reads(self):
        t = XT(4)
        for _ in range(2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]})
        push(t)
        self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H2))
        self.assertTrue(t.s["loops"]["4"]["escalated"])


class AtThree(unittest.TestCase):
    def test_it_stays_at_3_and_the_scan_is_owed(self):
        for size in (50, 500, 900):
            t = XT(3)
            self.assertEqual(t.stage, 3)
            self.assertIsNone(push(t, size=size))
            self.assertEqual((t.stage, t.s["ci_scan"], t.s["last_void"]["to_stage"]), (3, None, 3), size)
            self.assertIsNotNone(t.s["blocked_by"])
            self.assertIsNotNone(read(t))
            if size == 50:
                self.assertIn("scan", t.s["blocked_by"])
                greens(t)
                self.assertEqual(t.stage, 3)                                                           # checks alone are not enough
                scan(t)
                self.assertEqual((t.stage, t.s.get("new_head_at_3")), (4, None))
                self.assertIsNone(read(t))

    def test_a_second_push_and_a_pure_one(self):
        t = XT(3)
        push(t)
        push(t, H3)
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (3, H3))
        push(t, "d" * 40, pure_merge_of_main=True)
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (3, "d" * 40))
        scan(t, "d" * 40)
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (3, None))

    def test_a_changed_map_ends_it(self):
        t = XT(3)
        push(t)
        t.do("FDE", {"kind": "POINT_MAP_CHANGED"})
        self.assertEqual((t.stage, t.s["new_head_at_3"]), (2, None))

    def test_a_closed_pr_and_a_new_one_with_that_head(self):
        t = XT(3)
        push(t)
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual(t.stage, 2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        self.assertEqual(t.stage, 2)                                                                   # a PR of its own: no wait of the one before

    def test_at_2_as_before(self):
        t = XT(3)
        t.do("FDE", {"kind": "POINT_MAP_CHANGED"})
        push(t)
        self.assertEqual(t.stage, 2)


class Around(unittest.TestCase):
    def test_the_open_part_of_a_partial_row_as_before(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        scan(t)
        greens(t)
        push(t, H3)
        self.assertEqual((t.stage, t.s["new_head_at_5"], t.s.get("new_head_at_3")), (5, None, None))
        self.assertIn("at stage 2", t.s["blocked_by"])

    def test_the_gates_as_the_read_api_says_them(self):
        for step, approved in ((3, {"LINT": True, "BUILDER": True, "CI_SCAN": False}), (4, {"LINT": True, "BUILDER": True, "CI_SCAN": False, "PT_MAP_CI": False})):
            t = L(step)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
            got = readapi.ticket(t.con, "T")["gates"]
            self.assertEqual({k: got[k] for k in approved}, approved, step)
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
            self.assertTrue(readapi.ticket(t.con, "T")["gates"]["CI_SCAN"], step)

    def test_the_gates_of_the_state_itself(self):
        for step, gate in ((3, ("approved", "open", "open")), (4, ("approved", "open", "open"))):
            t = XT(step)
            push(t)
            v = t._st["value"]
            self.assertEqual((v["BUILDER"], v["CI_SCAN"], v["PT_MAP_CI"]), gate, step)
            scan(t)
            self.assertEqual(t._st["value"]["CI_SCAN"], "approved", step)

    def test_live_and_rebuilt_and_at_a_reopening(self):
        for step in (3, 4):
            for closed in (False, True):
                t = L(step)
                if closed:
                    t.do("Head", dict(CLOSE))
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
                if closed:
                    t.do("Head", {"kind": "REOPEN"})
                self.assertEqual(t.s["stage"], step, closed)
                self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
