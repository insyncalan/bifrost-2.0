"""Row 2131 (09:26 tick: picked=0 rc=2): a stage 2-4 ticket with no entry in `files` made busy None, so file_clash was NOT CHECKED for every row.
Fix in tools/pickup_path.py gather(): such a ticket falls back to its open pull request's files (data["open_prs"]); absent from both stays NOT CHECKED."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import pickup_path  # noqa: E402
from bifrost import entry_check as e  # noqa: E402
from tests.test_entry_facts_queue_rows import data, kvrows, HEAD  # noqa: E402
from tests.test_w5_1b_entry_check import why  # noqa: E402

PICKUP = pickup_path.kv_pickup("go", now=0)


class BusyFallback(unittest.TestCase):
    def decide(self, **more):
        d = data(["2"], {"2": ["z.py"]}, **more)      # stage 3 ticket 9 has no entry in `files`
        return pickup_path.kv_decide(kvrows({"2": 1, "9": 3}), ["2"], HEAD, PICKUP, d)[0]

    def test_a_busy_ticket_missing_from_files_uses_its_open_pr_files(self):
        row = self.decide(open_prs={"9": {"pr": 5, "files": ["a.py"]}})
        self.assertEqual((row["action"], row["check"]["result"]), ("pick", "pass"))
        self.assertEqual(row["facts"]["busy"], [{"ticket": "9", "stage": 3, "files": ["a.py"]}])

    def test_the_fallback_files_still_clash(self):
        row = self.decide(open_prs={"9": {"pr": 5, "files": ["z.py"]}})
        self.assertEqual(row["action"], "skip")
        self.assertTrue(why(row["check"], "file_clash")[0].startswith("same files as"), why(row["check"], "file_clash"))

    def test_absent_from_files_and_open_prs_stays_not_checked(self):
        row = self.decide(open_prs={"7": {"pr": 6, "files": ["a.py"]}})
        self.assertIsNone(row["facts"]["busy"])
        self.assertEqual(row["action"], "skip")
        self.assertTrue(why(row["check"], "file_clash")[0].startswith(e.NC))


if __name__ == "__main__":
    unittest.main()
