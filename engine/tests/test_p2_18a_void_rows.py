"""P2-18a-5 (tests first): rows for the events the old gates voided. Names as ruled (PM ruling relayed 28-11 15:45):
events PR_CLOSED_UNMERGED, SCOPE_CHANGE (renamed from SCOPE_CHANGED; the old engine's own name), BODY_CHANGED (on 5 and 6), ISSUE_REOPENED,
RELEASE_PULLED_BACK_TO_PRERELEASE (renamed from RELEASE_PULLED_BACK).
Flag: `done_void` lives IN THE STATE as a row effect ({"done_void": True}, the old flag of common.py done_void); the effect key is added to rowcheck TRANS_EFFECT in the build PR.
BODY_CHANGED on 5 and 6 is a T04-style row (state stays, effect done_void), NOT BODY_CHANGED_IN_FLIGHT (T14).
SCOPE_CHANGE: 1 -> 0 (T04 style); stages 2, 3, 4 escalate with no reset (T14 style); 5 and 6 stay with done_void. Stage 0: no change (already Backlog); 4R: like stage 4 (escalate, no reset). Both ruled by the PM (28-11 15:49), the design has no 4R.
PR_CLOSED_UNMERGED: stages 3 and 4 -> 2 and clear scan, checks, approval (the T29 clear list, branch kept: no branch effect); stage 2 stays and is listed; stages 0, 1, 5, 6 have no row.
ISSUE_REOPENED and RELEASE_PULLED_BACK_TO_PRERELEASE: from 6, state stays and the row is listed (mapping line 72).
The events come from the collector or Dum-E only (actor condition, as the signer rows of test_p2_18a_actor): a wrong role is refused.
New rows are numbered T40 or higher and sit before T34 in file order. IDENTICAL_PATCH is ruled out (doc line only, no event, no test).
Not here: DRIFT_DETECTED (row 10).
Run: cd engine && python3 -m unittest tests.test_p2_18a_void_rows"""
import copy
import json
import re
import unittest

from bifrost import decider, rowcheck

RULES = json.loads((decider.ROOT / "rules" / "transitions.json").read_text())
ROWS = RULES["rows"]
NEW_EVENTS = ("PR_CLOSED_UNMERGED", "SCOPE_CHANGE", "ISSUE_REOPENED", "RELEASE_PULLED_BACK_TO_PRERELEASE")
WHO = "Dum-E"
WRONG = ("Builder", "Reader", "Engine", "CI", "Specialist", "unknown-role", "")
CLEAR = ["scan", "checks", "approval"]
ESCALATE = {"work": "escalated", "to": ["Jarvis", "Wanda"], "no_reset": True}      # T14 effect, copied


def st(state, work="active", failed=False):
    return {"state": state, "work": work, "done_check_failed": failed}


def ev(kind, who=WHO):
    return {"type": kind, "actor": who}


