"""25-11 07:35, the model of the merge rules again: what is left of it on the newest tree. 4 a merge state that is not clean, told of this head by capitals or by its first letters, is of this head, early too (as a red is); 5 item 1 (FINAL: a scope change of a
merged row does not bring the old scope's evidence back) also by DRIFT_DETECTED and by a y raised after it; 7 a red told by the whole head of a PR that is held by its first letters is of that head. 1, 2, 3, 6, 8 and 9 are closed by the reader of 06:52."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402


def merge(t, head=H1):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})


def up(t, head, reader="r9"):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})
    r = t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return r


class State(unittest.TestCase):
    def test_4_not_clean_in_another_form(self):
        for head in (H1.upper(), H1[:8].upper(), H1[:8], H1, H1[:7]):
            t = XT(6)
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": head})
            self.assertIsNotNone(merge(t), head)

    def test_4_early(self):
        for head in (H2.upper(), H2[:8].upper(), H2[:8], H2):
            t = XT(6)
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": head})
            self.assertIsNone(t.refused("CI", {"kind": "HEADER_EDITED"}))
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
            self.assertIsNotNone(merge(t, H2), head)

    def test_4_a_clean_state_in_capitals_is_no_proof_and_another_head_s_is_not_this_one_s(self):
        t = XT(5)
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "head": H1.upper()})
        self.assertIsNotNone(merge(t))
        t = XT(6)
        for head in (H2, H2.upper(), H2[:8]):
            t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": head})
        self.assertIsNone(merge(t))

    def test_4_a_clean_state_in_capitals_takes_no_dirty_one_back(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "head": H2.upper()})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
        self.assertIsNotNone(merge(t, H2))
        self.assertNotIn(H2, t.s["early_merge"])

    def test_4_the_last_told_stands(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2.upper()})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "head": H2})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
        self.assertIsNone(merge(t, H2))


class Scope(unittest.TestCase):
    def scoped(self):
        t = XT(7)
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        h = t.s["body_hash"]
        return t, h

    def stamp(self, t, h):
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": h})

    def test_5_by_drift_and_by_a_raised_y(self):
        for how in ("drift", "parts"):
            for first in (True, False):                                                              # the new stamp before or after
                t, h = self.scoped()
                if first:
                    self.stamp(t, h)
                if how == "drift":
                    t.do("CI", {"kind": "DRIFT_DETECTED"})
                else:
                    for _ in (1, 2):
                        t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"})
                if not first:
                    self.stamp(t, h)
                self.assertIsNone(t.s["builder"], (how, first))
                r = t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})
                up(t, H2)
                self.assertIsNotNone(merge(t, H2), (how, first, r))
                self.assertIsNone(t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": h}), (how, first))
                t.refused("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})
                up(t, H2)
                for _ in (1, 2):
                    t.refused("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"}) if how == "parts" else None
                self.assertIsNone(merge(t, H2), (how, first))

    def test_5_a_builder_of_the_new_scope_stays(self):
        t, h = self.scoped()
        self.stamp(t, h)
        self.assertIsNone(t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": h}))
        t.do("CI", {"kind": "DRIFT_DETECTED"})
        self.assertEqual((t.s["builder"] or {}).get("actor"), "fde-7")

    def test_5_without_a_scope_change_as_before(self):
        t = XT(7)
        t.do("CI", {"kind": "DRIFT_DETECTED"})
        self.assertEqual(t.s["builder"]["actor"], "fde-9")


class ShortPr(unittest.TestCase):
    def test_7_a_red_by_the_whole_head(self):
        for how in ("push", "open"):
            for kind in ("CHECK_RED", "CHECK_SKIPPED"):
                t = XT(4)
                if how == "push":
                    t.do("CI", {"kind": "NEW_COMMIT", "head": H2[:8], "size": 9})
                else:
                    t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
                    t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2[:8], "size": 9})
                up(t, H2[:8])
                t.refused("CI", {"kind": kind, "name": REQ[0], "head": H2, "cause": "x"})
                self.assertIsNotNone(merge(t, H2[:8]), (how, kind))


if __name__ == "__main__":
    unittest.main()
