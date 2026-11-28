"""P11-12 and P11-14: a ledger whose path holds ?, # or % is opened by every place that builds a sqlite file: URI (bifrost.common.ro_uri is the one helper),
and `cutover_day.py --help` names B6 and b6-count-check. Run: cd engine/tests && python3 -m unittest test_p11_uri_path_escape"""
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))

ODD = "odd?dir#100%25x"


class UriPathEscape(unittest.TestCase):
    def setUp(self):
        from bifrost import dume
        self.tmp = tempfile.TemporaryDirectory(prefix="p11uri-")
        self.addCleanup(self.tmp.cleanup)
        folder = Path(self.tmp.name) / ODD
        folder.mkdir()
        self.ledger = folder / "ledger.db"
        gw = dume.Gateway(str(self.ledger), now=lambda: 1795000001)
        try:
            got = gw.append({"ticket": "7", "seq": 1, "source": "engine", "source_id": "t-7", "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                             "actor": "dume-bot", "role": "Engine", "ts": 1795000001})
            self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def test_the_helper_escapes_the_path_and_the_file_opens(self):
        from bifrost.common import ro_uri
        uri = ro_uri(str(self.ledger))
        self.assertTrue(uri.startswith("file:/"), uri)
        self.assertNotIn("?", uri)
        self.assertNotIn("#", uri)
        self.assertIn("/odd%3Fdir%23100%2525x/", uri)
        con = sqlite3.connect(uri + "?mode=ro", uri=True)
        try:
            self.assertEqual(con.execute("SELECT count(*) FROM ticket_state").fetchone()[0], 1)
        finally:
            con.close()

    def test_ledger_check_opens_it(self):
        from bifrost import ledger_check
        con, why = ledger_check._open_ro(str(self.ledger))
        self.assertIsNone(why)
        con.close()

    def test_cutover_taken_opens_it(self):
        from bifrost import cutover
        env = {"ticket": "7"}
        self.assertEqual(cutover._taken(str(self.ledger), [env]), [("7", "the ticket has events in the ledger that are not the cutover's")])

    def test_seed_held_opens_it(self):
        from bifrost import seed
        self.assertEqual(list(seed.held(str(self.ledger))), ["7"])

    def test_cutover_day_row_count_opens_it(self):
        import cutover_day
        self.assertEqual(cutover_day._row_count(str(self.ledger)), 1)

    def test_cutover_day_b6_count_check_opens_it(self):
        import cutover_day
        panel = Path(self.tmp.name) / "panel.json"
        panel.write_text(json.dumps({"tickets": {"7": {}}}))
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cutover_day.main(["b6-count-check", str(self.ledger), "--panel", str(panel)])
        self.assertEqual((code, out.getvalue().strip()), (0, "OK panel: shows 1, dume 1"))

    def test_help_names_b6_and_the_command(self):
        import cutover_day
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            cutover_day.main(["--help"])
        self.assertIn("B6", out.getvalue())
        self.assertIn("b6-count-check", out.getvalue())


if __name__ == "__main__":
    unittest.main()
