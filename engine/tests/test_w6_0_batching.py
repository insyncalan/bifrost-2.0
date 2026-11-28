"""W6-0: Mergify batching. Fixture: 3 PRs, one red -> 2 MERGED and 1 MERGE_FAILED (functional); a batch of 1 behaves as a single PR (regression)."""
import json
import unittest
from pathlib import Path

from bifrost import merge_path as mp

RULES = json.loads((Path(__file__).resolve().parents[2] / "rules" / "transitions.json").read_text())


def red(*bad):
    return lambda group: not any(p in bad for p in group)


class Batching(unittest.TestCase):
    def kinds(self, got):
        return [e["type"] for e in got["events"]]

    def test_three_prs_one_red_gives_two_merged_and_one_merge_failed(self):
        got = mp.run_queue([101, 102, 103], red(102))
        self.assertEqual(got["events"], [{"type": "MERGED", "pr": 101}, {"type": "MERGE_FAILED", "pr": 102}, {"type": "MERGED", "pr": 103}])

    def test_an_all_green_batch_is_one_combined_run(self):
        got = mp.run_queue([101, 102, 103], red())
        self.assertEqual((self.kinds(got), got["runs"]), (["MERGED"] * 3, 1))

    def test_a_batch_of_one_behaves_as_a_single_pr(self):
        self.assertEqual(mp.run_queue([101], red()), {"events": [{"type": "MERGED", "pr": 101}], "runs": 1})
        self.assertEqual(mp.run_queue([101], red(101)), {"events": [{"type": "MERGE_FAILED", "pr": 101}], "runs": 1})

    def test_every_pr_gets_exactly_one_event_even_when_all_are_red(self):
        got = mp.run_queue([1, 2, 3, 4, 5], red(1, 2, 3, 4, 5))
        self.assertEqual((self.kinds(got), [e["pr"] for e in got["events"]]), (["MERGE_FAILED"] * 5, [1, 2, 3, 4, 5]))

    def test_an_empty_queue_is_no_events_and_a_double_entry_is_refused(self):
        self.assertEqual(mp.run_queue([], red()), {"events": [], "runs": 0})
        with self.assertRaises(ValueError):
            mp.run_queue([1, 1], red())

    def test_the_events_are_engine_rows_from_stage_4(self):
        rows = {r["event"]: r for r in RULES["rows"] if "4" in r["from"]}
        self.assertEqual(rows["MERGED"]["to"], "5")
        self.assertEqual(rows["MERGE_FAILED"]["to"], "4R")


if __name__ == "__main__":
    unittest.main()
