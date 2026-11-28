"""P9b option A: a Keeper row that seed.plan skips for 'no real release' (backlog) is a KNOWN shadow gap with the reason BACKLOG_REASON, never a seed gap.
A row with a real release, or a row in work with release none (the seed takes it), that the shadow lacks stays unexplained. A closed row keeps the closed reason."""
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
BACKLOG = "not seeded: backlog (no real release)"
CLOSED = "Keeper row closed on GitHub, not in the shadow ledger"


def row(n, stage, release="none", state="open"):
    return {"row": n, "stage": stage, "release": release, "owner": "", "hold": "", "pr": None, "title": "t", "src": "release.json", "ts": 1, "gh": {"issue_state": state, "pr_state": None, "tag": None}}


class BacklogKnown(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def real(self, rows, age=60):
        p = os.path.join(self.dir.name, "k.json")
        json.dump({"at": T0, "names": ["a"] * 8, "stage0_name": "x", "rows": rows}, open(p, "w"))
        os.utime(p, (T0 - age, T0 - age))
        return p

    def test_1_release_none_stage_1_is_known(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 1)]), T0), {"1": BACKLOG})

    def test_2_blank_null_and_text_releases_are_known(self):
        rows = [row(1, 1, ""), row(2, 1, None), row(3, 1, "backlog"), row(4, 1, "  "), row(5, 0, "none")]
        self.assertEqual(hourly.keeper_known({}, self.real(rows), T0), {str(n): BACKLOG for n in range(1, 6)})

    def test_3_real_release_not_in_shadow_is_not_known(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 0, "1.4"), row(2, 3, "v1.4".lstrip("v"))]), T0), {})

    def test_4_in_work_release_none_is_a_seed_gap_not_known(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 3, "none")]), T0), {})

    def test_5_skipped_row_the_shadow_holds_is_not_known(self):
        self.assertEqual(hourly.keeper_known({"1": "3"}, self.real([row(1, 1), row(2, 1)]), T0), {"2": BACKLOG})

    def test_6_closed_and_backlog_keeps_the_closed_reason(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 8, "none", "closed"), row(2, 1, "none", "open")]), T0), {"1": CLOSED, "2": BACKLOG})

    def test_7_closed_real_release_row_is_still_closed_known(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 8, "1.4", "closed")]), T0), {"1": CLOSED})

    def test_8_unread_file_gives_nothing(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 1)], age=7201), T0), {})
        self.assertEqual(hourly.keeper_known({}, None, T0), {})

    def test_9_real_shape_fixture(self):
        p = os.path.join(self.dir.name, "real.json")
        shutil.copy(FIX, p)
        os.utime(p, (T0 - 60, T0 - 60))
        got = hourly.keeper_known({}, p, T0)
        self.assertEqual(len(got), 20)
        self.assertEqual(set(got.values()), {BACKLOG})

    def test_10_a_row_both_skipped_and_taken_under_one_number_is_not_known(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 1), row(1, 3, "1.4")]), T0), {})

    def test_10b_a_row_skipped_for_another_reason_is_not_backlog(self):
        self.assertEqual(hourly.keeper_known({}, self.real([row(1, 99, "none"), row(2, 1, "none")]), T0), {"2": BACKLOG})

    def lines(self, rows):
        d = self.dir.name
        argv = ["--ledger", d + "/l.db", "--drift-log", d + "/d.jsonl", "--shadow", d + "/s.jsonl", "--state", d + "/st.json", "--keeper-rows", self.real(rows)]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            hourly.main(argv, http=Http(), env={"BIFROST_GH_TOKEN": "x"}, now=lambda: T0)
        return {l["ticket"]: l for l in (json.loads(x) for x in open(d + "/d.jsonl")) if l.get("kind") == "shadow"}, buf.getvalue()

    def test_11_main_counts_explained_and_unexplained(self):
        got, out = self.lines([row(1, 1), row(2, 1, None), row(3, 1, "backlog"), row(4, 0, "1.4"), row(5, 3, "none")])
        for t in "123":
            self.assertTrue(got[t]["explained"], t)
            self.assertIn(BACKLOG, got[t]["reason"])
        for t in "45":
            self.assertFalse(got[t]["explained"], t)
        self.assertIn("shadow explained 3", out)
        self.assertIn("shadow unexplained 2", out)

    def test_12_main_shadow_held_skipped_row_is_unexplained(self):
        from bifrost import seed
        d = self.dir.name
        src = os.path.join(d, "seed.json")
        json.dump({"rows": [row(40, 3, "1.4")]}, open(src, "w"))
        with contextlib.redirect_stdout(io.StringIO()):
            seed.main([src, "--ledger", d + "/l.db", "--apply"], now=lambda: T0)
        got, out = self.lines([row(40, 1, "none"), row(41, 1, "none")])      # the shadow holds 40 at stage 3; Keeper says stage 1, backlog
        self.assertFalse(got["40"]["explained"])
        self.assertTrue(got["41"]["explained"])
        self.assertIn("shadow explained 1", out)
        self.assertIn("shadow unexplained 1", out)

    def test_13_main_closed_backlog_row_one_reason(self):
        got, _ = self.lines([row(50, 8, "none", "closed")])
        self.assertEqual(got["50"]["reason"].count("("), got["50"]["reason"].count(")"))
        self.assertIn(CLOSED, got["50"]["reason"])
        self.assertNotIn(BACKLOG, got["50"]["reason"])


if __name__ == "__main__":
    unittest.main()
