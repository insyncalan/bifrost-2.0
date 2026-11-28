"""W9-2d: the shadow compares the Keeper's board writes BY TICKET when the Keeper side carries no value (value None); a write that has a value is still compared by value.
The engine's would-be write for a ticket the Keeper wrote without a value is reduced to the ticket: it matches. A ticket write the Keeper made that the engine would not make, and the other way round, are differences.
Run: cd engine && python3 -m unittest discover -s tests -t tests -p test_w9_2d_writes_by_ticket.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import shadow  # noqa: E402

T = {"8": {"stage": "4 Ready to Merge", "release": None}}


def side(writes):
    return {"tickets": T, "events": [], "writes": writes}


def w(ticket, value, field="status"):
    return {"ticket": ticket, "field": field, "value": value}


def diffs(engine_writes, keeper_writes, explained=None):
    r = shadow.compare_day("2026-11-30", side(engine_writes), side(keeper_writes), explained)
    return r["status"], [(d["kind"], d["key"], d["engine"], d["keeper"]) for d in r["diffs"]]


class WritesByTicket(unittest.TestCase):
    def test_a_keeper_write_with_no_value_matches_the_engines_would_be_write_of_that_ticket(self):
        self.assertEqual(diffs([w("8", "4 Ready to Merge")], [w("8", None)]), ("clean", []))

    def test_a_keeper_write_with_no_value_and_no_engine_write_for_that_ticket_is_a_difference(self):
        status, d = diffs([], [w("8", None)])
        self.assertEqual((status, [(k, e, kp) for k, _, e, kp in d]), ("unexplained", [("write", False, True)]))
        self.assertIn("8/status", d[0][1])

    def test_an_engine_write_the_keeper_did_not_make_is_still_a_difference(self):
        status, d = diffs([w("8", "4 Ready to Merge")], [])
        self.assertEqual((status, [(k, e, kp) for k, _, e, kp in d]), ("unexplained", [("write", True, False)]))

    def test_a_keeper_write_of_another_ticket_does_not_match(self):
        status, d = diffs([w("8", "4 Ready to Merge")], [w("9", None)])
        self.assertEqual((status, sorted((e, kp) for _, _, e, kp in d)), ("unexplained", [(False, True), (True, False)]))

    def test_the_field_counts_not_only_the_ticket(self):
        status, d = diffs([w("8", "1.2", field="release")], [w("8", None, field="status")])
        self.assertEqual((status, len(d)), ("unexplained", 2))

    def test_a_keeper_write_with_a_value_is_still_compared_by_value(self):
        self.assertEqual(diffs([w("8", "4 Ready to Merge")], [w("8", "4 Ready to Merge")]), ("clean", []))
        status, d = diffs([w("8", "4 Ready to Merge")], [w("8", "2 Build")])
        self.assertEqual((status, len(d)), ("unexplained", 2))

    def test_valued_and_no_value_writes_on_one_day_are_each_compared_their_own_way(self):
        self.assertEqual(diffs([w("8", "4 Ready to Merge"), w("9", "2 Build")], [w("8", None), w("9", "2 Build")]), ("clean", []))

    def test_a_listed_reason_explains_the_ticket_only_difference(self):
        status, d = diffs([], [w("8", None)])
        key = d[0][1]
        r = shadow.compare_day("2026-11-30", side([]), side([w("8", None)]), {("write", key): "ruled: the old Keeper writes this card on its own"})
        self.assertEqual((r["status"], r["diffs"][0]["explained"] is not None), ("clean", True))

    def test_a_side_with_writes_none_is_still_not_checked(self):
        r = shadow.compare_day("2026-11-30", side([]), {"tickets": T, "events": [], "writes": None})
        self.assertEqual((r["status"], r["diffs"]), ("not_checked", []))


if __name__ == "__main__":
    unittest.main()
