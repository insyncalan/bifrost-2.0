"""P9b seed, change of 27-11-2026 ~14:40 ("seed change yes"): a row IN WORK whose release is "none" is seeded into the shadow ledger too, and each seeded event is dated by the old
row's own time, so the sweep's clocks start where the row's did. For the shadow ledger only. Temp files only; no network, no real ledger.
Run: cd engine && python3 -m unittest tests.test_p9b_seed_in_work"""
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout

from bifrost import dume, seed

NOW = 1_795_772_000


def row(n, stage, release, ts=NOW - 90000, **more):
    return dict({"row": n, "stage": stage, "release": release, "owner": "", "hold": "", "pr": None, "title": "t", "src": "x", "ts": ts}, **more)


class RowsInWork(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.src, self.db = os.path.join(self.d.name, "list.json"), os.path.join(self.d.name, "ledger.db")

    def seed(self, rows, *more, now=NOW):
        with open(self.src, "w") as f:
            json.dump({"rows": rows}, f)
        out = io.StringIO()
        with redirect_stdout(out):
            code = seed.main([self.src, "--ledger", self.db, *more], now=lambda: now)
        return code, out.getvalue()

    def state(self):
        con = sqlite3.connect(self.db)
        try:
            return {t: (s, since, json.loads(st).get("release")) for t, s, since, st in con.execute("SELECT ticket, stage, since, state FROM ticket_state")}
        finally:
            con.close()

    def events(self):
        con = sqlite3.connect(self.db)
        try:
            return [(t, k, ts, json.loads(b).get("release")) for t, k, ts, b in con.execute("SELECT ticket, kind, ts, body FROM event_log ORDER BY ticket, seq")]
        finally:
            con.close()

    def test_a_row_in_work_with_release_none_is_seeded_at_its_new_stage_with_no_release(self):
        rows = [row(n, st, "none") for n, st in ((1502, 2), (1503, 3), (1504, 4), (1505, 5), (1506, 6))]
        code, out = self.seed(rows, "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual({t: (s, rel) for t, (s, _, rel) in self.state().items()}, {"1502": (2, None), "1503": (3, None), "1504": (4, None), "1505": (4, None), "1506": (4, None)})
        self.assertIn("5 written", out)
        self.assertNotIn("SKIPPED", out)

    def test_a_row_not_in_work_with_release_none_is_still_skipped_and_listed(self):
        rows = [row(1500, 0, "none"), row(1501, 1, "none"), row(1507, 7, "none"), row(1508, 8, "none"), row(1509, 3, ""), row(1510, 3, None), row(1511, 3, "backlog"), row(1512, 3, " None ")]
        code, out = self.seed(rows, "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.state()), ["1512"])                       # "none" in any case, spaces around it: the old ledger's word for no release
        for n in (1500, 1501, 1507, 1508, 1509, 1510, 1511):
            self.assertIn("SKIPPED row %d" % n, out)

    def test_each_seeded_event_is_dated_by_the_old_rows_time_and_the_clock_starts_there(self):
        code, out = self.seed([row(1543, 3, "none", ts=NOW - 200000), row(1046, 3, "1.4", ts=NOW - 5000)], "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.events(), [("1046", "SEEDED_FROM_OLD_LEDGER", NOW - 5000, "1.4"), ("1543", "SEEDED_FROM_OLD_LEDGER", NOW - 200000, None)])
        self.assertEqual(self.state(), {"1046": (3, NOW - 5000, "1.4"), "1543": (3, NOW - 200000, None)})

    def test_a_row_time_that_is_no_time_or_is_ahead_of_now_is_dated_now_and_said(self):
        rows = [row(1601, 3, "none", ts=None), row(1602, 3, "none", ts=0), row(1603, 3, "none", ts=NOW + 1), row(1604, 3, "none", ts="1795000000"), row(1605, 3, "none", ts=True), row(1606, 3, "none", ts=1.5)]
        code, out = self.seed(rows, "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual([ts for _, _, ts, _ in self.events()], [NOW] * 6)
        self.assertIn("6 dated now", out)
        self.assertIn("1601", out[out.index("dated now"):])

    def test_seeding_again_adds_nothing_and_a_row_that_moved_adds_one_event_at_its_new_time(self):
        self.seed([row(1543, 3, "none", ts=NOW - 200000)], "--apply")
        code, out = self.seed([row(1543, 3, "none", ts=NOW - 200000)], "--apply", now=NOW + 3600)
        self.assertEqual((code, len(self.events())), (0, 1), out)
        self.assertIn("1 already there", out)
        code, out = self.seed([row(1543, 4, "none", ts=NOW + 1800)], "--apply", now=NOW + 3600)
        self.assertEqual((code, self.state()["1543"][:2], len(self.events())), (0, (4, NOW + 1800), 2), out)

    def test_a_row_back_at_a_stage_it_had_with_the_same_time_is_written_again_not_counted_and_lost(self):
        a, b = NOW - 9000, NOW - 5000
        for r in (row(1543, 3, "1.4", ts=a), row(1543, 4, "1.4", ts=b), row(1543, 3, "1.4", ts=a)):
            code, out = self.seed([r], "--apply")
            self.assertEqual(code, 0, out)
            self.assertIn("1 written", out)
        self.assertEqual((self.state()["1543"], len(self.events())), ((3, a, "1.4"), 3))
        code, out = self.seed([row(1543, 3, "1.4", ts=a)], "--apply")
        self.assertIn("0 written, 1 already there", out)

    def test_a_row_in_work_that_lost_its_release_keeps_no_old_release_and_is_then_already_there(self):
        self.seed([row(1543, 3, "1.4")], "--apply")
        code, out = self.seed([row(1543, 3, "none")], "--apply")
        self.assertEqual((code, self.state()["1543"][2], len(self.events())), (0, None, 2), out)
        code, out = self.seed([row(1543, 3, "none")], "--apply")
        self.assertIn("0 written, 1 already there", out)
        self.assertEqual(len(self.events()), 2)
        self.seed([row(1543, 3, "1.4")], "--apply")
        self.assertEqual((self.state()["1543"][2], len(self.events())), ("1.4", 3))

    def test_a_row_number_twice_in_one_file_takes_the_first_and_lists_the_second(self):
        code, out = self.seed([row(1543, 3, "none", ts=NOW - 50), row(1543, 3, "none", ts=NOW - 40)], "--apply")
        self.assertEqual((code, self.events()), (0, [("1543", "SEEDED_FROM_OLD_LEDGER", NOW - 50, None)]), out)
        self.assertIn("SKIPPED row 1543: the row number is in the file a second time", out)

    def test_a_refused_row_is_not_counted_as_written_nor_named_as_dated_now(self):
        code, out = self.seed([row(1601, 3.0, "1.4", ts=None), row(1602, 3, "none", ts=None)], "--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("1 written", out)
        self.assertIn("1 dated now (the row's time is no usable time): 1602", out)
        self.assertIn("REFUSED row 1601", out)

    def test_a_dry_run_counts_the_rows_in_work_and_writes_nothing(self):
        code, out = self.seed([row(1543, 3, "none"), row(1500, 0, "none")])
        self.assertEqual((code, os.path.exists(self.db)), (0, False), out)
        self.assertIn("1 would be written", out)
        self.assertIn("1 skipped", out)


if __name__ == "__main__":
    unittest.main()
