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
            return con.execute("SELECT count(*) FROM events").fetchone()[0]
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
        board = {"1001": {"status": "2 Build", "release": "1.3"}, "1002": {"status": "4 Reads", "release": "1.3"}, "1003": {"status": "2 Build", "release": None}}
        gw = dume.Gateway(self.db, now=lambda: 1, backup=False)
        try:
            res = drift.board_vs_ledger(board, drift_job.ledger_rows(gw), 3600)
        finally:
            gw.close()
        self.assertEqual([a["ticket"] for a in res["alerts"]], ["1003"])      # only the row the seed skipped is still "no ledger row"
        self.assertEqual([a["key"] for a in res["alerts"]], ["drift:1003:no-ledger-row"])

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
        ROWS[0] = dict(ROWS[0], title="one, renamed")
        self.addCleanup(lambda: ROWS.__setitem__(0, dict(ROWS[0], title="one")))
        self.write(dict(LIST_JSON, rows=ROWS))
        code, out = run([self.src, "--ledger", self.db, "--apply"])
        self.assertEqual(code, 0, out)
        self.assertGreater(self.events(), n)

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
