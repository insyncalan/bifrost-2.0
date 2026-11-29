"""W1-3: the 7 pins ruled for the cutover steps (old P11-06 row count, P11-07 rebuild) as tests on bifrost.cutover and ledger.recompute. No product code is added.
Old pin -> here: (1) 3 imported gives 3 rows: test_a_list_of_3_gives_3_events_3_rows_and_the_count_check_passes; (2),(3) ledger/list counts differ, both numbers named, both ways, and (5) a list without
the planned count is refused with no ledger: test_a_wrong_expect_names_both_numbers_in_both_directions_and_makes_no_ledger; (4) a refused row: exit 1 and both numbers (STAND-IN refusal);
(6) rebuild equals live after the import; (7) an unequal ledger fails the rebuild and the count is still right. The old `b5-check` command does not exist on main (ledger vs list is not compared there):
the count pins are written against --expect and the printed result."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from bifrost import cutover, db, ledger

ROWS = [{"ticket": str(1701 + i), "title": f"row {i}"} for i in range(3)]


def cli(rows, *args):
    with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()) as out:
        path = os.path.join(d, "rows.json")
        json.dump(rows, open(path, "w"))
        code = cutover.main([path, "--ts", "1000", *[a.replace("DB", os.path.join(d, "l.sqlite")) for a in args]])
        made = os.path.exists(os.path.join(d, "l.sqlite"))
    return code, made, out.getvalue()


def imported(rows):
    con = db.migrate(db.connect())
    return con, cutover.run(con, rows, 1000)


class RowCountEqualsList(unittest.TestCase):
    def test_a_list_of_3_gives_3_events_3_rows_and_the_count_check_passes(self):
        code, made, out = cli(ROWS, "--db", "DB", "--apply", "--expect", "3")
        self.assertEqual((code, made), (0, True), out)
        res = json.loads(out)
        self.assertEqual((res["rows"], res["created"], res["refused"]), (3, 3, []))
        con, res = imported(ROWS)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM ticket_state").fetchone()[0], len(ROWS))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], len(ROWS))

    def test_a_wrong_expect_names_both_numbers_in_both_directions_and_makes_no_ledger(self):
        for rows, expect in ((ROWS[:2], "3"), (ROWS, "2")):
            code, made, out = cli(rows, "--db", "DB", "--apply", "--expect", expect)
            self.assertEqual((code, made), (2, False), out)
            self.assertEqual(json.loads(out)["problems"], [f"the list has {len(rows)} rows, --expect says {expect}"])

    def test_one_row_not_accepted_gives_exit_1_and_both_numbers(self):
        """STAND-IN: ledger.submit refuses the ticket 1702 (no known real trigger for a well formed row); the rest is the real command."""
        real = ledger.submit

        def submit(con, env, ts=None):
            if env["ticket"] == "1702":
                return {"status": "rejected", "reason": "stand-in refusal"}
            return real(con, env, ts)
        with mock.patch.object(ledger, "submit", submit):
            code, made, out = cli(ROWS, "--db", "DB", "--apply", "--expect", "3")
        res = json.loads(out)
        self.assertEqual((code, made), (1, True), out)
        self.assertEqual((res["rows"], res["created"], res["refused"]), (3, 2, [["1702", "stand-in refusal"]]))


class RebuildEqualsLive(unittest.TestCase):
    def test_after_the_import_the_rebuild_equals_live(self):
        con, _ = imported(ROWS)
        self.assertEqual(ledger.recompute(con), [])

    def test_an_unequal_ledger_fails_the_rebuild_and_the_count_is_still_right(self):
        con, _ = imported(ROWS)
        con.execute("UPDATE ticket_state SET stage = 3 WHERE ticket = ?", ("1702",))
        con.commit()
        diff = ledger.recompute(con)
        self.assertEqual(len(diff), 1, diff)
        self.assertTrue(diff[0].startswith("1702: columns"), diff)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM ticket_state").fetchone()[0], len(ROWS))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], len(ROWS))


if __name__ == "__main__":
    unittest.main()
