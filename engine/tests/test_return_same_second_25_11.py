"""25-11 10:45, ALAN (the other product faults of Lang's read of 4a2ae7b): finding 10 (LOW-MED). A row goes back from Ready to merge by the void of the event itself; a void of another event in the same second (two facts that land at one reopening, or two events
of one second) is none: it was counted as a return, and the next real one escalated the row."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, H2, REQ, XE, XT  # noqa: E402
from bifrost.xengine import view  # noqa: E402

COUNT, REVERT = {"kind": "PART_COUNT_CHANGED"}, {"kind": "PR_REVERTED", "pr": 2100}


class Same(unittest.TestCase):
    def row(self):
        t = L(7)
        self.assertIsNone(t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}))
        return t

    def test_two_facts_that_land_at_one_reopening(self):
        t, u = self.row(), self.row()
        t.do("Head", dict(CLOSE))
        for x in (t, u):
            x.do("CI", dict(COUNT))
            x.do("CI", dict(REVERT))
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
        self.assertEqual((t.s["stage"], t.s["flags"].get("back_to_4_from_5")), (4, None))
        self.assertEqual((u.s["stage"], u.s["flags"].get("back_to_4_from_5")), (4, None))
        self.assertTrue(t.rebuilt_equal())

    def test_two_events_of_one_second(self):
        t = XT(7)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        ts = t.ts + 60
        for by, ev in (("CI", COUNT), ("CI", REVERT)):
            t._st = XE.decide(t._st, by, dict(ev), ts)
        self.assertEqual((view(t._st)["stage"], view(t._st)["flags"].get("back_to_4_from_5")), (4, None))

    def test_a_real_one_counts_as_before_also_two_in_one_second(self):
        for kind, n in (({"kind": "MERGEABLE_NOT_CLEAN"}, None), ({"kind": "NEW_COMMIT", "head": H2, "size": 9}, 1), ({"kind": "CHECK_RED", "name": "Scan", "head": H1, "cause": "x"}, None)):      # (R3, ALAN 25-11 12:47: a push counts, a dirty state and a red do not)
            t = XT(6)
            self.assertEqual(t.stage, 5)
            self.assertIsNone(t.refused("CI", dict(kind)))
            self.assertEqual((t.stage, t.s["flags"].get("back_to_4_from_5")), (4, n), kind)
        t = XT(6)
        ts = t.ts + 60
        for head in (H2, "c" * 40):
            for by, ev in (("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9}), ("CI", {"kind": "CI_SCAN_GREEN", "head": head}), *(("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")),
                           ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": ["AP1", "AP2"]}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})):
                t._st = XE.decide(t._st, by, dict(ev), ts)
        self.assertEqual((view(t._st)["flags"].get("back_to_4_from_5"), bool(view(t._st)["flags"].get("escalated"))), (2, True))


if __name__ == "__main__":
    unittest.main()
