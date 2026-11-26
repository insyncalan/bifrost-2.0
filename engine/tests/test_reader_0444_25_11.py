"""25-11 04:4x: what a fresh reader found in 6966e1d (13 findings, each reproduced by them; here red first on the tree before the fix). Nos. 1, 4, 7, 12 were regressions of 6966e1d.
LIMIT: 'the other head's' facts are kept for every head told, without an end."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

HOLD = {"kind": "SET_HOLD", "why": "waits", "release_condition": "x"}
CLEAR = {"kind": "CLEAR_HOLD", "reason": "r"}
PURE = {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True}
MAP = {p: "Covered" for p in POINTS}


def merged(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40}) is None


def evidence(t, head, reader="r9"):
    for by, ev in [("CI", {"kind": "CI_SCAN_GREEN", "head": head})] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")] + [
            ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": reader, "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.refused(by, ev)


def red(t, head, name=None, cause=None, kind="CHECK_RED"):
    t.do("CI", dict({"kind": kind, "name": name or REQ[0], "head": head}, **({"cause": cause} if cause else {})))


class Reader(unittest.TestCase):
    def test_1_the_fixer_told_late_ends_their_own_read(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": t.s["read"]["actor"]})
        self.assertEqual((t.s["read"], merged(t, H1)), (None, False))
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "fixed_by": "somebody"})
        self.assertTrue(merged(t, H1))

    def test_2_an_early_red_is_kept_whatever_comes_for_other_heads(self):
        for other in ("CHECK_GREEN", "CHECK_RED"):
            t = XT(6)
            red(t, H2)
            red(t, H3, kind=other)
            t.do("CI", dict(PURE))
            self.assertFalse(merged(t, H2), other)

    def test_3_a_count_lowered_does_not_pass_a_hold(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("Head", HOLD)
        t.do("FDE", {"kind": "PARTS_SET", "x": 1, "y": 1})
        self.assertEqual(t.stage, 5)
        t.do("Head", CLEAR)
        self.assertEqual(t.stage, 5)                                                                   # (a dropped part is named twice: ruling g, 25-11 09:17)
        t.do("FDE", {"kind": "PARTS_SET", "x": 1, "y": 1})
        self.assertEqual(t.stage, 6)

    def test_4_a_held_row_takes_the_facts_that_fit_the_row_without_the_hold(self):
        t = XT(1)
        t.do("Head", HOLD)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        evidence(t, H1)
        self.assertEqual((t.stage, t.s["read"]["verdict"], merged(t, H1)), (1, "APPROVE", False))
        t.do("Head", CLEAR)
        self.assertEqual((t.stage, merged(t, H1)), (5, True))

    def test_4_the_row_s_clock_is_that_of_the_stage_it_is_held_at(self):
        t = XT(1)
        t.do("Head", HOLD)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        since = t.s["stage_since"]
        t.do("Head", {"kind": "BY_EYE_NOTE", "point": "AP1"})
        self.assertEqual((t.stage, t.s["stage_since"]), (1, since))

    def test_4_a_late_event_on_a_closed_held_row_leaves_its_stage(self):
        t = XT(7)
        t.do("Head", HOLD)
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"})
        t.do("CI", {"kind": "WRONG_TAG"})
        self.assertEqual((t.stage, bool(t.s["late_alarm"])), (6, True))

    def test_4_at_0_held_and_stamped(self):
        t = XT(0)
        t.do("Head", HOLD)
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"})
        self.assertEqual(t.stage, 0)
        t.do("Head", CLEAR)
        self.assertEqual(t.stage, 2)

    def test_5_a_red_taken_below_its_gate_ends_the_gate_and_the_read(self):
        for held in (False, True):
            t = XT(6)
            t.do("Head", HOLD) if held else None
            t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"})
            red(t, H1)
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
            t.do("Head", CLEAR) if held else None
            self.assertEqual((t.stage, t.s["read"], t.s["pt_ok"]), (3, None, None), held)
            t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1})
            self.assertEqual((t.stage, merged(t, H1)), (4, False))

    def test_5_a_red_scan_of_the_merge_below_ends_the_read_only(self):
        t = XT(6)
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"})
        red(t, H1, "Scan")
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual((t.stage, t.s["read"]), (4, None))

    def test_6_an_early_red_is_counted_as_one_after_the_push(self):
        t = XT(4)
        for n, head in enumerate((H2, H3, H1)):
            red(t, head, cause="x")
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "pure_merge_of_main": True})
            self.assertEqual(sum(t.s["loops"]["3"]["attempts"].values()), n + 1)
        self.assertEqual(t.s["loops"]["3"]["escalated"]["to"], "Head")
        t = XT(4)
        for head, cause in ((H2, "a"), (H3, "b")):
            red(t, head, cause=cause)
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "pure_merge_of_main": True})
        self.assertEqual(t.s["loops"]["3"]["attempts"], {"a": 1, "b": 1})

    def test_7_an_early_dirty_merge_state_counts_when_its_head_comes(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2})
        t.do("CI", dict(PURE))
        self.assertEqual((t.stage, merged(t, H2)), (4, False))
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean", "head": H2})
        t.do("CI", dict(PURE))
        self.assertTrue(merged(t, H2))
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H3})
        t.do("CI", dict(PURE))
        self.assertTrue(merged(t, H2))

    def test_8_a_red_kept_for_a_head_counts_when_a_pr_opens_on_it_and_not_after_a_newer_green(self):
        t = XT(6)
        red(t, H2)
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 6, "head": H2, "size": 9})
        self.assertEqual(t.s["checks"], {REQ[0]: {"head": H2, "result": "red"}})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        evidence(t, H2)
        self.assertEqual(t.stage, 5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "pure_merge_of_main": True})
        t.do("CI", dict(PURE))
        self.assertEqual(t.stage, 5)

    def test_9_a_drift_about_a_pr_of_another_row_moves_nothing_and_text_is_the_same_number(self):
        t = XT(7)
        t.do("CI", {"kind": "DRIFT_DETECTED", "pr": 999})
        self.assertEqual(t.stage, 6)
        t.do("CI", {"kind": "DRIFT_DETECTED", "pr": str(t.s["merged"]["pr"])})
        self.assertLess(t.stage, 6)

    def test_11_a_stage_in_a_resolution_is_a_number(self):
        for v in ("5", "x", None, 5.5, True, [5]):
            t = XT(6)
            t.do("Head", {"kind": "MERGE_REFUSED"})
            t.do("Head", {"kind": "MERGE_REFUSED"})
            self.assertIsNotNone(t.refused("Head", {"kind": "LOOP_RESOLVED", "stage": v, "reason": "r"}), v)
            self.assertIsNone(t.refused("Head", {"kind": "LOOP_RESOLVED", "stage": 5, "reason": "r"}))

    def test_12_a_held_row_that_would_be_higher_says_it_is_on_hold(self):
        t = XT(6)
        t.do("Head", HOLD)
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"})
        self.assertNotIn("on hold", t.s["blocked_by"])
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual((t.stage, "on hold" in t.s["blocked_by"]), (2, True))

    def test_13_the_same_head_told_twice_ends_no_stall(self):
        t = XT(2)                                                                        # RR:133: only a stage with hours stalls, and not before them (it was sent at stage 3)
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
        t.ts += 2 * 3600
        t.do("Scheduler", {"kind": "STALLED"})
        ev = t.s["evidence_ts"]
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1})
        self.assertEqual((t.s["work_state"], t.s["evidence_ts"]), ("stalled", ev))


if __name__ == "__main__":
    unittest.main()
