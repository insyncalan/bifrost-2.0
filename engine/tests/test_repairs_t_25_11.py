"""25-11 14:26, the reader of s62 to s66: repairs of a9208e7 (N8, PROVISIONAL) and 3aab4ff (R3). A part dropped with a CLOSED PR is named twice, as it was (07:37; N8 only where no part was dropped: the Head 13:54, M21122); a PR that was open at the naming and closed since, a merge taken back and made again since: named twice; [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 14:31 item 5: 'N8: yes, no second naming when no PR was open and nothing merged since.' (alan-answers-14-31-25-11.md:6 (Alan approved 'exactly these 7')); Lang stale-labels-6a3ee89]
nothing since: the changed count says nothing on a PARTIAL row too. Refused merges (F3 ruled C, Wanda 26-11 04:53, WO-M22290, PROVISIONAL, ALAN): a refused merge that took the row down from 5, any way down (a dirty state, a red, a CHANGES read, a close), stays in the row count until LOOP_RESOLVED, also across a new PR; a refusal followed directly by MERGED ends with the stage (rollout 3.2; test_f3_refused_count_26_11). Refused.test_another_pr_is_a_fresh_count and test_the_log_of_it_folds moved to ruling C 26-11 (the close is named in the ruling). A new map (MAP_DRAFTED, row below 3) is a way down from 5 too (NEW-MAP ruled A, Wanda 26-11 06:22, WO-M22563, PROVISIONAL): the count stays until LOOP_RESOLVED; test_another_map_is_a_fresh_count moved to the escalation words with it. A dirty state stored by older code counts as told; a clean one told in capitals is no proof, early too."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from test_repairs_r_25_11 import H3, merge, push, state, up  # noqa: E402
from test_rulings_0737_25_11 import parts  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

SAYS = "titles and row disagree"


def opened(t, pr, head):
    return t.refused("CI", {"kind": "PR_OPENED", "pr": pr, "head": head, "size": 9})


class Named(unittest.TestCase):
    def test_a_part_dropped_with_a_closed_pr_is_named_twice(self):
        for named in (True, False):
            t = XT(7, parts=(1, 2))
            opened(t, 2300, H2)
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            if named:
                self.assertIsNone(parts(t, 1, 2))
            self.assertIsNone(parts(t, 1, 1))
            self.assertLess(t.stage, 6, named)
            self.assertIn(SAYS, t.s["blocked_by"])
            self.assertIsNone(parts(t, 1, 1))
            self.assertEqual(t.stage, 6, named)

    def test_the_log_of_it_folds(self):
        t = L(7)
        for by, ev in (("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}), ("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}),
                       ("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T9"}), ("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}), ("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})):
            self.assertIsNone(t.do(by, ev), ev)
        self.assertEqual(t.s["stage"], 6)
        self.assertTrue(t.rebuilt_equal())

    def test_a_pr_open_at_the_naming_and_closed_since(self):
        for event in (False, True):
            t = XT(4, parts=(1, 2))
            self.assertIsNone(parts(t, 1, 2))
            t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
            t.do("CI", {"kind": "PART_COUNT_CHANGED"}) if event else parts(t, 1, 3)
            opened(t, 2300, H2)
            up(t, H2)
            self.assertIn(SAYS, merge(t, H2) or "", event)

    def test_a_merge_taken_back_and_made_again_since(self):
        t = XT(7, parts=(1, 3))
        self.assertIsNone(parts(t, 1, 3))
        t.do("CI", {"kind": "PR_REVERTED"})
        up(t, H1)
        self.assertIsNone(merge(t, H1))
        self.assertIsNone(parts(t, 1, 4))
        opened(t, 2300, H2)
        up(t, H2)
        for head in (H2, H3):
            if head == H3:
                push(t, H3)
                up(t, H3)
            self.assertIn(SAYS, merge(t, head) or "", head)
        self.assertIsNone(parts(t, 1, 4))
        self.assertIsNone(merge(t, H3))

    def test_nothing_since_on_a_partial_row(self):
        t = XT(7, parts=(1, 3))
        self.assertIsNone(parts(t, 1, 3))
        self.assertIsNone(parts(t, 1, 4))
        self.assertNotIn(SAYS, t.s["blocked_by"] or "")
        opened(t, 2300, H2)
        up(t, H2)
        self.assertNotIn(SAYS, t.s["blocked_by"] or "")
        self.assertIsNone(merge(t, H2))
        self.assertEqual(len(t.s["parts"]["merged"]), 2)

    def test_the_event_on_a_partial_row_holds_the_merge_until_parts_set(self):
        # moved 26-11 from the event sub-case of test_nothing_since_on_a_partial_row (which asserted the merge went through) by Q2 = B (Wanda 04:51, WO-M22271): INV:96 holds (the Head 25-11 06:25, M19899, FINAL)
        t = XT(7, parts=(1, 3))
        self.assertIsNone(parts(t, 1, 3))
        self.assertIsNone(t.refused("CI", {"kind": "PART_COUNT_CHANGED"}))
        opened(t, 2300, H2)
        up(t, H2)
        self.assertIn(SAYS, merge(t, H2) or "")
        self.assertIsNone(parts(t, 1, 3))
        self.assertIsNone(merge(t, H2))
        self.assertEqual(len(t.s["parts"]["merged"]), 2)

    def test_a_drift_since(self):
        t = XT(7, parts=(1, 3))
        parts(t, 1, 3)
        t.do("CI", {"kind": "DRIFT_DETECTED"})
        parts(t, 1, 4)
        opened(t, 2300, H2)
        up(t, H2)
        self.assertIn(SAYS, merge(t, H2) or "")


class Refused(unittest.TestCase):
    def refuse(self, t, head=H1):
        self.assertIsNone(t.refused("Head", {"kind": "MERGE_REFUSED", "head": head, "reason": "r"}))

    def test_another_pr_is_a_fresh_count(self):
        t = XT(6)
        self.refuse(t)
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        opened(t, 2300, H2)
        up(t, H2)
        self.refuse(t, H2)
        self.assertEqual(merge(t, H2), "merge needs stage 5 (Ready to merge) with nothing left to wait for; the ticket is at 5: escalated to Head after 1 attempts: merge refused twice: the Head diagnoses")      # moved with F3 ruling C (Wanda 26-11 04:53): was self.assertIsNone(merge(t, H2))

    def test_another_map_is_a_fresh_count(self):
        t = XT(6)
        self.refuse(t)
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Partial" for p in POINTS}})
        self.assertLess(t.stage, 3)
        up(t, H1)
        self.refuse(t)
        self.assertEqual(merge(t, H1), "merge needs stage 5 (Ready to merge) with nothing left to wait for; the ticket is at 5: escalated to Head after 1 attempts: merge refused twice: the Head diagnoses")      # moved with NEW-MAP ruling A (Wanda 26-11 06:22): was self.assertIsNone(merge(t, H1))

    def test_the_log_of_it_folds(self):
        t = L(6)
        for by, ev in (("Head", {"kind": "MERGE_REFUSED", "head": H1, "reason": "r"}), ("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("CI", {"kind": "PR_OPENED", "pr": 2300, "head": H2, "size": 9})):
            self.assertIsNone(t.do(by, ev), ev)
        self.assertEqual(t.s["flags"]["back_to_4_from_5"], 1)      # moved with F3 ruling C (Wanda 26-11 04:53): was self.assertNotIn("back_to_4_from_5", t.s["flags"])
        self.assertTrue(t.rebuilt_equal())


class Told(unittest.TestCase):
    def test_a_dirty_state_stored_by_older_code_counts(self):
        t = XT(6)
        state(t, "dirty", head=H2)
        for k in ("dirty", "clean"):
            t._st["context"]["early_merge"][H2].pop(k, None)
        state(t, "behind", head=H2)
        push(t, H2, pure_merge_of_main=True)
        self.assertIsNone(t.s["read"])

    def test_a_clean_one_in_capitals_is_no_proof_early_too(self):
        for last in ("behind", None):
            t = XT(6)
            state(t, "dirty", head=H2)
            state(t, "clean", head=H2.upper())
            if last:
                state(t, last, head=H2.upper())
            push(t, H2, pure_merge_of_main=True)
            self.assertIsNone(t.s["read"], last)

    def test_a_row_sent_back_by_another_pr_says_what_it_waits_for(self):
        for red in (False, True):
            t = XT(7)
            t.do("CI", {"kind": "PR_REVERTED"})
            if red:
                t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "x"})
            push(t)
            opened(t, 2300, H2)
            self.assertNotIn("new head", t.s["blocked_by"])


if __name__ == "__main__":
    unittest.main()
