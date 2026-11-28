"""P11-06 (Done 1: the live import gives the same row count as the Active Sprint list) and P11-07 (Done 2: `rebuild` equals live), on a small Active Sprint list
in a temp folder, with the REAL import (bifrost.cutover) and the REAL checks (tools/cutover_day.py b5-check, Gateway.self_check). Nothing is mocked except where
a test says so. No source file is changed by this file.

Names: "live import" = bifrost.cutover.main(... --apply); "row count" = rows of ticket_state against the length of the list file (b5-check row count) and
`in_ledger` against `rows` (cutover); "rebuild equals live" = the line "rebuild equals live: yes|NO" of the cutover command and the b5-check `rebuild` line.
No new function name is invented: tests are written against the names that exist on main.
Unmutated run on main (loadgate -p 70, engine/): Ran 9 tests, FAILED (failures=2). 7 are green pins, 2 are red:
test_a_ticket_state_that_differs_from_the_events_fails_the_command_and_names_only_that_ticket and test_a_missing_and_a_changed_row_are_both_named.
The two red tests ask the cutover command to name the differing tickets (a ticket number of each differing row appears in its output).
SOURCE of "names the ticket": none. ASSUMED: not in the plan row; chosen so the operator can see which ticket differs.
Read and found no text that says the output must name a ticket: docs/implementation-plan.md:339 ("P11-07 Done 2: `rebuild` equals live"),
docs/plan-boxes-p11/done.json P11-07 ("what": same row count, same state row for every ticket, same event count and checksum; the original is not written),
docs/p11-cutover/steps.md:28 (B5: "`dume rebuild` exit 0"), docs/p11-live-steps/runbook.md:21 (B5: "rebuild ... exit 0"; four lines: row count, rebuild, selfcheck, verify-backup)."""
import io
import json
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))
T0 = 1795000000
ROWS = [{"row": 1701, "title": "Help panel"}, {"row": 1702, "title": "Peek chips"}, {"row": 1703, "title": "Menu icons"}]


class Base(unittest.TestCase):
    def setUp(self):
        import cutover_day
        from bifrost import cutover, dume
        self.cutover, self.dume, self.tool = cutover, dume, cutover_day
        self.tmp = tempfile.TemporaryDirectory(prefix="p11-0607-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()
        self.ledger = self.root / "src" / "ledger.db"
        self.work = self.root / "work"

    def put_list(self, rows, name="active-sprint.json"):
        p = self.root / name
        p.write_text(json.dumps(rows), encoding="utf-8")
        return p

    def apply(self, list_file):
        out = io.StringIO()
        code = self.cutover.main([str(self.ledger), str(list_file), "--apply", "--now", str(T0)], out=out)
        return code, out.getvalue()

    def b5(self, list_file):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.tool.main(["b5-check", str(self.ledger), "--count-file", str(list_file), "--work", str(self.work), "--run"])
        return code, [l for l in out.getvalue().splitlines() if l.split(" ", 1)[0] in ("OK", "FAIL", "NOT")]

    def tamper(self, sql, *args):
        con = sqlite3.connect(self.ledger)
        try:
            con.execute(sql, args)
            con.commit()
        finally:
            con.close()


class TestRowCountEqualsList(Base):
    def test_a_list_of_3_imported_gives_3_in_the_ledger_and_b5_check_row_count_is_ok(self):
        lst = self.put_list(ROWS)
        code, text = self.apply(lst)
        self.assertEqual((code, text.splitlines()[0].startswith("3 rows in the list, 3 in the ledger (3 created, 0 there before)")), (0, True), text)
        code, lines = self.b5(lst)
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[0], "OK row count: the ledger holds 3 row(s), the list 3")

    def test_a_ledger_imported_from_2_rows_against_a_list_of_3_is_fail_naming_2_and_3(self):
        self.assertEqual(self.apply(self.put_list(ROWS[:2], "short.json"))[0], 0)
        code, lines = self.b5(self.put_list(ROWS))
        self.assertEqual(code, 1, lines)
        self.assertEqual(lines[0], "FAIL row count: the ledger holds 2 row(s), the list 3")

    def test_a_ledger_imported_from_3_rows_against_a_list_of_2_is_fail_naming_3_and_2(self):
        self.assertEqual(self.apply(self.put_list(ROWS))[0], 0)
        code, lines = self.b5(self.put_list(ROWS[:2], "short.json"))
        self.assertEqual(code, 1, lines)
        self.assertEqual(lines[0], "FAIL row count: the ledger holds 3 row(s), the list 2")

    def test_the_command_exits_1_and_prints_both_numbers_when_one_row_is_not_accepted_by_dume(self):
        """STAND-IN: dume's append is made to refuse the row 1702 (a real refusal by dume has no known trigger for a well formed row); the rest is the real command."""
        orig = self.dume.Gateway.append

        def append(gw, env):
            if env["ticket"] == "1702":
                return {"status": "rejected", "reason": "stand-in refusal"}
            return orig(gw, env)
        self.dume.Gateway.append = append
        self.addCleanup(setattr, self.dume.Gateway, "append", orig)
        code, text = self.apply(self.put_list(ROWS))
        self.assertEqual(code, 1, text)
        self.assertEqual(text.splitlines(), ["refused: 1702: stand-in refusal",
                                             "3 rows in the list, 2 in the ledger (2 created, 0 there before); rebuild equals live: yes"])

    def test_a_list_that_does_not_have_the_planned_count_is_refused_and_no_ledger_is_made(self):
        out = io.StringIO()
        code = self.cutover.main([str(self.ledger), str(self.put_list(ROWS[:2])), "--apply", "--expect", "3"], out=out)
        self.assertEqual((code, out.getvalue(), self.ledger.exists()), (2, "cutover cannot be run: expected 3 rows, the list has 2\n", False))


