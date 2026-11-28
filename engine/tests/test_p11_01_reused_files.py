"""P11-01 box: "Reused: importer.py (changes: TICKET_CREATED only, no old-stage mapping, legacy code deleted)".
These pins hold on main AND after the held PR 8 lands. What the row asks and main does NOT yet do (the importer writes CREATED + MIGRATED + evidence events and maps the old stage
through stage_now; its legacy code is not deleted) is NOT pinned here: a pin of it would fail or would freeze the old code. It is recorded in done.json item P11-01 as NOT CHECKED / not yet true."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
from bifrost import github_lines, importer  # noqa: E402

CREATED_KINDS = ("CREATED", "TICKET_CREATED")        # main writes CREATED; the row wants TICKET_CREATED: both are the first event of a ticket


def import_copy(rows):
    d = tempfile.mkdtemp()
    src, dbf = os.path.join(d, "rows.json"), os.path.join(d, "new.db")
    Path(src).write_text(json.dumps(rows))
    lines = []
    code = importer.main([src, "--db", dbf, "--apply"], out=lines.append)
    con = sqlite3.connect(dbf)
    con.row_factory = sqlite3.Row
    return code, con


class P1101ReusedImporter(unittest.TestCase):
    def test_the_reused_file_is_there_with_its_three_entry_points(self):
        self.assertTrue((ENGINE / "bifrost" / "importer.py").is_file())
        for name in ("import_rows", "load_rows", "main"):
            self.assertTrue(callable(getattr(importer, name, None)), name)

    def test_ticket_created_is_the_machine_event_that_starts_a_ticket_at_stage_0(self):
        diagram = (ENGINE / "xstate" / "diagram.mjs").read_text()
        self.assertIn('[*] --> S0: TICKET_CREATED', diagram)
        self.assertEqual(github_lines.MOVES["TICKET_CREATED"], "TICKET_CREATED")

    def test_an_imported_row_at_old_stage_0_is_one_created_event_then_the_import_event_and_sits_at_stage_0(self):
        code, con = import_copy([{"row": 5001, "stage": 0, "title": "a", "owner": "x", "release": "1.3.5"}])
        self.assertEqual(code, 0)
        kinds = [json.loads(r["event"])["kind"] for r in con.execute("SELECT event FROM events WHERE ticket='5001' ORDER BY seq")]
        self.assertIn(kinds[0], CREATED_KINDS)
        self.assertEqual(sum(k in CREATED_KINDS for k in kinds), 1)
        self.assertEqual(con.execute("SELECT stage FROM tickets WHERE ticket='5001'").fetchone()["stage"], 0)


if __name__ == "__main__":
    unittest.main()
