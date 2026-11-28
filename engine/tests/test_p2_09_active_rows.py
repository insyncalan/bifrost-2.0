"""P2-09 pin: every transition row whose effect.work is 'active' gives work 'active' through decide.
Pins today's rules/transitions.json; no decider change.
Run: cd engine && python3 -m unittest tests.test_p2_09_active_rows"""
import json
import unittest

from bifrost import decider

RULES = json.loads((decider.ROOT / "rules" / "transitions.json").read_text())


ACTIVE_IDS = ["T24", "T25", "T36", "T39"]


def active_rows():
    return [r for r in RULES["rows"] if (r.get("effect") or {}).get("work") == "active"]


def rows_named(ids):
    return [r for r in RULES["rows"] if r["id"] in ids]


class ActiveRows(unittest.TestCase):
    def test_there_are_active_rows(self):
        self.assertEqual([r["id"] for r in active_rows()], ACTIVE_IDS)

    def test_decide_on_each_active_row_gives_work_active_from_hold(self):
        for row in rows_named(ACTIVE_IDS):
            when = row.get("when") or {}
            event = {"type": row["event"]}
            for key, val in when.items():
                event[key] = val[0] if isinstance(val, list) else val
            with self.subTest(row=row["id"], event=row["event"]):
                before = {"state": row["from"][0], "work": row["ctx"]["work"], "done_check_failed": False}
                got = decider.decide(before, event)
                self.assertTrue(got["ok"], got)
                self.assertEqual(got["row"], row["id"])
                self.assertEqual(got["effects"]["work"], "active")
                self.assertEqual(got["state"]["work"], "active")