class TestRebuildEqualsLive(Base):
    def test_after_the_import_the_command_says_yes_and_b5_check_rebuild_is_ok(self):
        lst = self.put_list(ROWS)
        code, text = self.apply(lst)
        self.assertEqual((code, text.splitlines()[-1].endswith("rebuild equals live: yes")), (0, True), text)
        code, lines = self.b5(lst)
        self.assertEqual((code, [l.split(" ")[0] + " " + l.split(" ")[1] for l in lines]), (0, ["OK row", "OK rebuild", "OK selfcheck", "OK verify-backup"]), lines)

    def test_a_ticket_state_that_differs_from_the_events_fails_the_command_and_names_only_that_ticket(self):
        lst = self.put_list(ROWS)
        self.assertEqual(self.apply(lst)[0], 0)
        self.tamper("UPDATE ticket_state SET stage = 3 WHERE ticket = ?", "1702")
        code, text = self.apply(lst)                                                             # a second run adds nothing and judges the ledger again
        self.assertEqual(code, 1, text)
        self.assertIn("rebuild equals live: NO", text)
        self.assertEqual(sorted(set(re.findall(r"\b17\d\d\b", text))), ["1702"], text)

    def test_a_missing_and_a_changed_row_are_both_named(self):
        lst = self.put_list(ROWS)
        self.assertEqual(self.apply(lst)[0], 0)
        self.tamper("DELETE FROM ticket_state WHERE ticket = ?", "1701")
        self.tamper("UPDATE ticket_state SET stage = 2 WHERE ticket = ?", "1703")
        code, text = self.apply(lst)
        self.assertEqual(code, 1, text)
        self.assertEqual(sorted(set(re.findall(r"\b17\d\d\b", text))), ["1701", "1703"], text)

    def test_b5_check_rebuild_is_fail_on_an_unequal_ledger_and_the_count_is_still_ok(self):
        lst = self.put_list(ROWS)
        self.assertEqual(self.apply(lst)[0], 0)
        self.tamper("UPDATE ticket_state SET stage = 3 WHERE ticket = ?", "1702")
        code, lines = self.b5(lst)
        self.assertEqual(code, 1, lines)
        self.assertEqual([l.split(" ")[0] + " " + l.split(" ")[1] for l in lines[:3]], ["OK row", "FAIL rebuild", "FAIL selfcheck"], lines)


if __name__ == "__main__":
    unittest.main()
