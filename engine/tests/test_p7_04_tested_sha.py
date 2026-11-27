"""P7-04: Mergify merges exactly the sha it tested. What the engine must guarantee (each is a test below):
1. NO_TESTED_SHA: a MERGED with no tested draft (no queue facts, no pass) is "not checked": tested_sha None, outside_pipeline and sha_mismatch true, never a clean MERGED.   [pin]
2. TREE_DIFFERS: a MERGED whose tree differs from the tree of the draft it names as tested is flagged, also when its head sha is a passed sha.   [code]
3. HEAD_CHANGED: a head that changed after the queue test is not merged as tested: the pass of the old head does not vouch for a merge of the new head.   [pin]
4. SAME_QUEUE_RUN: two queue runs for one PR: the merge is judged against its own run; the tree of a run that failed never counts, and a pass of run 1 does not vouch for the tree of run 2.   [pin]
5. SAME_TICKET: a draft that passed for another ticket does not vouch for this ticket's merge, even with an identical tree.   [code]
Run: cd engine && python3 -m unittest tests.test_p7_04_tested_sha"""
import unittest

from bifrost import merge_path

PR_HEAD, PR_HEAD2 = "a" * 40, "b" * 40
D1, D2 = "1" * 40, "2" * 40
T1, T2 = "c" * 40, "d" * 40
MERGE = "9" * 40


def facts(ticket, draft, tree, conclusion="success"):
    return {"name": "MERGE_FACTS", "ticket": ticket, "head_sha": PR_HEAD, "evidence": MERGE, "tree": tree, "files": ["x.py"],
            "queue": {"pr": 5, "head_sha": draft, "head_ref": "mergify/merge-queue/x", "tree": tree, "conclusion": conclusion, "run_url": None, "run_id": 1}}


def result(ticket, draft, res="pass"):
    return {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": res, "head_sha": draft, "ticket": ticket}


def merged(ticket, tree, head=PR_HEAD):
    return {"name": "MERGED", "ticket": ticket, "head_sha": head, "evidence": MERGE, "tree": tree, "actor": "mergify[bot]"}


def final(events):
    return [e for e in merge_path.engine_events(events) if e["type"] == "MERGED"][-1]


def flags(e):
    return (e["outside_pipeline"], e["sha_mismatch"], e["tested_sha"])


class TestedSha(unittest.TestCase):
    def test_1_no_tested_sha_is_not_checked_never_a_pass(self):
        for name, evs in (("nothing", [merged("t1", T1)]), ("facts only, no pass", [facts("t1", D1, T1), merged("t1", T1)]),
                          ("pass only, no tree", [result("t1", D1), merged("t1", T1)]), ("pass after the merge", [merged("t1", T1), result("t1", D1), facts("t1", D1, T1)])):
            self.assertEqual(flags(final(evs)), (True, True, None), name)

    def test_1_control_the_tested_merge_is_clean(self):
        self.assertEqual(flags(final([facts("t1", D1, T1), result("t1", D1), merged("t1", T1)])), (False, False, D1))

    def test_2_head_sha_passed_but_merged_tree_is_not_the_tested_tree(self):
        evs = [facts("t1", D1, T1), result("t1", D1), merged("t1", T2, head=D1)]      # the merge names the passed draft head, its tree is another
        self.assertEqual(flags(final(evs)), (True, True, None))

    def test_3_head_changed_after_the_test(self):
        evs = [facts("t1", D1, T1), result("t1", D1), merged("t1", T2, head=PR_HEAD2)]
        self.assertEqual(flags(final(evs)), (True, True, None))

    def test_4_two_queue_runs_are_judged_apart(self):
        failed_run2 = [facts("t1", D1, T1), result("t1", D1), facts("t1", D2, T2, "failure"), result("t1", D2, "fail")]
        self.assertEqual(flags(final(failed_run2 + [merged("t1", T2)])), (True, True, None))      # the failed run's tree never counts
        self.assertEqual(flags(final(failed_run2 + [merged("t1", T1)])), (False, False, D1))      # run 1 passed and was merged as tested
        both_pass = [facts("t1", D1, T1), result("t1", D1), facts("t1", D2, T2), result("t1", D2)]
        self.assertEqual(flags(final(both_pass + [merged("t1", T2)])), (False, False, D2))
        self.assertEqual(flags(final([facts("t1", D1, T1), result("t1", D1), facts("t1", D2, T2), merged("t1", T2)])), (True, True, None))      # run 2 has no pass yet

    def test_5_a_pass_for_another_ticket_does_not_vouch(self):
        evs = [facts("t2", D2, T1), result("t2", D2), merged("t1", T1)]      # same tree, other ticket
        self.assertEqual(flags(final(evs)), (True, True, None))


if __name__ == "__main__":
    unittest.main()
