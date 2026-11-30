"""The `stopped` optional row field ({at, reason, by}): pure reads on row dicts, no store."""
import unittest

from bifrost import kv_ledger


class Stopped(unittest.TestCase):
    OK = {"at": 1796066000, "reason": "waiting on a ruling", "by": "Jarvis"}

    def test_a_well_formed_stop_is_read(self):
        self.assertEqual(kv_ledger.stopped_of({"stage": 2, "stopped": self.OK}), self.OK)

    def test_no_field_or_no_row_is_not_stopped(self):
        self.assertIsNone(kv_ledger.stopped_of({"stage": 2}))
        self.assertIsNone(kv_ledger.stopped_of(None))

    def test_a_stop_with_a_missing_or_empty_part_is_not_a_stop(self):
        for bad in ({"at": 1, "by": "x"}, {"at": 1, "reason": "", "by": "x"}, {"at": None, "reason": "r", "by": "x"}, "yes", []):
            self.assertIsNone(kv_ledger.stopped_of({"stopped": bad}), bad)

    def test_stopped_rows_lists_the_stops_and_the_malformed_ones_apart(self):
        rows = {"12": {"stage": 2, "stopped": self.OK}, "9": {"stage": 2}, "5": {"stage": 2, "stopped": {"at": 1}}, "7": {"stage": 1, "stopped": self.OK}}
        stops, bad = kv_ledger.stopped_rows(rows)
        self.assertEqual(sorted(stops), ["12", "7"])
        self.assertEqual(bad, ["5"])

    def test_the_input_rows_are_not_changed(self):
        rows = {"1": {"stage": 2, "stopped": dict(self.OK)}}
        before = repr(rows)
        kv_ledger.stopped_rows(rows)
        self.assertEqual(repr(rows), before)


if __name__ == "__main__":
    unittest.main()
