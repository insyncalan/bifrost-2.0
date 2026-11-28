"""W9-3: the cutover. Active Sprint rows become TICKET_CREATED at Backlog; the 7 old-merged rows start at stage 0 too; a dry run writes nothing; a run twice changes nothing."""
import json
import os
import tempfile
import unittest

from bifrost import cutover, db

ROWS = [{"ticket": str(1000 + i), "title": f"row {i}", "old_merged": i < 7} for i in range(12)]


class Cutover(unittest.TestCase):
    def test_every_row_becomes_a_backlog_ticket_and_the_seven_old_merged_stay_at_stage_0(self):
        con = db.migrate(db.connect())
        out = cutover.run(con, ROWS, 1000)
        self.assertEqual((out["created"], out["old_merged"], out["stages"], out["refused"]), (12, 7, {0: 12}, []))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'TICKET_CREATED'").fetchone()[0], len(ROWS))

    def test_a_run_twice_changes_nothing(self):
        con = db.migrate(db.connect())
        cutover.run(con, ROWS, 1000)
        again = cutover.run(con, ROWS, 1000)
        self.assertEqual((again["created"], again["duplicate"], con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]), (0, 12, 12))
        other = cutover.run(con, ROWS, 2000)      # the same ids with another time is other content: refused, never a second event
        self.assertEqual((other["created"], len(other["refused"])), (0, 12))

    def test_a_row_with_no_ticket_is_refused_and_listed_and_the_rest_go_on(self):
        out = cutover.run(db.migrate(db.connect()), ROWS[:2] + [{"title": "no id"}] + ROWS[2:4], 1000)
        self.assertEqual((out["created"], len(out["refused"])), (4, 1))

    def test_the_dry_run_counts_and_the_real_ledger_is_not_touched_until_apply(self):
        with tempfile.TemporaryDirectory() as d:
            rows, path = os.path.join(d, "rows.json"), os.path.join(d, "l.sqlite")
            json.dump(ROWS, open(rows, "w"))
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000"]), 0)
            self.assertFalse(os.path.exists(path))
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000", "--apply"]), 0)
            self.assertEqual(db.connect(path).execute("SELECT COUNT(*) FROM ticket_state").fetchone()[0], len(ROWS))


if __name__ == "__main__":
    unittest.main()
