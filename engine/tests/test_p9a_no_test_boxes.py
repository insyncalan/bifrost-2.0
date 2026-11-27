"""P9a-05b: a replay pass must not add rows to the rejected table for lines it already refused (plan row P9a-05b).
Fixtures only: the recorded stream of tests/fixtures/p9a_stream, a temp ledger, no network, no token.
Run: cd engine && python3 -m unittest tests.test_p9a_no_test_boxes"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from test_p9a_replay_ledger import T0, feed  # noqa: E402


class RejectedNotRecordedAgain(unittest.TestCase):
    def test_second_pass_adds_no_rejected_row(self):
        from bifrost import dume
        with tempfile.TemporaryDirectory() as tmp:
            g = dume.Gateway(os.path.join(tmp, "one.db"), now=lambda: T0, backup=False)
            self.addCleanup(g.close)
            feed(g)
            n1 = g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0]
            self.assertGreater(n1, 0)
            feed(g)
            self.assertEqual(g.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], n1)


if __name__ == "__main__":
    unittest.main()
