"""P9b #203: the REAL Keeper rows file is a dict {"at", "names", "stage0_name", "rows": [...]} (fixture: 20 of 732 real rows, titles and owners redacted).
Rows the shadow ledger does not hold are EXPLAINED only when the row itself says why: gh.issue_state 'closed'. An open row of any source stays unexplained."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

from bifrost import hourly
from tests.test_p9b_hourly import T0, Http

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "keeper_rows_real_shape_27_11.json")
CLOSED_REASON = "Keeper row closed on GitHub, not in the shadow ledger"


def row(n, stage, state="open", src="release.json"):
    return {"row": n, "stage": stage, "release": "none", "owner": "", "hold": "", "pr": None, "title": "t", "src": src, "ts": 1, "gh": {"issue_state": state, "pr_state": None, "tag": None}}


class RealShape(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def file(self, obj, age=60):
        p = os.path.join(self.dir.name, "k.json")
        json.dump(obj, open(p, "w"))
        os.utime(p, (T0 - age, T0 - age))
        return p

    def real(self, rows, **kw):
        return self.file({"at": T0, "names": ["a"] * 8, "stage0_name": "Ticket review", "rows": rows}, **kw)

    def test_1_the_real_dict_file_is_read_not_not_checked(self):
        p = os.path.join(self.dir.name, "real.json")
        shutil.copy(FIX, p)
        os.utime(p, (T0 - 60, T0 - 60))
        got = hourly.read_keeper_rows(p, T0)
        self.assertEqual(len(got), 20)
        self.assertEqual(got["1"], "1")
        self.assertEqual(got["15"], "5")      # old 7 -> ledger 5
        self.assertEqual(got["46"], "0")

    def test_2_stage_map_over_0_to_8(self):
        got = hourly.read_keeper_rows(self.real([row(n, n) for n in range(9)]), T0)
        self.assertEqual(got, {"0": "0", "1": "1", "2": "2", "3": "3", "4": "4", "5": "4", "6": "4", "7": "5", "8": "6"})

    def test_3_old_rules_hold_for_the_dict_file(self):
        self.assertIsNone(hourly.read_keeper_rows(self.real([]), T0))
        self.assertIsNone(hourly.read_keeper_rows(self.real([{"row": 1}]), T0))
        self.assertIsNone(hourly.read_keeper_rows(self.real([row(1, 1)], age=-7201), T0))
        self.assertIsNone(hourly.read_keeper_rows(self.real([row(1, 1)], age=7201), T0))
        self.assertIsNotNone(hourly.read_keeper_rows(self.real([row(1, 1)], age=7200), T0))

    def test_3b_future_mtime_up_to_2h_is_read_beyond_is_unread(self):
        self.assertEqual(hourly.read_keeper_rows(self.real([row(1, 3)], age=-7200), T0), {"1": "3"})
        self.assertIsNone(hourly.read_keeper_rows(self.real([row(1, 3)], age=-7201), T0))
        self.assertEqual(hourly.read_keeper_closed(self.real([row(1, 3, "closed")], age=-7200), T0), {"1"})
        self.assertEqual(hourly.read_keeper_closed(self.real([row(1, 3, "closed")], age=-7201), T0), set())

    def test_4_closed_rows_are_named(self):
        rows = [row(1, 8, "closed"), row(2, 3, "open"), row(3, 3, None), row(4, 3, "CLOSED"), {"row": 5, "stage": 3}, row(6, None, "closed")]
        self.assertEqual(hourly.read_keeper_closed(self.real(rows), T0), {"1", "4"})
        self.assertEqual(hourly.read_keeper_closed(self.real(rows, age=7201), T0), set())
        self.assertEqual(hourly.read_keeper_closed(None, T0), set())

    def test_4b_a_closed_row_the_shadow_holds_is_not_known(self):
        p = self.real([row(1, 8, "closed"), row(2, 8, "closed")])
        self.assertEqual(hourly.keeper_known({"1": "3"}, p, T0), {"2": CLOSED_REASON})

    # whole run: the shadow ledger of the fake http holds no ticket the rows name
    def lines(self, rows):
        d = self.dir.name
        argv = ["--ledger", d + "/l.db", "--drift-log", d + "/d.jsonl", "--shadow", d + "/s.jsonl", "--state", d + "/st.json", "--keeper-rows", self.real(rows)]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "x"}, now=lambda: T0)
        return {l["ticket"]: l for l in (json.loads(x) for x in open(d + "/d.jsonl")) if l.get("kind") == "shadow"}, buf.getvalue()

    def test_5_closed_keeper_only_row_is_explained_with_the_rule_in_the_reason(self):
        got, out = self.lines([row(10, 8, "closed")])
        self.assertTrue(got["10"]["explained"])
        self.assertIn(CLOSED_REASON, got["10"]["reason"])
        self.assertIn("shadow explained 1", out)
        self.assertNotIn("shadow unexplained", out)

    def test_6_open_keeper_only_rows_stay_unexplained_whatever_the_source(self):
        got, out = self.lines([row(11, 3, "open"), row(12, 3, "open", src="PR 5 merged"), row(13, 3, None), row(14, 3, "open", src="oldledger")])
        for t in "11", "12", "13", "14":
            self.assertFalse(got[t]["explained"], t)
            self.assertEqual(got[t]["reason"].split(" (")[0], "unexplained")
        self.assertIn("shadow unexplained 4", out)

    def test_7_mixed_real_file_counts_only_the_open_ones(self):
        _, out = self.lines([row(20, 8, "closed"), row(21, 2, "open"), row(22, 8, "closed")])
        self.assertIn("shadow unexplained 1", out)

    def test_8_main_closed_row_the_shadow_also_holds_at_another_stage_is_unexplained(self):
        from bifrost import seed
        d = self.dir.name
        src = os.path.join(d, "seed.json")
        json.dump({"rows": [row(40, 3)]}, open(src, "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            seed.main([src, "--ledger", d + "/l.db", "--apply"], now=lambda: T0)
        got, out = self.lines([row(40, 8, "closed"), row(30, 8, "closed")])      # shadow holds 40 at stage 3, Keeper says released and closed
        self.assertFalse(got["40"]["explained"])
        self.assertTrue(got["30"]["explained"])
        self.assertIn("shadow unexplained 1", out)

    def test_9_closed_padded_id_matches_the_stripped_map(self):
        p = self.real([row(" 12 ", 8, "closed")])
        self.assertEqual(hourly.read_keeper_rows(p, T0), {"12": "6"})
        self.assertEqual(hourly.read_keeper_closed(p, T0), {"12"})
        self.assertEqual(hourly.keeper_known({"12": "3"}, p, T0), {})

    def test_10_null_id_row_is_skipped_everywhere(self):
        p = self.real([row(None, 8, "closed"), row(5, 8, "closed")])
        self.assertEqual(hourly.read_keeper_closed(p, T0), {"5"})
        self.assertEqual(hourly.read_keeper_rows(p, T0), {"5": "6"})
        self.assertNotIn("None", hourly.keeper_known({}, p, T0))


if __name__ == "__main__":
    unittest.main()
