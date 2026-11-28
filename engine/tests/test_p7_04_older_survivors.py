"""P7-04: the three mutants of the older merge_path code that the existing tests let survive (found on the gap review).
(1) a CHECKS_FAILED dequeue whose failing list is NOT red (Scan alone) is no MERGE_FAILED and takes no pass back.
(2) a dequeue with a code that is neither a failed nor an interrupted code is recorded only: no event, no pass taken back.
(3) a merge that carries no tree is judged by its sha alone: a passed sha with a known tree is still a clean, tested merge; the same the other way round: a passed sha whose tree is not known
    is judged by its sha alone, whatever tree the merge carries.
Run: cd engine && python3 -m unittest tests.test_p7_04_older_survivors"""
import unittest

from bifrost import merge_path
from tests.test_p7_04_gap import PASSED, dequeue
from tests.test_p7_04_tested_sha import D1, T1, final, flags, merged, result


class TestOlderSurvivors(unittest.TestCase):
    def test_a_failing_list_that_is_not_red_is_no_failure_and_keeps_the_pass(self):
        evs = PASSED + [dequeue("CHECKS_FAILED", D1, dequeue_checks=["Scan"])]
        self.assertEqual(merge_path.engine_events(evs), [])
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), (False, False, D1))

    def test_an_unknown_dequeue_code_is_recorded_only_and_keeps_the_pass(self):
        evs = PASSED + [dequeue("SOMETHING_ELSE", D1)]
        self.assertEqual(merge_path.engine_events(evs), [])
        self.assertEqual(flags(final(evs + [merged("t1", T1)])), (False, False, D1))

    def test_a_merge_with_no_tree_is_judged_by_its_sha_alone(self):
        self.assertEqual(flags(final(PASSED + [merged("t1", None, head=D1)])), (False, False, D1))

    def test_a_passed_sha_with_no_known_tree_is_judged_by_its_sha_alone(self):
        self.assertEqual(flags(final([result("t1", D1), merged("t1", T1, head=D1)])), (False, False, D1))


if __name__ == "__main__":
    unittest.main()
