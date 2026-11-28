"""P9b seed step: bifrost/seed.py puts the old live ledger's rows (the output of `~/wo/ledger.py list --json`) into the shadow ledger file, so the drift job finds a ledger row for each board card.
Uses the real importer into a temp file; no network, no real ledger. Run: cd engine && python3 -m unittest tests.test_p9b_seed"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import drift, drift_job, dume, seed  # noqa: E402

ROWS = [{"row": 1001, "stage": 2, "release": "1.3", "owner": "cap", "hold": "", "pr": None, "title": "one", "src": "x", "ts": 1},
        {"row": 1002, "stage": 4, "release": "1.3", "owner": "stark", "hold": "", "pr": 11, "title": "two", "src": "x", "ts": 1},
        {"row": 1003, "stage": 2, "release": "", "owner": "cap", "hold": "", "pr": None, "title": "no release", "src": "x", "ts": 1}]
LIST_JSON = {"at": 1, "names": ["Not started"], "stage0_name": "Ticket review", "rows": ROWS}      # the shape of `ledger.py list --json`


def run(argv):
    out = io.StringIO()
    with redirect_stdout(out):
        code = seed.main(argv)
    return code, out.getvalue()


class Seed(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.src, self.db = os.path.join(self.d.name, "list.json"), os.path.join(self.d.name, "ledger.db")
        self.write(LIST_JSON)

    def write(self, data):
        with open(self.src, "w") as f:
            json.dump(data, f)

    def tickets(self):
        gw = dume.Gateway(self.db, now=lambda: 1, backup=False)
        try:
            return drift_job.ledger_rows(gw)
        finally:
            gw.close()

    def events(self):
        con = sqlite3.connect(self.db)
        try:
            return con.execute("SELECT count(*) FROM event_log").fetchone()[0]
        finally:
            con.close()

    def test_1_apply_puts_the_rows_with_a_real_release_into_the_ledger(self):
        code, out = run([self.src, "--ledger", self.db, "--apply"])
        self.assertEqual(code, 0, out)
        got = self.tickets()
        self.assertEqual(sorted(got), ["1001", "1002"])
        self.assertEqual(got["1002"]["release"], "1.3")
        self.assertIn("SKIPPED row 1003", out)                       # a row with no real release is listed, never dropped in silence

    def test_2_the_drift_check_finds_a_ledger_row_for_a_seeded_card_and_still_alerts_for_an_unseeded_one(self):
        run([self.src, "--ledger", self.db, "--apply"])
        board = {"1001": {"status": drift.STATUS["2"], "release": "1.3"}, "1002": {"status": drift.STATUS["4"], "release": "1.3"}, "1003": {"status": drift.STATUS["2"], "release": None}, "1004": {"status": drift.STATUS["2"], "release": "1.3"}}
        gw = dume.Gateway(self.db, now=lambda: 1, backup=False)
        try:
            res = drift.board_vs_ledger(board, drift_job.ledger_rows(gw), 3600)
        finally:
            gw.close()
        self.assertEqual((res["checked"], res["diffs"], res["fixes"]), (True, [], []))      # the seeded cards agree with the ledger: nothing to fix
        self.assertEqual([a["ticket"] for a in res["alerts"]], ["1004"])      # a card with a real release and no row still alerts; 1003 (no release, skipped by the seed) is silent
        self.assertEqual([a["key"] for a in res["alerts"]], ["drift:1004:no-ledger-row"])

    def test_3_a_dry_run_writes_nothing(self):
        code, out = run([self.src, "--ledger", self.db])
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(self.db))
        self.assertIn("Nothing written", out)

    def test_4_seeding_twice_adds_nothing_and_a_changed_row_adds_one_event(self):
        run([self.src, "--ledger", self.db, "--apply"])
        n = self.events()
        code, out = run([self.src, "--ledger", self.db, "--apply"])
        self.assertEqual((code, self.events()), (0, n), out)
        self.write(dict(LIST_JSON, rows=[dict(ROWS[0], stage=3)] + ROWS[1:]))                  # row 1001 moved on: ONE new event, the other rows nothing
        code, out = run([self.src, "--ledger", self.db, "--apply"])
        self.assertEqual((code, self.events()), (0, n + 1), out)
        self.assertEqual(self.tickets()["1001"]["stage"], "3")

    def test_4b_a_dry_run_on_an_existing_ledger_says_what_it_would_write_and_changes_nothing(self):
        run([self.src, "--ledger", self.db, "--apply"])
        n = self.events()
        self.write(dict(LIST_JSON, rows=[dict(ROWS[0], stage=3)] + ROWS[1:]))
        code, out = run([self.src, "--ledger", self.db])
        self.assertEqual((code, self.events()), (0, n), out)
        self.assertIn("1 would be written, 1 already there, 1 skipped", out)

    def test_4c_old_stage_numbers_become_the_new_ones(self):
        # 27-11 (Wanda M25208): the ledger's stages are 4 Ready to Merge, 5 Merged, 6 Released: old 5 and 6 -> 4 (green read or not), old 7 -> 5, old 8 -> 6
        rel = {"release": "1.3", "owner": "", "hold": "", "pr": None, "title": "t", "src": "x", "ts": 1}
        rows = [dict(rel, row=2001, stage=1), dict(rel, row=2002, stage=5), dict(rel, row=2003, stage=6, read_green_head=True), dict(rel, row=2004, stage=7), dict(rel, row=2005, stage=8)]
        self.write(rows)
        self.assertEqual(run([self.src, "--ledger", self.db, "--apply"])[0], 0)
        self.assertEqual({t: r["stage"] for t, r in self.tickets().items()}, {"2001": "1", "2002": "4", "2003": "4", "2004": "5", "2005": "6"})

    def test_a_release_with_no_dot_is_not_a_real_release(self):
        rows = [{"row": 2001, "stage": 2, "release": "1"}, {"row": 2002, "stage": 2, "release": "13"}, {"row": 2003, "stage": 2, "release": "1.3"}]
        todo, same, skipped = seed.plan(rows, {})
        self.assertEqual([t[0] for t in todo], ["2003"])
        self.assertEqual([s[0] for s in skipped], ["2001", "2002"])
        self.assertIn("release '1' is not a real release", skipped[0][1])

    def test_4d_an_event_the_gateway_refuses_is_listed_and_the_exit_is_1(self):
        out = io.StringIO()
        code = seed.main([self.src, "--ledger", self.db, "--apply"], out=lambda x: out.write(x + "\n"), now=lambda: 0)      # ts 0 is not a valid event time: every event is refused
        self.assertEqual(code, 1, out.getvalue())
        self.assertIn("REFUSED row 1001", out.getvalue())
        self.assertEqual(self.tickets(), {})

    def test_4e_the_documented_command_python_m_bifrost_seed_runs_and_says_so(self):
        import subprocess
        p = subprocess.run([sys.executable, "-m", "bifrost.seed", self.src, "--ledger", self.db], capture_output=True, text=True, cwd=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("DRY RUN 3 rows read", p.stdout)
        self.assertFalse(os.path.exists(self.db))
        p = subprocess.run([sys.executable, "-m", "bifrost.seed"], capture_output=True, text=True, cwd=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        self.assertEqual((p.returncode, "usage" in p.stdout), (2, True))

    def test_5_unreadable_input_exits_2_and_writes_nothing(self):
        for body in ("not json", json.dumps({"at": 1}), json.dumps({"rows": "x"})):
            with open(self.src, "w") as f:
                f.write(body)
            code, out = run([self.src, "--ledger", self.db, "--apply"])
            self.assertEqual(code, 2, out)
            self.assertIn("NOT CHECKED", out)
            self.assertFalse(os.path.exists(self.db))
        code, out = run([os.path.join(self.d.name, "missing.json"), "--ledger", self.db, "--apply"])
        self.assertEqual(code, 2, out)


if __name__ == "__main__":
    unittest.main()
