"""W9-3: the cutover. Active Sprint rows become TICKET_CREATED at Backlog (the 7 old-merged at stage 0 too); the whole list is checked first and a bad list writes nothing; a dry run writes nothing."""
import contextlib
import io
import json
import os
import tempfile
import unittest

from bifrost import cutover, db, ledger, seed_stage

ROWS = [{"ticket": str(1000 + i), "title": f"row {i}", "old_merged": i < 7} for i in range(12)]


def cli(rows, *args):
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
        path = os.path.join(d, "rows.json")
        json.dump(rows, open(path, "w"))
        code = cutover.main([path, "--ts", "1000", *[a.replace("DB", os.path.join(d, "l.sqlite")) for a in args]])
        made = os.path.exists(os.path.join(d, "l.sqlite"))
    return code, made, out.getvalue()


class Cutover(unittest.TestCase):
    def test_every_row_becomes_a_backlog_ticket_and_the_seven_old_merged_stay_at_stage_0(self):
        con = db.migrate(db.connect())
        out = cutover.run(con, ROWS, 1000)
        self.assertEqual((out["created"], out["old_merged"], out["stages"], out["refused"]), (12, 7, {0: 12}, []))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'TICKET_CREATED'").fetchone()[0], len(ROWS))

    def test_a_bad_list_is_refused_whole_and_nothing_is_written(self):
        for bad in (ROWS + ["x"], ROWS + [{"title": "no id"}], ROWS + [{"ticket": "  "}], ROWS + [dict(ROWS[0])], ROWS + [{"ticket": True}]):
            code, made, out = cli(bad, "--db", "DB", "--apply")
            self.assertEqual((code, made), (2, False), out)
        self.assertEqual(cli([], "--db", "DB", "--apply")[:2], (2, False))

    def test_expect_counts_the_rows_and_a_wrong_count_writes_nothing(self):
        self.assertEqual(cli(ROWS, "--db", "DB", "--apply", "--expect", "12")[:2], (0, True))
        self.assertEqual(cli(ROWS, "--db", "DB", "--apply", "--expect", "13")[:2], (2, False))

    def test_a_ticket_that_has_events_or_a_ledger_with_other_events_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path, rows = os.path.join(d, "l.sqlite"), os.path.join(d, "r.json")
            json.dump(ROWS, open(rows, "w"))
            con = db.migrate(db.connect(path))
            ledger.submit(con, {"ticket": "1003", "source": "gh", "source_id": "1", "event": {"type": "TICKET_CREATED"}, "actor": "login", "role": "Builder", "ts": 1}, writer="Builder")
            con.close()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000", "--apply"]), 2)
                self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000"]), 2)      # the dry run reads the file read-only and says the same
            self.assertEqual(db.connect(path).execute("SELECT COUNT(*) FROM event_log").fetchone()[0], 1)

    def test_the_dry_run_counts_and_writes_nothing_until_apply_and_a_second_apply_is_refused(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            rows, path = os.path.join(d, "rows.json"), os.path.join(d, "l.sqlite")
            json.dump(ROWS, open(rows, "w"))
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000"]), 0)
            self.assertFalse(os.path.exists(path))
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000", "--apply"]), 0)
            self.assertEqual(db.connect(path).execute("SELECT COUNT(*) FROM ticket_state").fetchone()[0], len(ROWS))
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "1000", "--apply"]), 2)
            self.assertEqual(db.connect(path).execute("SELECT COUNT(*) FROM event_log").fetchone()[0], len(ROWS))


def live_ledger(d):
    """A ledger with 3 cutover tickets and one seed-stage event on another ticket. -> (path, rows file path)."""
    path, rows = os.path.join(d, "l.sqlite"), os.path.join(d, "r.json")
    con = db.migrate(db.connect(path))
    cutover.run(con, ROWS[:3], 1000)
    o = ledger.submit(con, seed_stage._envelope("2000", "TICKET_CREATED", 0, "Backlog", 5), 5)
    assert o["status"] == "accepted", o
    con.close()
    return path, rows


def dump(path):
    return db.connect(path).execute("SELECT * FROM event_log ORDER BY 1").fetchall()


class CutoverAdd(unittest.TestCase):
    NEW = [{"ticket": str(3000 + i), "title": f"new {i}"} for i in range(4)]

    def test_add_puts_new_rows_into_a_ledger_with_other_events_and_leaves_old_events_alone(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            path, rows = live_ledger(d)
            json.dump(self.NEW, open(rows, "w"))
            before = dump(path)
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "2000", "--apply"]), 2)
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "2000", "--add", "--apply", "--expect", "4"]), 0)
            after = dump(path)
            self.assertEqual(after[:len(before)], before)
            self.assertEqual(len(after), len(before) + 4)
            st = dict(db.connect(path).execute("SELECT ticket, stage FROM ticket_state").fetchall())
            self.assertEqual([st[r["ticket"]] for r in self.NEW], [0, 0, 0, 0])

    def test_add_still_refuses_a_ticket_that_has_events_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            path, rows = live_ledger(d)
            before = dump(path)
            for old in ("1001", "2000"):
                json.dump(self.NEW + [{"ticket": old, "title": "again"}], open(rows, "w"))
                self.assertEqual(cutover.main([rows, "--db", path, "--ts", "2000", "--add", "--apply"]), 2)
                self.assertEqual(dump(path), before)

    def test_add_dry_run_writes_nothing_and_add_needs_db(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            path, rows = live_ledger(d)
            json.dump(self.NEW, open(rows, "w"))
            before = dump(path)
            self.assertEqual(cutover.main([rows, "--db", path, "--ts", "2000", "--add"]), 0)
            self.assertEqual(dump(path), before)
            with self.assertRaises(SystemExit):
                cutover.main([rows, "--ts", "2000", "--add"])


if __name__ == "__main__":
    unittest.main()
