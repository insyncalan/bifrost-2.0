"""P7-04 gap: what of "Mergify merges exactly the sha it tested" an offline engine test CAN pin, beyond tests.test_p7_04_tested_sha.
(a) already pinned elsewhere: clark .mergify.yml merge_method merge + batch_size 1 (clark tests/test_mergify_config_1581.py); the engine flags a merge with no/other/changed/other-ticket test (test_p7_04_tested_sha).
(b) pinned here: a pass that was taken back (a red after the pass, a dequeue for red or interruption, a conflict) never vouches for a later merge, by head or by tree; a pass of another check
    (not "Tests passed") or a stale one never vouches; a pass of another ticket never vouches by head either; a flag the collector already set is never cleared; a merge naming the passed head
    but a different known tree is judged by the tree.
(c) NOT testable offline: that Mergify itself merges only the tested sha (live Mergify behaviour: its merge commit, its queue, its batch_size handling).
Run: cd engine && python3 -m unittest tests.test_p7_04_gap"""
import unittest

from bifrost import merge_path
from tests.test_p7_04_tested_sha import D1, D2, MERGE, PR_HEAD, T1, T2, facts, final, flags, merged, result


def dequeue(code, head, **kw):
    e = {"name": "MERGE_DEQUEUED", "ticket": "t1", "head_sha": head, "dequeue_code": code, "pr": 5, "queued_at": "2026-11-27T10:00:00Z", "left_at": "2026-11-27T10:30:00Z"}
    e.update(kw)
    return e


PASSED = [facts("t1", D1, T1), result("t1", D1)]
UNTESTED = (True, True, None)


class PassTakenBack(unittest.TestCase):
    def test_control_a_pass_then_merge_by_tree_or_by_head_is_clean(self):
        self.assertEqual(flags(final(PASSED + [merged("t1", T1)])), (False, False, D1))
        self.assertEqual(flags(final(PASSED + [merged("t1", T1, head=D1)])), (False, False, D1))

    def test_red_after_the_pass_voids_it_by_head_and_by_tree(self):
        evs = PASSED + [result("t1", D1, "fail")]
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)
        self.assertEqual(flags(final(evs + [merged("t1", T1, head=D1)])), UNTESTED)

    def test_conflict_after_the_pass_voids_it(self):
        evs = PASSED + [{"name": "MERGE_CONFLICT", "ticket": "t1", "head_sha": D1}]
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)
        self.assertEqual(flags(final(evs + [merged("t1", T1, head=D1)])), UNTESTED)

    def test_dequeue_for_red_after_the_pass_voids_it_by_tree_too(self):
        evs = PASSED + [dequeue("CHECKS_FAILED", D1, dequeue_checks=["ubuntu-latest (compile)"])]
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)
        self.assertEqual(flags(final(evs + [merged("t1", T1, head=D1)])), UNTESTED)

    def test_interrupted_dequeue_after_the_pass_voids_it_by_tree_too(self):
        evs = PASSED + [dequeue("CHECKS_INTERRUPTED", D1)]
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)
        self.assertEqual(flags(final(evs + [merged("t1", T1, head=D1)])), UNTESTED)

    def test_a_new_pass_after_the_dequeue_vouches_again(self):
        evs = PASSED + [dequeue("CHECKS_INTERRUPTED", D1), facts("t1", D2, T1), result("t1", D2)]
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), (False, False, D2))


    def test_a_red_dequeue_drops_only_its_own_trees_pass(self):
        evs = [facts("t1", D1, T1), result("t1", D1), facts("t2", D2, T2), result("t2", D2), dequeue("CHECKS_FAILED", D1, dequeue_checks=["ubuntu-latest (compile)"])]
        self.assertEqual(flags(final(evs + [merged("t2", T2)])), (False, False, D2))      # the other PR's pass by tree stays
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)

    def test_an_interrupted_dequeue_drops_only_its_own_trees_pass(self):
        evs = [facts("t1", D1, T1), result("t1", D1), facts("t2", D2, T2), result("t2", D2), dequeue("CHECKS_INTERRUPTED", D1)]
        self.assertEqual(flags(final(evs + [merged("t2", T2)])), (False, False, D2))
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)

    def test_same_tree_head_unchanged_no_new_pass_after_the_dequeue_is_not_tested(self):
        evs = PASSED + [dequeue("CHECKS_INTERRUPTED", D1)]
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), UNTESTED)      # the dequeued head's tree, no new pass: not tested


class WhatDoesNotVouch(unittest.TestCase):
    def test_another_check_or_a_stale_pass_never_vouches(self):
        other = dict(result("t1", D1), check="Summary")
        stale = dict(result("t1", D1), stale=True)
        for name, p in (("other check", other), ("stale", stale)):
            self.assertEqual(flags(final([facts("t1", D1, T1), p, merged("t1", T1)])), UNTESTED, name)
            self.assertEqual(flags(final([facts("t1", D1, T1), p, merged("t1", T1, head=D1)])), UNTESTED, name)

    def test_a_pass_of_another_ticket_does_not_vouch_by_head(self):
        self.assertEqual(flags(final([facts("t2", PR_HEAD, T1), result("t2", PR_HEAD), merged("t1", T1)])), UNTESTED)

    def test_a_failed_queue_fact_never_gives_its_tree(self):
        self.assertEqual(flags(final([facts("t1", D1, T1, "failure"), result("t1", D1), merged("t1", T1)])), UNTESTED)

    def test_a_flag_the_collector_set_is_never_cleared(self):
        e = dict(merged("t1", T1), outside_pipeline=True)
        self.assertEqual(flags(final(PASSED + [e])), (True, False, D1))      # tested, but the collector said outside the pipeline: stays recorded

    def test_the_merge_sha_is_the_evidence_not_the_tested_sha(self):
        e = final(PASSED + [merged("t1", T1)])
        self.assertEqual((e["merge_sha"], e["tested_sha"]), (MERGE, D1))
        self.assertNotEqual(e["merge_sha"], e["tested_sha"])      # merge_method merge: a new sha with the tested tree


if __name__ == "__main__":
    unittest.main()
