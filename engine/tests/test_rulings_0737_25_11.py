"""25-11 07:37, the Head (M20108), both PROVISIONAL, to the Human 08:00. (1) A flaky mark clears only by a TEST_RENAMED_OR_REMOVED that names that test: another map or another PR's map does not. (2) A dropped part: a PARTS_SET that names the parts again and equals [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R6: 'keep, and a second way out (CI says it is stable)': TEST_RENAMED is no longer the only way out (lang-alan-questions-25-11-v2.md:10); Lang stale-labels-6a3ee89]
the merged count settles them (INV:95): the row goes on to Merged. READING: no PR is open then; the PARTS_SET that changes y is not the one that names them again (06:25), but after the event PART_COUNT_CHANGED the first one is."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402


def merge(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "n" * 40})


def up(t, head, points=None):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": points or {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})


def parts(t, x, y):
    return t.refused("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T-n" if y > 1 else None})


class Flaky(unittest.TestCase):
    def test_another_map_or_another_pr_clears_nothing(self):
        for how in ("map", "pr", "both"):
            t, head = XT(6), H1
            t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "a"})
            if how != "map":
                head = H2
                t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})
            up(t, head, {p: "Covered by another test" for p in POINTS} if how != "pr" else None)
            self.assertIn("flaky", merge(t, head) or "", how)
            t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "b"})
            up(t, head)
            self.assertIn("flaky", merge(t, head) or "", how)
            t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "a"})
            up(t, head)
            self.assertIsNone(merge(t, head), how)

    def test_every_one_of_them(self):
        t = XT(6)
        for x in ("a", "b"):
            t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": x})
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "a"})
        up(t, H1)
        self.assertIn("flaky (b)", merge(t, H1) or "")


class Dropped(unittest.TestCase):
    def partial(self, open2=True):
        t = XT(7, parts=(1, 2))
        if open2:
            t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
            up(t, H2)
        return t

    def done(self, t):
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["pr"]["number"], t.s["pr"]["state"], t.s["merged"]["pr"]), (6, "waiting for the done-check on the merged head", 2100, "merged", 2100))
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.stage, t.s["blocked_by"]), (7, None))

    def test_closed_named_twice(self):
        t = self.partial()
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIsNone(parts(t, 1, 1))                                                             # it changes y
        self.assertIn("disagree", t.s["blocked_by"])
        self.assertLess(t.stage, 6)
        self.assertIsNone(parts(t, 1, 1))                                                             # it names them again
        self.done(t)

    def test_closed_after_the_event_once(self):
        t = self.partial()
        t.do("CI", {"kind": "PART_COUNT_CHANGED"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIsNone(parts(t, 1, 1))
        self.done(t)

    def test_named_while_it_was_open_and_again_when_it_is_closed(self):
        t = self.partial()
        self.assertIsNone(parts(t, 1, 1))
        self.assertIn("settled", parts(t, 1, 1) or "")                                                # a PR is open: nothing is settled, and it does not merge
        self.assertIsNotNone(merge(t, H2))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertIsNone(parts(t, 1, 1))
        self.done(t)

    def test_three_parts_two_merged(self):
        t = XT(7, parts=(1, 3))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        up(t, H2)
        self.assertIsNone(merge(t, H2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": "c" * 40, "size": 9})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2):
            self.assertIsNone(parts(t, 2, 2))
        self.assertEqual((t.stage, t.s["pr"]["number"], t.s["merged"]["pr"], t.s["merged"]["head"]), (6, 2200, 2200, H2))

    def test_settled_is_settled(self):
        t = self.partial()
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2):
            parts(t, 1, 1)
        self.assertIn("settled", parts(t, 1, 1) or "")
        self.assertIsNotNone(merge(t, H1))
        self.assertIsNone(parts(t, 2, 2))                                                             # raised again: back to 5 PARTIAL (03:34)
        self.assertEqual(t.stage, 5)

    def test_who_built_the_dropped_part_is_kept(self):
        t = self.partial()
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2):
            parts(t, 1, 1)
        self.assertEqual([x["number"] for x in t.s["pr"]["past"]], [2100, 2200])
        self.assertIn("r2", t.s["pr"]["past"][1]["pushed"])
        self.assertEqual((t.s["fixers"], t.s["map"], t.s["ci_scan"], t.s["read"], t.s["merge_state"], t.s["checks"]), ([], None, None, None, None, {}))

    def test_what_is_not_all_merged_is_not_settled(self):
        t = XT(7, parts=(1, 3))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        for _ in (1, 2, 3):
            self.assertIsNone(parts(t, 1, 2))
        self.assertEqual((t.stage, t.s["pr"]["number"], t.s["pr"]["state"]), (5, 2200, "closed"))

    def test_between_the_parts_the_merged_pr_stays_as_it_is(self):
        t = self.partial(open2=False)
        was = t.s["pr"]
        t.do("CI", {"kind": "PART_COUNT_CHANGED"})
        self.assertIsNone(parts(t, 1, 1))
        self.assertEqual((t.stage, t.s["pr"]), (6, was))

    def test_live_and_rebuilt_are_the_same(self):
        t = L(7)
        for by, ev in (("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}), ("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}),
                       ("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}), ("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})):
            self.assertIsNone(t.do(by, ev), ev)
        self.assertEqual(t.s["stage"], 6)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
