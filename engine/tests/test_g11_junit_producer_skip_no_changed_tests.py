"""Row 2322 follow-up (Jarvis WO-M62225): tools/junit_producer_cron.py skips a row whose qa_run says 'NOT_CHECKED no changed tests' (a PR head already in main, like 1366) and takes the NEXT row in the same tick.
No network, no store, no gh: the dume and gate calls are fakes (helpers of test_g11_qa_junit_producer)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, H1, H2, Args, Fake, row, writes_junit, q  # noqa: E402

NO_TESTS = "QA 5 aaaaaaaa NOT_CHECKED no changed tests (nothing to run: a change with no test is not QA-passed)"


class TextFake(Fake):
    """the gate call answers per head: a dict {head: (rc, text)}; a head with writes_junit also writes junit.xml."""
    def __init__(self, runs, answers):
        super().__init__(runs)
        self.answers = answers

    def __call__(self, argv, timeout, env=None):
        if argv[0] == "bash" and "--head" in argv:
            self.calls.append((list(argv), timeout, env))
            head = argv[argv.index("--head") + 1]
            rc, text, junit = self.answers[head]
            if junit:
                writes_junit(self.runs, argv[argv.index("--ref") + 1], head)(argv)
            return rc, text
        return super().__call__(argv, timeout, env)

    def qa_heads(self):
        return [c[0][c[0].index("--head") + 1] for c in self.calls if c[0][0] == "bash"]


class SkipNoChangedTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        os.makedirs(os.path.join(self.mirror, q.MIRROR_REPO))
        self.out = []

    def tick(self, rows, fake):
        return q.tick(Args(self.runs, self.mirror, True, {k: BODY for k in rows}), rows, self.out.append, fake)

    def junit(self, ref, head):
        return (Path(self.runs) / "facts" / ("%s-%s" % (ref, head[:8])) / "junit.xml").is_file()

    def test_a_no_changed_tests_row_is_skipped_and_the_next_row_is_taken(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = TextFake(self.runs, {H1: (2, NO_TESTS, False), H2: (0, "", True)})
        self.assertEqual(self.tick(rows, fake), 0, self.out)
        self.assertEqual(fake.qa_heads(), [H1, H2])
        skipped = [x for x in self.out if x.startswith("NOT CHECKED: ticket 1:")]
        self.assertEqual(len(skipped), 1, self.out)
        self.assertIn("no changed tests", skipped[0])
        self.assertTrue(self.junit("6", H2))
        self.assertFalse(self.junit("5", H1))
        self.assertFalse((Path(self.runs) / "work" / ("5-" + H1[:8])).exists())      # the clone of the skipped row is removed

    def test_every_row_with_no_changed_tests_gives_one_line_each_no_junit_exit_2(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = TextFake(self.runs, {H1: (2, NO_TESTS, False), H2: (2, NO_TESTS, False)})
        self.assertEqual(self.tick(rows, fake), 2, self.out)
        self.assertEqual([len([x for x in self.out if x.startswith("NOT CHECKED: ticket %s:" % t)]) for t in "12"], [1, 1], self.out)
        self.assertFalse(self.junit("5", H1) or self.junit("6", H2))

    def test_any_other_failure_still_stops_the_tick_at_that_row(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = TextFake(self.runs, {H1: (2, "QA 5 aaaaaaaa FAIL something else", False), H2: (0, "", True)})
        self.assertEqual(self.tick(rows, fake), 2, self.out)
        self.assertEqual(fake.qa_heads(), [H1])      # one run per tick, as before
        self.assertFalse(self.junit("6", H2))

    def test_a_row_with_changed_tests_is_as_before(self):
        fake = TextFake(self.runs, {H1: (0, "", True)})
        self.assertEqual(self.tick({"1": row(5, H1)}, fake), 0, self.out)
        self.assertTrue(self.junit("5", H1))
        self.assertFalse([x for x in self.out if "no changed tests" in x])

    def test_the_skip_text_must_be_the_qa_run_word_not_any_text(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = TextFake(self.runs, {H1: (2, "log mentions changed tests somewhere", False), H2: (0, "", True)})
        self.assertEqual(self.tick(rows, fake), 2, self.out)
        self.assertEqual(fake.qa_heads(), [H1])


if __name__ == "__main__":
    unittest.main()
