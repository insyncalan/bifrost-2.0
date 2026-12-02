"""Row 1979: the AP8 compare collapses two moves of one row written in the same second, and read_events orders same-second events by the revision as a NUMBER.
Pure engine tests over fake moves and a fake store; nothing here reads or writes the live KV or the live log. No test is skipped."""
import glob
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import stage_events as se  # noqa: E402

T0 = 1_800_000_000


def mv(row, to, t=T0, frm=0):
    return {"t": t, "hm": "00:00", "dt": "x", "row": row, "title": "", "release": None, "from": frm, "to": to, "basis": "b", "pr": None}


def read(path):
    with open(path) as f:
        return f.read()


class Store:
    def __init__(self, evs):
        self.msgs = [("s", json.dumps(e).encode()) for e in evs]

    def read_all(self):
        return list(self.msgs)


def ev(ticket, rev, to=1, ts=T0):
    return {"ticket": ticket, "from": 0, "to": to, "ts": ts, "actor": "a", "role": None, "basis": "ledger write rev %d" % rev, "pr": None, "source_rev": rev}


class SameSecond(unittest.TestCase):
    def test_a_same_second_earlier_move_is_collapsed(self):
        one = se.compare([mv(1955, 2)], [mv(1955, 1), mv(1955, 2)])
        self.assertEqual((one["collapsed"], one["only_log"], one["only_old"], one["matched"]), ([("1955", 1, T0)], [], [], 1))
        rows = (1955, 1956, 1791)
        log = [m for r in rows for m in (mv(r, 1), mv(r, 2))]      # revs 90214/90215 style: to 1 then to 2, one second
        r = se.compare([mv(x, 2) for x in rows], log)
        self.assertEqual((len(r["collapsed"]), r["only_log"], r["only_old"], r["matched"]), (3, [], [], 3))
        self.assertEqual(sorted(r["collapsed"]), sorted((str(x), 1, T0) for x in rows))
        mixed = [mv(1955, 1), mv(1956, 1), mv(1791, 1), mv(1955, 2), mv(1956, 2), mv(1791, 2)]      # other rows between the two moves of a row
        r2 = se.compare([mv(x, 2) for x in rows], mixed)
        self.assertEqual((len(r2["collapsed"]), r2["only_log"], r2["matched"]), (3, [], 3))

    def test_same_second_events_are_ordered_by_rev_as_a_number(self):
        evs, why = se.read_events(Store([ev("1955", 100000, to=2), ev("1955", 99999, to=1)]))
        self.assertIsNone(why)
        self.assertEqual([e["source_rev"] for e in evs], [99999, 100000])
        evs, why = se.read_events(Store([ev("1955", 9, to=2), ev("1955", 10, to=1), ev("1954", 100000, to=1)]))
        self.assertEqual([(e["ticket"], e["source_rev"]) for e in evs], [("1954", 100000), ("1955", 9), ("1955", 10)])

    def test_a_same_to_and_an_unmatched_later_move_stay_only_log(self):
        dup = se.compare([mv(7, 2)], [mv(7, 2), mv(7, 2)])      # a duplicate is a difference
        self.assertEqual((dup["only_log"], dup["collapsed"], dup["matched"]), ([("7", 2, T0)], [], 1))
        un = se.compare([], [mv(8, 1), mv(8, 2)])      # the later move has no feed move: the earlier one is not collapsed by it
        self.assertEqual((un["collapsed"], sorted(un["only_log"])), ([], [("8", 1, T0), ("8", 2, T0)]))
        rev = se.compare([mv(9, 2)], [mv(9, 2), mv(9, 1)])      # the matched move is EARLIER in the list: the later-listed one is not collapsed
        self.assertEqual((rev["collapsed"], rev["only_log"]), ([], [("9", 1, T0)]))

    def test_honesty_check_passes_on_the_branch(self):
        """No skip or expected failure in this file or in any stage_events test, and the existing test files are all still there."""
        files = [p for p in glob.glob(os.path.join(HERE, "test_*.py")) if "stage_events" in read(p) or p == os.path.abspath(__file__)]
        self.assertIn(os.path.join(HERE, "test_stage_events.py"), files)
        for p in files:
            body = "\n".join(l for l in read(p).splitlines() if not l.lstrip().startswith("#"))
            self.assertIsNone(re.search(r"@unittest\.(skip|expectedFailure)|\bskipTest\(|\bxfail\b", body), p)
        for name in ("test_stage_events.py", "test_stage_events_store.py", "test_stage_events_import.py", "test_stage_events_cleanup.py"):
            self.assertTrue(os.path.exists(os.path.join(HERE, name)), name)


if __name__ == "__main__":
    unittest.main()
