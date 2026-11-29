"""W5-1: build progress is the count of named tests passing; no rise at +4 stops the build. One functional test per box, plus the bad inputs."""
import unittest

from bifrost import build_progress as bp

NAMED = ["tests/test_x.py::test_a", "tests/test_x.py::test_b", "tests/test_x.py::test_c"]


class Count(unittest.TestCase):
    def test_only_named_tests_that_pass_count(self):
        res = {NAMED[0]: "pass", NAMED[1]: "fail", "tests/test_x.py::test_other": "pass"}
        self.assertEqual(bp.passing(NAMED, res), 1)
        self.assertEqual(bp.passing(NAMED, {}), 0)

    def test_results_that_were_not_read_are_not_a_count(self):
        self.assertIsNone(bp.passing(NAMED, None))
        self.assertIsNone(bp.passing([], {NAMED[0]: "pass"}))
        self.assertIsNone(bp.passing("tests/test_x.py::test_a", {}))


class Step(unittest.TestCase):
    def test_hour_0_is_the_baseline_even_at_zero(self):
        self.assertEqual(bp.step(0, [], 0)["action"], "baseline")

    def test_at_plus_2_no_movement_does_not_stop(self):
        got = bp.step(2, [0], 0)
        self.assertEqual((got["action"], got["moved"]), ("keep", False))

    def test_at_the_stop_hour_5_a_rise_keeps_the_build_open_and_no_rise_stops_it(self):
        self.assertEqual(bp.step(4, [0, 1], 1)["action"], "keep")                 # +4 only logs (G11 R6)
        self.assertEqual(bp.step(5, [0, 1], 2)["action"], "keep")
        self.assertEqual(bp.step(5, [0, 1], 1)["action"], "stop")
        self.assertEqual(bp.step(5, [0, 2], 1)["action"], "stop")                 # a fall is no rise

    def test_after_the_stop_hour_no_rise_stops(self):
        self.assertEqual(bp.step(6, [0, 1, 2], 3)["action"], "keep")
        self.assertEqual(bp.step(6, [0, 1, 2], 2)["action"], "stop")
        self.assertEqual(bp.step(8, [0, 1, 2, 2], 2)["action"], "stop")

    def test_a_qa_fail_starts_a_new_window_from_the_count_at_the_fail(self):
        self.assertEqual(bp.step(2, [3], 3)["action"], "keep")                    # +2 of the new window: no stop yet
        self.assertEqual(bp.step(5, [3, 3], 3)["action"], "stop")

    def test_an_unread_count_is_not_checked_and_never_a_stop(self):
        self.assertEqual(bp.step(5, [0, 0], None)["action"], "not checked")

    def test_a_bad_hour_is_refused(self):
        for bad in (-1, 2.5, True, None):
            with self.assertRaises(ValueError):
                bp.step(bad, [0], 1)


if __name__ == "__main__":
    unittest.main()
