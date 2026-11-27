"""P7-05 / P7-06 gap: the Rework proofs must each be tied to the FIXED head (design: test-honesty runs again, named and affected tests run again on the fixed head,
a fresh reader reads the fix diff of that head). A proof that ran on the failed head, or on any other head, never passes a fix.
OPEN QUESTION: who records the per-head proofs (Dum-E pre_ci record?) and what calls rework.submit_on_head in the tick: the plan and design are silent, so only the pure rule is built here.
Run: cd engine && python3 -m unittest tests.test_p7_05_06_rework"""
import unittest

from bifrost import decider, merge_path, rework

H, H2, H3 = "b" * 40, "c" * 40, "d" * 40
S4R = {"state": "4R", "work": "active", "done_check_failed": False}
KW = dict(failed_head=H, fixed_head=H2, pr_files=["a.py"], fix_files=["a.py"], read_head=H2)
ALL = {"honesty": H2, "named_tests": H2, "affected_tests": H2}


class ReworkOnFixedHead(unittest.TestCase):
    def test_1_all_proofs_on_the_fixed_head_pass_and_the_ticket_goes_back_to_the_queue(self):
        ev = rework.submit_on_head("1712", proofs=ALL, **KW)
        self.assertEqual((ev["type"], ev["result"], ev["reasons"], ev["head_sha"]), ("REWORK_SUBMITTED", "pass", [], H2))
        self.assertEqual(decider.decide(S4R, ev)["state"]["state"], "4")

    def test_2_a_proof_from_another_head_or_a_missing_proof_fails_and_names_it(self):
        for name in ALL:
            for bad in (H, H3, None):
                proofs = dict(ALL, **{name: bad})
                ev = rework.submit_on_head("1712", proofs=proofs, **KW)
                self.assertEqual(ev["result"], "fail", (name, bad))
                self.assertIn("%s not on the fixed head" % name, ev["reasons"])
                self.assertEqual(decider.decide(S4R, ev)["state"]["state"], "4R", (name, bad))
            gone = {k: v for k, v in ALL.items() if k != name}
            self.assertEqual(rework.submit_on_head("1712", proofs=gone, **KW)["result"], "fail", name)

    def test_3_the_old_rules_still_apply(self):
        self.assertEqual(rework.submit_on_head("1712", proofs=ALL, **dict(KW, fix_files=["new.py"]))["result"], "fail")
        self.assertEqual(rework.submit_on_head("1712", proofs=ALL, **dict(KW, read_head=H))["result"], "fail")
        same = dict(KW, fixed_head=H, read_head=H)
        self.assertEqual(rework.submit_on_head("1712", proofs={k: H for k in ALL}, **same)["result"], "fail")      # no new commit

    def test_4_a_merge_failed_reaches_rework_and_the_fix_read_is_the_fix_diff_only(self):
        self.assertEqual(decider.decide({"state": "4", "work": "active", "done_check_failed": False}, merge_path.merge_failed(H, "conflict", "1712"))["state"]["state"], "4R")
        self.assertFalse(rework.fix_read_order("1712", 7, H, H2, ["a.py"])["whole_pr"])


if __name__ == "__main__":
    unittest.main()
