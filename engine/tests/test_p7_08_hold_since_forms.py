"""P7-08: rework.alerts() with a hold row whose hold_since is not a readable time. Direct calls (no tick), so each form of "unreadable" is pinned on its own:
the key missing, the value None, a text that is not a time, a time with no zone offset. Each gives one HOLD_TIME_NOT_CHECKED for that ticket and the other rows are still alerted.
LIMITS: unit calls on plain rows; what the ledger really writes into hold_since is not read here."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bifrost import rework  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
OLD = (NOW - timedelta(hours=25)).isoformat()
GOOD = {"ticket": "12", "work": "hold", "hold_since": OLD}


def kinds(rows):
    return [(a["event"], a["ticket"]) for a in rework.alerts(rows, NOW) if "ticket" in a]


class HoldSinceForms(unittest.TestCase):
    def check(self, bad):
        got = kinds([dict(ticket="11", work="hold", **bad), GOOD])
        self.assertEqual(got, [("HOLD_TIME_NOT_CHECKED", "11"), ("DECISION_WAITING_24H", "12")])

    def test_1_the_key_is_missing(self):
        self.check({})

    def test_2_the_value_is_none(self):
        self.check({"hold_since": None})

    def test_3_the_text_is_not_a_time(self):
        self.check({"hold_since": "None"})

    def test_4_a_time_with_no_zone_offset(self):
        self.check({"hold_since": "2026-11-27T10:00:00"})

    def test_5_a_readable_old_hold_is_alerted_and_a_fresh_one_is_not(self):
        fresh = {"ticket": "13", "work": "hold", "hold_since": (NOW - timedelta(hours=1)).isoformat()}
        self.assertEqual(kinds([GOOD, fresh]), [("DECISION_WAITING_24H", "12")])

    def test_6_a_row_that_is_not_a_hold_needs_no_hold_since(self):
        self.assertEqual(kinds([{"ticket": "14", "work": "build"}, GOOD]), [("DECISION_WAITING_24H", "12")])


if __name__ == "__main__":
    unittest.main()
