"""25-11 12:47, ALAN (M20967, M20971; Lang's questions v2, d40ca588). R1b: of the merge states that are not clean only 'dirty' ends the read, at 5 and at a held 4; every other word (behind, blocked, unstable, unknown) only waits. The gate file's own event MERGEABLE_NOT_CLEAN carries no word: READING, it counts as dirty (the safe
side; the Head M21001). R3: the second return from Ready to merge holds the row as before; what counts is a push and a refused merge only, not a dirty merge state, a red or a skipped check."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
READ = {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}
CHANGES = {"kind": "READ_CHANGES", "head": H1, "actor": "r2", "points": ["AP1"]}
WAITS = ("behind", "blocked", "unstable", "unknown", "has_hooks", "draft", "BEHIND", "dirty?")
ENDS = [{"kind": "MERGE_STATE", "state": s} for s in ("dirty", "DIRTY", " Dirty ")] + [{"kind": "MERGEABLE_NOT_CLEAN"}]


def state(t, s, **over):
    return t.refused("CI", {"kind": "MERGE_STATE", "state": s, **over})


def held(t=None):
    """At 4 by two CHANGES reads, then an APPROVE."""
    t = t or XT(4)
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
    for _ in range(2):
        t.do("FDE", dict(CHANGES))
    t.do("FDE", dict(READ))
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


class OnlyDirty(unittest.TestCase):
    def test_every_other_word_waits_at_5(self):
        for word in WAITS:
            for over in ({}, {"head": H1}, {"pr": 2100}):
                t = XT(6)
                self.assertIsNone(state(t, word, **over))
                self.assertEqual((t.stage, t.s["read"]["verdict"], t.s["flags"].get("back_to_4_from_5")), (5, "APPROVE", None), word)
                self.assertIn("merge state", t.s["blocked_by"])
                self.assertIsNotNone(t.refused("Head", dict(MERGE)), word)
                state(t, "clean")
                self.assertIsNone(t.refused("Head", dict(MERGE)), word)

    def test_dirty_ends_it_at_5(self):
        for ev in ENDS:
            t = XT(6)
            t.do("CI", dict(ev))
            self.assertEqual((t.stage, t.s["read"]), (4, None), ev)
            state(t, "clean")
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), ev)
            t.do("FDE", dict(READ))
            state(t, "clean")
            self.assertIsNone(t.refused("Head", dict(MERGE)), ev)

    def test_at_a_held_4_the_same(self):
        for ev in ENDS:
            t = held()
            self.assertEqual((t.stage, t.s["read"]["verdict"]), (4, "APPROVE"))
            t.do("CI", dict(ev))
            self.assertIsNone(t.s["read"], ev)
            state(t, "clean")
            t.refused("wanda", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), ev)
        for word in WAITS:
            t = held()
            state(t, word)
            self.assertEqual(t.s["read"]["verdict"], "APPROVE", word)
            state(t, "clean")
            self.assertIsNone(t.refused("wanda", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"}))
            self.assertIsNone(t.refused("Head", dict(MERGE)), word)

    def test_told_early_of_a_head_that_a_pure_push_brings(self):
        for word, kept in (("dirty", False), ("behind", True)):
            for row in (XT(6), held()):
                state(row, word, head=H2)
                row.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
                self.assertEqual(bool(row.s["read"]), kept, word)
                self.assertEqual(row.s["merge_state"], word if kept else row.s["merge_state"])
                self.assertIsNotNone(row.refused("Head", dict(MERGE, head=H2)))

    def test_a_changes_read_keeps_its_points(self):
        t = XT(4)
        t.do("FDE", dict(CHANGES))
        for ev in ENDS:
            t.do("CI", dict(ev))
            self.assertEqual((t.s["read"]["verdict"], t.s["read"]["points"]), ("CHANGES", ["AP1"]), ev)

    def test_live_and_rebuilt(self):
        for word in ("behind", "dirty"):
            t = L(6)
            t.do("CI", {"kind": "MERGE_STATE", "state": word})
            self.assertTrue(t.rebuilt_equal())


class Returns(unittest.TestCase):
    def up(self, t, head):
        t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        for n in (*REQ, "Scan"):
            t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
        t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
        state(t, "clean")

    def test_a_dirty_state_and_a_red_are_no_returns(self):
        reds = [{"kind": k, "name": n, "head": H1, "cause": f"c{i}"} for i, (k, n) in enumerate((k, n) for k in ("CHECK_RED", "CHECK_SKIPPED") for n in (*REQ, "Scan"))]
        for ev in (*ENDS, *reds, {"kind": "REQUIRED_CHECK_RED"}, {"kind": "REQUIRED_CHECK_SKIPPED"}):
            t = XT(6)
            for _ in range(2):
                t.do("CI", dict(ev))
                self.up(t, H1)
            self.assertIsNone(t.s["flags"].get("back_to_4_from_5"), ev)
            self.assertIsNone(t.s["flags"].get("escalated"), ev)

    def test_two_pushes_hold_the_row(self):
        t, heads = XT(6), ["b" * 40, "c" * 40]
        for n, head in enumerate(heads, 1):
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9})
            self.assertEqual(t.s["flags"].get("back_to_4_from_5"), n)
            self.up(t, head)
        self.assertEqual((t.stage, t.s["flags"]["escalated"]["role"]), (4, "Head"))
        self.assertIsNotNone(t.refused("Head", dict(MERGE, head=heads[1])))
        self.assertIsNone(t.refused("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"}))
        self.assertIsNone(t.refused("Head", dict(MERGE, head=heads[1])))

    def test_a_push_and_a_refused_merge_count_together(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertEqual((t.s["flags"]["back_to_4_from_5"], bool(t.s["flags"].get("escalated"))), (2, True))

    def test_a_dirty_state_between_two_pushes_counts_not(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.up(t, H2)
        state(t, "dirty")
        self.up(t, H2)
        self.assertEqual((t.s["flags"]["back_to_4_from_5"], t.stage), (1, 5))


if __name__ == "__main__":
    unittest.main()
