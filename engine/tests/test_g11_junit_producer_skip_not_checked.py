"""Row 2306 follow-up (WO-M61433): tools/junit_producer_cron.py skips a row that ends NOT CHECKED (no named tests, no body) and takes the NEXT row in the same tick.
No network, no store, no gh: the dume and gate calls are fakes (helpers of test_g11_qa_junit_producer)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_g11_qa_junit_producer import BODY, H1, H2, Args, Fake, row, writes_junit, q  # noqa: E402

NO_TESTS = "Definition of done\nDoD-1 | AP1: x | something that is not a test id\n"


class SkipNotChecked(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.runs = os.path.join(t.name, "qa-runs")
        self.mirror = os.path.join(t.name, "mirror")
        os.makedirs(os.path.join(self.mirror, q.MIRROR_REPO))
        self.out = []

    def tick(self, rows, bodies, fake):
        return q.tick(Args(self.runs, self.mirror, True, bodies), rows, self.out.append, fake)

    def junit(self, ref, head):
        return (Path(self.runs) / "facts" / ("%s-%s" % (ref, head[:8])) / "junit.xml").is_file()

    def skipped(self, t):
        return [x for x in self.out if x.startswith("NOT CHECKED: ticket %s:" % t)]

    def test_a_not_checked_first_row_is_skipped_and_the_second_is_taken(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = Fake(self.runs, gate=writes_junit(self.runs, "6", H2))
        self.assertEqual(self.tick(rows, {"1": NO_TESTS, "2": BODY}, fake), 0, self.out)
        self.assertEqual(len(self.skipped("1")), 1, self.out)
        self.assertIn("no named tests", self.skipped("1")[0])
        self.assertTrue(self.junit("6", H2))
        self.assertFalse(self.junit("5", H1))
        self.assertTrue((Path(self.runs) / "named" / "6.txt").is_file())
        self.assertFalse((Path(self.runs) / "named" / "5.txt").exists())

    def test_every_row_not_checked_gives_one_line_each_no_junit_exit_2(self):
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = Fake(self.runs, gate=writes_junit(self.runs, "5", H1))
        self.assertEqual(self.tick(rows, {"1": NO_TESTS, "2": ""}, fake), 2, self.out)
        self.assertEqual(len(self.skipped("1")), 1, self.out)
        self.assertEqual(len(self.skipped("2")), 1, self.out)
        self.assertEqual(fake.calls, [])
        self.assertFalse(self.junit("5", H1) or self.junit("6", H2))

    def test_hostile_empty_list_and_a_row_with_a_missing_body(self):
        fake = Fake(self.runs)
        self.assertEqual(self.tick({}, {}, fake), 0, self.out)
        self.assertEqual(fake.calls, [])
        self.out.clear()
        rows = {"1": row(5, H1), "2": row(6, H2)}
        fake = Fake(self.runs, gate=writes_junit(self.runs, "6", H2))
        self.assertEqual(self.tick(rows, {"2": BODY}, fake), 0, self.out)     # ticket 1 has no body key at all
        self.assertEqual(len(self.skipped("1")), 1, self.out)
        self.assertTrue(self.junit("6", H2))


if __name__ == "__main__":
    unittest.main()
