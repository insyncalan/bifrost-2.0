"""P2-18a-5 (tests first): rows for the events the old gates voided. Names chosen here, to be kept or renamed by the builder in the same PR:
events PR_CLOSED_UNMERGED, SCOPE_CHANGED, BODY_CHANGED (on 5 and 6), HEAD_CHANGED with identical_patch, ISSUE_REOPENED, RELEASE_PULLED_BACK;
a flagged row stays where it is and the row's effect carries done_void True (the old flag `done_void`, common.py done_void).
Not here: DRIFT_DETECTED (row 10).
Run: cd engine && python3 -m unittest tests.test_p2_18a_void_rows"""
import unittest

from bifrost import decider


def st(state, work="active", failed=False):
    return {"state": state, "work": work, "done_check_failed": failed}


class TestVoidRows(unittest.TestCase):
    def go(self, state, event):
        got = decider.decide(st(state), event)
        self.assertTrue(got["ok"], got)
        return got

    def test_pr_closed_unmerged_sends_stage_3_4_and_4r_back_to_build(self):
        for frm in ("3", "4", "4R"):
            with self.subTest(frm=frm):
                got = self.go(frm, {"type": "PR_CLOSED_UNMERGED"})
                self.assertEqual(got["state"], st("2"))
                self.assertIsNotNone(got["row"])

    def test_scope_change_in_ready_goes_to_backlog(self):
        got = self.go("1", {"type": "SCOPE_CHANGED"})
        self.assertEqual(got["state"], st("0"))
        self.assertIsNotNone(got["row"])

    def test_scope_change_on_merged_and_released_stays_and_flags_done_void(self):
        for frm in ("5", "6"):
            with self.subTest(frm=frm):
                got = self.go(frm, {"type": "SCOPE_CHANGED"})
                self.assertEqual((got["state"], got["effects"]), (st(frm), {"done_void": True}))

    def test_body_change_on_merged_and_released_stays_and_flags_done_void(self):
        for frm in ("5", "6"):
            with self.subTest(frm=frm):
                got = self.go(frm, {"type": "BODY_CHANGED"})
                self.assertEqual((got["state"], got["effects"]), (st(frm), {"done_void": True}))

    def test_identical_patch_is_not_a_void(self):
        for frm in ("3", "4", "4R"):
            with self.subTest(frm=frm):
                got = self.go(frm, {"type": "HEAD_CHANGED", "identical_patch": True})
                self.assertEqual(got["state"], st(frm))
                self.assertIsNone(got["effects"].get("void_results"))
                self.assertIsNone(got["effects"].get("rerun_checks"))

    def test_a_changed_patch_still_voids(self):
        got = self.go("3", {"type": "HEAD_CHANGED"})
        self.assertEqual((got["row"], got["effects"]["void_results"]), ("T18", True))

    def test_issue_reopened_after_release_keeps_the_stage_and_flags(self):
        got = self.go("6", {"type": "ISSUE_REOPENED"})
        self.assertEqual((got["state"], got["effects"]), (st("6"), {"done_void": True}))

    def test_release_pulled_back_keeps_the_stage_and_flags(self):
        got = self.go("6", {"type": "RELEASE_PULLED_BACK"})
        self.assertEqual((got["state"], got["effects"]), (st("6"), {"done_void": True}))


if __name__ == "__main__":
    unittest.main()
