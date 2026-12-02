"""Row 1983 (follow-up of 1966, Hawkeye 21:59): a malformed PR value in a KV row is a conflict (not read), never ignored; the install doc says what the code reads. Pure: pr_of on dicts, and greps of the doc text."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import sweep_tick  # noqa: E402

DOC = os.path.join(ROOT, "docs", "sweep-tick-install.md")


class PrOf(unittest.TestCase):
    def test_a_malformed_pr_next_to_a_good_one_is_not_read(self):
        for bad in ("88", True, False, 0, -1, 88.0, [88], {"n": 88}, ""):
            for good_at in ({"gh_state": {"pr": 88}}, {"live_gates": {"pr": 88}}):
                self.assertIsNone(sweep_tick.pr_of(dict(good_at, pr=bad)), repr((bad, good_at)))
            self.assertIsNone(sweep_tick.pr_of({"pr": 88, "gh_state": {"pr": bad}}), repr(bad))
            self.assertIsNone(sweep_tick.pr_of({"pr": 88, "live_gates": {"pr": bad}}), repr(bad))

    def test_a_malformed_pr_alone_is_not_read_and_an_absent_one_is_not_a_conflict(self):
        for bad in ("88", True, 0, -1, 88.0):
            self.assertIsNone(sweep_tick.pr_of({"pr": bad}), repr(bad))
        for absent in ({}, {"pr": None}, {"gh_state": {}}, {"gh_state": None, "live_gates": {"pr": None}}, {"gh_state": "x"}):
            self.assertIsNone(sweep_tick.pr_of(absent), repr(absent))
        self.assertEqual(sweep_tick.pr_of({"pr": 88}), 88)
        self.assertEqual(sweep_tick.pr_of({"pr": None, "gh_state": {"pr": 5}, "live_gates": {}}), 5)
        self.assertEqual(sweep_tick.pr_of({"pr": 88, "gh_state": {"pr": 88}, "live_gates": {"pr": 88}}), 88)


class Doc(unittest.TestCase):
    def setUp(self):
        with open(DOC, encoding="utf-8") as f:
            self.t = f.read()

    def test_the_doc_names_the_row_pr_and_the_conflict(self):
        self.assertNotIn("true when the row holds a PR number in `gh_state.pr` or `live_gates.pr`;", self.t)
        self.assertIn("`pr`, `gh_state.pr` or `live_gates.pr`", self.t)
        self.assertIn("two different numbers", self.t)
        self.assertIn("malformed", self.t)

    def test_the_doc_says_the_gather_lines_print_only_with_verbose(self):
        self.assertNotIn("One `sweep gather T <name> ...` line per gathered ticket. The shadow output lists them", self.t)
        self.assertIn("`sweep gather T <name> ...` lines print only with `--verbose`", self.t)


if __name__ == "__main__":
    unittest.main()