class TestVoidRows(unittest.TestCase):
    def go(self, state, kind):
        got = decider.decide(st(state), ev(kind))
        self.assertTrue(got["ok"], got)
        self.assertIsNotNone(got["row"])
        return got

    def test_pr_closed_unmerged_from_3_and_4_goes_to_build_and_clears(self):
        for frm in ("3", "4"):
            with self.subTest(frm=frm):
                got = self.go(frm, "PR_CLOSED_UNMERGED")
                self.assertEqual((got["state"], got["effects"]), (st("2"), {"clear": CLEAR}))

    def test_pr_closed_unmerged_in_build_stays_and_is_listed(self):
        got = self.go("2", "PR_CLOSED_UNMERGED")
        self.assertEqual((got["state"], got["effects"]), (st("2"), {"listed": True}))

    def test_pr_closed_unmerged_has_no_row_from_0_1_5_6(self):
        for frm in ("0", "1", "5", "6"):
            with self.subTest(frm=frm):
                got = decider.decide(st(frm), ev("PR_CLOSED_UNMERGED"))
                self.assertEqual((got["ok"], got["state"], got["refused"]), (False, st(frm), f"no row for state {frm} and event PR_CLOSED_UNMERGED"))

    def test_pr_closed_unmerged_clear_list_is_the_one_of_t29(self):
        t29 = next(r for r in ROWS if r["id"] == "T29")
        self.assertEqual(self.go("3", "PR_CLOSED_UNMERGED")["effects"]["clear"], t29["effect"]["clear"])

    def test_scope_change_in_ready_goes_to_backlog(self):
        got = self.go("1", "SCOPE_CHANGE")
        self.assertEqual((got["state"], got["effects"]), (st("0"), {}))

    def test_scope_change_in_build_qa_and_ready_to_merge_escalates_without_reset(self):
        for frm in ("2", "3", "4"):
            with self.subTest(frm=frm):
                got = self.go(frm, "SCOPE_CHANGE")
                self.assertEqual((got["state"], got["effects"]), (st(frm, work="escalated"), ESCALATE))

    def test_scope_change_in_backlog_changes_nothing_ruled_by_the_pm(self):
        got = self.go("0", "SCOPE_CHANGE")
        self.assertEqual((got["state"], got["effects"]), (st("0"), {}))

    def test_scope_change_in_4r_escalates_like_stage_4_ruled_by_the_pm(self):
        got = self.go("4R", "SCOPE_CHANGE")
        self.assertEqual((got["state"], got["effects"]), (st("4R", work="escalated"), ESCALATE))

    def test_scope_change_on_merged_and_released_stays_and_flags_done_void(self):
        for frm in ("5", "6"):
            with self.subTest(frm=frm):
                got = self.go(frm, "SCOPE_CHANGE")
                self.assertEqual((got["state"], got["effects"]), (st(frm), {"done_void": True}))

    def test_old_name_scope_changed_has_no_row(self):
        got = decider.decide(st("1"), ev("SCOPE_CHANGED"))
        self.assertEqual((got["ok"], got["refused"]), (False, "no row for state 1 and event SCOPE_CHANGED"))

    def test_body_change_on_merged_and_released_stays_and_flags_done_void(self):
        for frm in ("5", "6"):
            with self.subTest(frm=frm):
                got = self.go(frm, "BODY_CHANGED")
                self.assertEqual((got["state"], got["effects"]), (st(frm), {"done_void": True}))
                self.assertNotEqual(got["row"], "T14")

    def test_body_change_in_ready_still_goes_to_backlog(self):
        got = self.go("1", "BODY_CHANGED")
        self.assertEqual((got["row"], got["state"]), ("T04", st("0")))

    def test_issue_reopened_after_release_stays_released_and_is_listed(self):
        got = self.go("6", "ISSUE_REOPENED")
        self.assertEqual((got["state"], got["effects"]), (st("6"), {"listed": True}))

    def test_release_pulled_back_to_prerelease_stays_released_and_is_listed(self):
        got = self.go("6", "RELEASE_PULLED_BACK_TO_PRERELEASE")
        self.assertEqual((got["state"], got["effects"]), (st("6"), {"listed": True}))

    def test_old_name_release_pulled_back_has_no_row(self):
        got = decider.decide(st("6"), ev("RELEASE_PULLED_BACK"))
        self.assertEqual((got["ok"], got["refused"]), (False, "no row for state 6 and event RELEASE_PULLED_BACK"))

    def test_a_changed_patch_still_voids(self):
        got = decider.decide(st("3"), {"type": "HEAD_CHANGED"})
        self.assertTrue(got["ok"], got)
        self.assertEqual((got["row"], got["effects"]["void_results"]), ("T18", True))

    def test_the_collector_or_dume_sends_them_a_wrong_role_is_refused(self):
        cases = (("3", "PR_CLOSED_UNMERGED"), ("1", "SCOPE_CHANGE"), ("5", "BODY_CHANGED"), ("6", "ISSUE_REOPENED"),
                 ("6", "RELEASE_PULLED_BACK_TO_PRERELEASE"))
        for frm, kind in cases:
            with self.subTest(frm=frm, event=kind):
                self.assertTrue(decider.decide(st(frm), ev(kind))["ok"])       # the right role is taken (red on main: no row)
                for who in WRONG:
                    got = decider.decide(st(frm), ev(kind, who))
                    self.assertEqual((got["ok"], got["state"], got["refused"]), (False, st(frm), f"no row for state {frm} and event {kind}"))

    def test_new_rows_are_t40_or_higher_and_sit_before_t34(self):
        ids = [r["id"] for r in ROWS]
        new = [r["id"] for r in ROWS if r["event"] in NEW_EVENTS or (r["event"] in ("SCOPE_CHANGE", "BODY_CHANGED") and any(s in r["from"] for s in ("5", "6")))]
        self.assertTrue(new)
        for rid in new:
            with self.subTest(row=rid):
                self.assertGreaterEqual(int(re.fullmatch(r"T(\d+)", rid).group(1)), 40)
                self.assertLess(ids.index(rid), ids.index("T34"))

    def test_rowcheck_accepts_the_done_void_effect(self):
        body = copy.deepcopy(RULES)
        row = next(r for r in body["rows"] if r["id"] == "T30")
        row["effect"] = {"done_void": True}
        self.assertEqual(rowcheck.check_transitions(body), [])

    def test_done_void_is_on_stage_5_and_6_rows_of_scope_and_body_only(self):
        flagged = [r for r in ROWS if "done_void" in r["effect"]]
        self.assertEqual(sorted((r["event"], tuple(r["from"])) for r in flagged), [("BODY_CHANGED", ("5", "6")), ("SCOPE_CHANGE", ("5", "6"))])
        self.assertEqual([r["effect"] for r in flagged], [{"done_void": True}] * 2)
        self.assertEqual(rowcheck.check_transitions(RULES), [])


if __name__ == "__main__":
    unittest.main()
