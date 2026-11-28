"""P9b drift: a ledger row with nothing to put on the board (no board text for its stage, no release) and no card on the board is skipped.
Before the fix it fell through to `card.get` and raised AttributeError, so the hourly job gave a traceback instead of a drift line.
Run: cd engine && python3 -m unittest tests.test_p9b_none_card"""
import unittest

from bifrost import drift

T0 = 1_795_000_000


class NoneCard(unittest.TestCase):
    def test_1_nothing_wanted_and_no_card_is_no_diff_no_order_no_log(self):
        for stage in ("9", "none"):      # a stage with no board text
            got = drift.board_vs_ledger({}, {"1712": {"stage": stage, "release": None, "seq": 1}}, T0)
            self.assertEqual((got["checked"], got["diffs"], got["fixes"], got["alerts"], got["log"]), (True, [], [], [], []))

    def test_2_a_missing_card_with_a_release_only_is_still_ordered_and_logged(self):
        got = drift.board_vs_ledger({}, {"1712": {"stage": "9", "release": "1.4", "seq": 1}}, T0)
        self.assertEqual([(f["field"], f["value"]) for f in got["fixes"]], [("release", "v1.4")])
        self.assertEqual([l["kind"] for l in got["log"]], ["not_on_board"])

    def test_3_the_other_tickets_are_still_checked_after_the_skipped_one(self):
        ledger = {"1": {"stage": "9", "release": None, "seq": 1}, "2": {"stage": "2", "release": None, "seq": 2}}
        got = drift.board_vs_ledger({"2": {"status": "1 Ready for Build", "release": None}}, ledger, T0)
        self.assertEqual([(f["ticket"], f["value"]) for f in got["fixes"]], [("2", "2 Build")])


if __name__ == "__main__":
    unittest.main()
