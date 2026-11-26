"""25-11 06:41, the Head (M19946): a PR opened with no size is NOT CHECKED (RULES 4), never 0; MERGED waits for a size (PT_MAP_CI: the PR inside its size band). A NEW_COMMIT that says the size gives it, also on the same head. The row says so; the stage
does not move (the size band stays where it was). A door check: an old log's merge folds. LIMIT: a row stored by older code holds 0 for a size that was not given; a later head with no size keeps the size told before."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
SAYS = "the PR's size is not checked"


def ready(size, **kw):
    t = XT(2, **kw)
    t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, **size})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
    t.green(H1, (*REQ, "Scan"))
    t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


class Size(unittest.TestCase):
    def test_no_size_is_not_zero_and_the_merge_waits(self):
        for size in ({}, {"size": None}):
            t = ready(size)
            self.assertEqual((t.stage, t.s["pr"]["size"]), (5, None))
            self.assertIn(SAYS, t.s["blocked_by"])
            self.assertIn(SAYS, t.refused("Head", dict(MERGE)) or "")
            self.assertIsNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 12}))
            self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))
            self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_a_size_told_then_is_in_the_band_or_not(self):
        t = ready({})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 900})
        self.assertIsNotNone(t.refused("Head", dict(MERGE)))
        self.assertEqual(t.stage, 3)

    def test_zero_said_is_zero(self):
        t = ready({"size": 0})
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_a_pure_merge_of_main_without_a_size_gives_none(self):
        t = ready({})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 3})
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))

    def test_the_open_part_of_a_partial_row(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, (*REQ, "Scan"))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertTrue(t.s["blocked_by"].startswith("PARTIAL") and SAYS in t.s["blocked_by"], t.s["blocked_by"])
        self.assertIn(SAYS, t.refused("Head", dict(MERGE, head=H2)) or "")

    def test_both_reasons_are_said(self):
        t = ready({}, parts=None)
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"})
        t.do("CI", {"kind": "PART_COUNT_CHANGED"})
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual(t.s["blocked_by"], "part count changed: titles and row disagree; the PR's size is not checked: a NEW_COMMIT names it")

    def test_an_old_log_folds(self):
        t = ready({})
        self.assertEqual(t.E.decide(t._st, "Head", dict(MERGE), t.ts + 1, fold=True)["context"]["stage"], 6)


if __name__ == "__main__":
    unittest.main()
