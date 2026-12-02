"""Row 1984 (follow-up of 1968, Hawkeye/Jarvis 21:59): the docstrings of exit_tick and exit_tick_run say what the code does now (a ledger writer exists with --db; the facts file is hand-made input that nothing produces yet). Text greps only."""
import os
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))


def src(name):
    with open(os.path.join(ROOT, "tools", name), encoding="utf-8") as f:
        return f.read()


class Text(unittest.TestCase):
    def test_exit_tick_run_no_longer_says_exit_tick_has_no_writer(self):
        t = src("exit_tick_run.py")
        self.assertNotIn("In the first PR exit_tick has no writer", t)
        self.assertIn("Without --db, exit_tick has no writer", t)

    def test_the_exit_tick_limit_line_names_the_forged_pass_and_the_missing_facts_producer(self):
        t = src("exit_tick.py")
        limit = [x for x in t.split("\n") if x.startswith("LIMIT:")]
        self.assertEqual(len(limit), 2, limit)
        self.assertIn("hand-made facts file", limit[1])
        self.assertIn("nothing produces the facts file", limit[1])


if __name__ == "__main__":
    unittest.main()
