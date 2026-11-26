"""25-11 12:49, the Head (M20994; M21001: PROVISIONAL where not said), C3 of Lang's held-against-unheld read (reads22): a READ_CHANGES on the exact head, told while the row shows below In reads (it was refused 'a read needs stage 4' and lost, and the old APPROVE merged), ends the standing APPROVE at any stage; it counts as a CHANGES
read of In reads; the row does not move. READING: with no approved read standing it is refused as before; who may not read (builder, author, fixer) ends no read either, and one of another head none."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
CHANGES = {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}


def size(t):
    t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 900})                                        # over the band: shown at 3


def size_back(t):
    t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 9})


def released(t):
    t.do("Head", {"kind": "BUILDER_RELEASED"})


def back(t):
    t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"})


WAYS = ((size, size_back), (released, back))


class Below(unittest.TestCase):
    def test_it_ends_the_read_and_the_row_does_not_move(self):
        for down, up in WAYS:
            for head in (H1, H1[:8]):
                t = XT(6)
                down(t)
                stage, why = t.stage, t.s["blocked_by"]
                self.assertLess(stage, 4)
                self.assertEqual(t.s["read"]["verdict"], "APPROVE")
                self.assertIsNone(t.refused("FDE", dict(CHANGES, head=head)), (down.__name__, head))
                self.assertEqual((t.stage, t.s["blocked_by"], t.s["read"]), (stage, why, None))
                self.assertEqual(sum(t.s["loops"]["4"]["attempts"].values()), 1)
                up(t)
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertIsNotNone(t.refused("Head", dict(MERGE)), down.__name__)
                self.assertIsNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}))
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
                self.assertIsNone(t.refused("Head", dict(MERGE)), down.__name__)

    def test_it_counts_with_the_next_one(self):
        for down, up in WAYS:
            t = XT(6)
            down(t)
            t.do("FDE", dict(CHANGES))
            up(t)
            self.assertEqual(t.stage, 4)
            t.do("FDE", dict(CHANGES))
            self.assertTrue(t.s["loops"]["4"]["escalated"], down.__name__)

    def test_what_is_refused_as_before(self):
        for down, up in WAYS:
            for over, word in (({"head": H2}, ""), ({"actor": "fde-9"}, "build"), ({"actor": "pm-1"}, "author")):
                t = XT(6)
                down(t)
                self.assertIn(word, t.refused("FDE", dict(CHANGES, **over)) or "ACCEPTED" * 9, over)
                if not t.s["read"]:
                    self.fail(over)
            t = XT(6)
            down(t)
            t.do("FDE", dict(CHANGES))
            self.assertIn("needs stage 4", t.refused("FDE", dict(CHANGES)) or "")                      # nothing stands any more
            self.assertIn("needs stage 4", t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}) or "")
        self.assertIn("needs stage 4", XT(3).refused("FDE", dict(CHANGES)) or "")

    def test_an_approve_below_is_refused_and_ends_nothing(self):
        for down, up in WAYS:
            t = XT(6)
            down(t)
            self.assertIn("needs stage 4", t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r8", "points": list(POINTS)}) or "")
            self.assertEqual(t.s["read"]["verdict"], "APPROVE")

    def test_a_changes_read_that_stands_is_not_ended(self):
        t = XT(4)
        t.do("FDE", dict(CHANGES))
        size(t)
        self.assertEqual((t.stage, t.s["read"]["verdict"]), (3, "CHANGES"))
        self.assertIn("needs stage 4", t.refused("FDE", dict(CHANGES, actor="r3")) or "")
        self.assertEqual(t.s["read"]["points"], ["AP1"])

    def test_of_the_open_part_of_a_partial_row(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        for n in (*REQ, "Scan"):
            t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H2})
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 900})
        self.assertEqual((t.stage, t.s["read"]["verdict"]), (5, "APPROVE"))
        self.assertIsNone(t.refused("FDE", dict(CHANGES, head=H2)))
        self.assertIsNone(t.s["read"])
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertIsNotNone(t.refused("Head", dict(MERGE, head=H2)))

    def test_at_4_and_5_as_before(self):
        for step in (4, 6):
            t = XT(step)
            self.assertIsNone(t.refused("FDE", dict(CHANGES)))
            self.assertEqual((t.stage, t.s["read"]["verdict"], t.s["read"]["points"]), (4, "CHANGES", ["AP1"]))
            self.assertEqual(sum(t.s["loops"]["4"]["attempts"].values()), 1)

    def test_live_and_rebuilt_and_while_closed(self):
        for closed in (False, True):
            t = L(6)
            size(t)
            if closed:
                t.do("Head", dict(CLOSE))
                self.assertIsNotNone(t.do("FDE", dict(CHANGES)))
                t.do("Head", {"kind": "REOPEN"})
            else:
                self.assertIsNone(t.do("FDE", dict(CHANGES)))
            self.assertIsNone(t.s["read"], closed)
            self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
