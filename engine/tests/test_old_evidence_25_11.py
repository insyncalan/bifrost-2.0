"""Lang's list 8 (25-11), one family: a void clears evidence only from its gate's stage up, so evidence recorded EARLIER than that survived. A1 checks and a scan given before a body edit counted after the
restamp; A2 a point map changed below 4 kept the read of the old map; B1 a reverted part merged again on its old read. And the Head's ruling 03:34 (M19454, provisional): after the last part is merged the
part count may be RAISED (back to 5 PARTIAL, the new part needs its own evidence), never lowered below what is merged. LIMIT: which part a PR is, is not known to the machine (B3, words asked)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

MAP = {p: "Covered" for p in POINTS}


class BodyEdit(unittest.TestCase):
    def test_checks_scan_and_read_of_the_old_text_never_count_for_the_new_one(self):
        for step in (2, 3, 4, 5, 6):
            t = XT(step)
            if step == 2:
                t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 50})
                t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
                t.green(H1)
            t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
            self.assertEqual((t.stage, t.s["checks"], t.s["ci_scan"], t.s["read"], t.s["pt_ok"], t.s["merge_state"]), (0, {}, None, None, None, None), step)
            t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True})
            t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"})
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v2"})
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
            self.assertEqual(t.stage, 2, step)
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
            self.assertEqual((t.stage, t.s["blocked_by"]), (3, f"{REQ[0]} is missing"), step)

    def test_a_scan_of_the_old_text_kept_by_a_row_back_at_1_does_not_count_either(self):
        t = XT(6)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        self.assertEqual((t.stage, t.s["ci_scan"]["head"]), (1, H1))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        self.assertEqual((t.stage, t.s["ci_scan"], t.s["checks"], t.s["read"]), (0, None, {}, None))

    def test_a_header_edit_clears_nothing(self):
        for by, ev in (("FDE", {"kind": "HEADER_EDITED"}),):                              # an amendment voids the read (Q19, DR9, firm): test_merge_evidence_25_11
            t = XT(6)
            before = (t.stage, t.s["checks"], t.s["ci_scan"], t.s["read"])
            t.do(by, ev)
            self.assertEqual((t.stage, t.s["checks"], t.s["ci_scan"], t.s["read"]), before, ev["kind"])

    def test_a_merged_row_keeps_its_evidence_and_its_stage(self):
        for step in (7, 8):
            t = XT(step)
            before = (t.stage, t.s["merged"], t.s["done"], t.s["tag"])
            t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
            self.assertEqual((t.stage, t.s["merged"]), before[:2])
            # moved with 2.10 (Jarvis 26-11 08:38; 09:21 (a)): was self.assertEqual((t.stage, t.s["merged"], t.s["done"], t.s["tag"]), before)
            # 08:38: the void clears the done-check and the tag check (the tag name and exact are facts and stay); the stage and the merge stay
            tag = None if before[3] is None else {**{k: v for k, v in before[3].items() if k != "again"}, "verified": None}
            self.assertEqual((t.s["done"], t.s["tag"]), (None, tag), step)


class MapChange(unittest.TestCase):
    def test_a_changed_map_voids_the_read_at_any_stage(self):
        for drop in (None, {"kind": "BUILDER_RELEASED"}):
            t = XT(6)
            if drop:
                t.do("Head", drop)
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"})
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {POINTS[0]: "Covered", POINTS[1]: "By eye"}})
            self.assertIsNone(t.s["read"], drop)
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
            t.green(H1)
            self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"), drop)

    def test_a_map_changed_while_the_row_is_below_in_reads_does_not_bring_the_old_read_back(self):
        t = XT(6)
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"})                                  # (was NAMED_TEST_FLAKY, which no longer moves a row: ruling 12)
        self.assertEqual((t.stage, bool(t.s["read"])), (2, True))                          # the read outlives the drop
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {POINTS[0]: "Covered", POINTS[1]: "By eye"}})
        self.assertIsNone(t.s["read"])
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1)
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))

    def test_the_same_map_again_voids_nothing(self):
        t = XT(6)
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        self.assertEqual((t.stage, t.s["read"]["verdict"]), (5, "APPROVE"))


class RevertedPart(unittest.TestCase):
    def two(self):
        t = XT().reach(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        return t

    def test_a_reverted_part_needs_a_read_again(self):
        t = self.two()
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual(t.s["parts"]["merged"], [])
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40}))
        self.assertIsNone(t.s["read"])
        self.assertIsNone(t.s["merge_state"])                                              # (the checks of that head stay: DONE.json lands a reverted merge at 4, not at 3)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-2", "points": list(POINTS)})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40}))

    def test_a_whole_row_that_is_reverted_too(self):
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertLessEqual(t.stage, 4)
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40}))
        self.assertIsNone(t.s["read"])


class RaisedParts(unittest.TestCase):
    def test_after_the_last_merge_a_raised_count_goes_back_to_5_partial_and_the_new_part_needs_everything(self):
        for step, parts in ((7, None), (8, None), (7, (1, 1))):
            t = XT().reach(6, parts=parts) if parts else XT(step)
            if parts:
                t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
            t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"})
            self.assertEqual(t.stage, 5, (step, parts))
            self.assertEqual((len(t.s["parts"]["merged"]), t.s["parts"]["y"]), (1, 2))
            t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T9"})                  # 25-11 06:25 (M19899): another y is named again before a merge
            self.assertEqual((t.s["done"], t.s["tag"]), (None, None))
            t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
            self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}))
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
            t.green(H2)
            t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-2", "points": list(POINTS)})
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})
            self.assertEqual((t.stage, t.s["blocked_by"]), (6, "waiting for the done-check on the merged head"), (step, parts))

    def test_lowered_equal_or_without_a_follow_up_is_refused(self):
        t = XT(7)
        for x, y, f in ((1, 1, "T"), (1, 0, "T"), (2, 2, None)):
            self.assertIsNotNone(t.refused("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": f}), (x, y, f))
        self.assertEqual(t.stage, 6)

    def test_an_imported_merge_has_no_part_on_record_and_is_not_raised(self):
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
        t.do("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None})
        t.do("Head", {"kind": "MIGRATED", "row": 7, "legacy": {"stage": 7}, "source": "s"})
        t.do("Head", {"kind": "MERGE_FACT_IMPORTED", "source": "s", "pr": 5})
        self.assertIn("settled", t.refused("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T"}) or "ACCEPTED")
        self.assertEqual(t.stage, 6)


if __name__ == "__main__":
    unittest.main()
