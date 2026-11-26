"""25-11 06:22, the independent model of the merge rules: 1 an amendment stands in for no stamp and no Ready check (INV stage 1 and 2; DR9, firm), a builder needs the current stamp (BUILDER.json STAMP_NOT_CURRENT), on a PARTIAL or merged row
too; 3 a required check red or skipped, or a merge state not clean, told as the file's own event holds below its gate as CHECK_RED does; 4 a red or skipped check told by the first letters of the head is a red of that head (as READ and
MERGE_STATE take it); 6 the head opened again under another number is the same change; 7 Q11: CHECK_RED of the open part of a PARTIAL row counts in its loop. LIMIT: 2 (a scope change at Merged) is item 1 (e7a2104), pinned there; 5 waits for a ruling."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


def stamp(t):
    h = t.s["body_hash"]
    t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True})
    t.do("Product Manager", {"kind": "READY_SIGNED", "hash": h})


def builder(t, who="fde-9"):
    return t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})


AMEND = {"kind": "AMENDMENT_APPROVED", "hash": "v9", "actor": "fde-2"}
EDITS = (("Human", {"kind": "BODY_EDITED", "hash": "v2"}), ("Head", {"kind": "SCOPE_CHANGE"}), ("Product Manager", {"kind": "READY_CHECK_WITHDRAWN"}), ("FDE", {"kind": "POINT_MARKED_PROPOSAL"}))


class Stamp(unittest.TestCase):
    def partial(self):
        return XT(7, parts=(1, 2))

    def test_1_an_amendment_is_no_stamp_on_a_partial_row(self):
        for by, ev in EDITS:
            t = self.partial()
            t.do(by, dict(ev))
            self.assertIsNotNone(t.refused("FDE", dict(AMEND)), ev["kind"])
            stamp(t)
            self.assertIsNone(t.refused("FDE", dict(AMEND)), ev["kind"])

    def test_1_nor_on_a_merged_row(self):
        for by, ev in EDITS:
            t = XT(7)
            t.do(by, dict(ev))
            self.assertIsNotNone(t.refused("FDE", dict(AMEND)), ev["kind"])
            stamp(t)
            self.assertIsNone(t.refused("FDE", dict(AMEND)), ev["kind"])

    def test_1_with_the_stamp_standing_an_amendment_is_taken_as_before(self):
        for t in (XT(1), XT(2), XT(5), self.partial(), XT(7)):
            self.assertIsNone(t.refused("FDE", dict(AMEND)))
            self.assertIsNone(t.refused("FDE", dict(AMEND, hash="v10")))

    def test_1_a_builder_needs_the_current_stamp(self):
        for make in (self.partial, lambda: XT(7)):
            for by, ev in EDITS:
                t = make()
                t.do(by, dict(ev))
                self.assertIsNotNone(builder(t), ev["kind"])
                stamp(t)
                self.assertIsNone(builder(t), ev["kind"])

    def test_1_the_stamp_alone_is_not_enough(self):
        t = self.partial()
        t.do("Human", {"kind": "BODY_EDITED", "hash": "v2"})
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True})
        self.assertIsNotNone(t.refused("FDE", dict(AMEND)))
        self.assertIsNotNone(builder(t))
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"})
        self.assertIsNone(builder(t))

    def test_1_an_old_log_folds(self):
        t = self.partial()
        t.do("Human", {"kind": "BODY_EDITED", "hash": "v2"})
        self.assertEqual(t.E.decide(t._st, "Head", {"kind": "BUILDER_ASSIGNED", "builder": "b", "points_hash": "v2"}, t.ts + 1, fold=True)["context"]["builder"]["actor"], "b")
        st = t.E.decide(t._st, "FDE", dict(AMEND), t.ts + 1, fold=True)
        self.assertEqual(t.E.decide(st, "Head", {"kind": "BUILDER_ASSIGNED", "builder": "b", "points_hash": "v9"}, t.ts + 2, fold=True)["context"]["builder"]["actor"], "b")


class Told(unittest.TestCase):
    def test_3_the_file_s_events_hold_below_their_gate(self):
        for ev in ({"kind": "REQUIRED_CHECK_RED"}, {"kind": "REQUIRED_CHECK_RED", "check": REQ[0]}, {"kind": "REQUIRED_CHECK_SKIPPED"}, {"kind": "REQUIRED_CHECK_SKIPPED", "check": REQ[0]}, {"kind": "MERGEABLE_NOT_CLEAN"}):
            t = XT(6)
            t.do("Head", {"kind": "BUILDER_RELEASED"})
            t.do("CI", dict(ev))
            self.assertIsNone(builder(t))
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), ev)

    def test_3_not_clean_before_the_read(self):
        t = XT(4)
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("CI", {"kind": "MERGEABLE_NOT_CLEAN"})
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        self.assertIsNotNone(t.refused("Head", dict(MERGE)))
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_4_a_red_told_by_the_first_letters_of_the_head(self):
        for kind in ("CHECK_RED", "CHECK_SKIPPED"):
            for head in (H1[:8], H1[:7], H1[:12].upper(), H1.upper()):
                t = XT(6)
                self.assertIsNone(t.refused("CI", {"kind": kind, "name": REQ[0], "head": head, "cause": "x"}))
                self.assertIsNotNone(t.refused("Head", dict(MERGE)), (kind, head))

    def test_4_a_green_by_the_first_letters_is_no_proof_and_another_head_s_red_is_not_this_one_s(self):
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2[:8], "cause": "x"})
        self.assertIsNone(t.refused("Head", dict(MERGE)))
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"})
        t.refused("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1[:8]})
        self.assertIsNotNone(t.refused("Head", dict(MERGE)))

    def test_4_a_green_by_the_first_letters_gives_nothing(self):
        t = XT(3)
        t.green(H1, REQ[1:])
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1[:8]})
        self.assertEqual(t.stage, 3)
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1})
        self.assertEqual(t.stage, 4)

    def test_4_told_early_by_the_first_letters_it_is_there_when_the_head_comes(self):
        for head in (H2[:8], H2.upper()):
            t = XT(6)
            t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": head, "cause": "x"})
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
            self.assertIsNotNone(t.refused("Head", dict(MERGE, head=H2)), head)
            self.assertEqual({h: (c["head"], c["counted"]) for h, c in t.s["early_checks"][REQ[0]].items()}, {H2: (H2, True)})

    def test_6_the_same_head_under_another_number(self):
        for end in ({"kind": "PR_CLOSED_UNMERGED"}, None):
            t = XT(4)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "fixed_by": "r2"})
            if end is None:
                t.green(H2, REQ)
                t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
                t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
                t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r8", "points": list(POINTS)})
                t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
                t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
                t.do("Head", dict(MERGE, head=H2))
                t.do("CI", {"kind": "DRIFT_DETECTED"})
            else:
                t.do("CI", dict(end))
            t.do("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
            t.green(H2, REQ)
            for who, ok in (("r2", False), ("fde-9", False), ("r8", True)):
                self.assertEqual(t.refused("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": who, "points": list(POINTS)}) is None, ok, (end, who))

    def test_4_a_short_red_counts_in_the_loop_and_a_whole_head_told_later_stands(self):
        t = XT(3)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1[:8], "cause": "x"})
        self.assertEqual(t.s["loops"]["3"]["attempts"], {"x": 1})
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2[:8], "cause": "x"})
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H2})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True})
        self.assertIsNone(t.refused("Head", dict(MERGE, head=H2)))
        t = XT(6)                                                                                      # fewer than seven letters, or no text: a fact about no head we know
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1[:6], "cause": "x"})
        self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_7_a_red_of_the_open_part_counts(self):
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        for n in (1, 2, 3):
            t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2, "cause": "x"})
            self.assertEqual((t.s["stage"], t.s["loops"]["3"]["attempts"]), (5, {"x": n}))
        self.assertIsNotNone(t.s["loops"]["3"]["escalated"])
        self.assertIn("escalated", t.s["blocked_by"])
        t.green(H2, REQ)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNotNone(t.refused("Head", dict(MERGE, head=H2)))


if __name__ == "__main__":
    unittest.main()
