"""P11-03 to P11-08: pins for what the plan rows rely on and that is true on main today and after the held PR 8 (cutover.py).
Not pinned, because the code is not on main or the step is live: the import writing every Active Sprint row at stage 0 (cutover.py, PR 8), the switch (P11-04),
the old NATS ledger read-only (P11-05), the live row count, the signature (P11-08). See the done.json items of docs/plan-boxes-p11."""
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))


class Stage0Backlog(unittest.TestCase):
    """P11-03: 'every Active Sprint item starts at 0 Backlog': what 0 Backlog is, and that TICKET_CREATED is what puts a ticket there."""

    def test_stage_0_is_named_backlog_in_the_rules_and_in_the_engine(self):
        from bifrost.common import STAGE_NAMES
        rules = json.loads((ENGINE.parent / "rules" / "transitions.json").read_text())
        self.assertEqual(rules["states"]["0"], "0 Backlog")
        self.assertEqual(STAGE_NAMES[0], "Backlog")

    def test_the_only_row_from_none_is_ticket_created_to_stage_0(self):
        rules = json.loads((ENGINE.parent / "rules" / "transitions.json").read_text())
        rows = [(r["event"], r["to"]) for r in rules["rows"] if r["from"] == ["none"]]
        self.assertEqual(rows, [("TICKET_CREATED", "0")])

    def test_a_ticket_made_by_ticket_created_alone_sits_at_stage_0_in_the_state_table(self):
        from bifrost import dume
        with tempfile.TemporaryDirectory(prefix="p11-03-") as t:
            gw = dume.Gateway(str(Path(t) / "l.db"), now=lambda: 1795000001)
            try:
                got = gw.append({"ticket": "1", "seq": 1, "source": "engine", "source_id": "t-1", "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                                 "actor": "dume-bot", "role": "Engine", "ts": 1795000001})
            finally:
                gw.close()
            self.assertEqual(got["status"], "accepted", got)
            con = sqlite3.connect(str(Path(t) / "l.db"))
            try:
                self.assertEqual(con.execute("SELECT stage FROM ticket_state WHERE ticket='1'").fetchall(), [(0,)])
            finally:
                con.close()


class Base(unittest.TestCase):
    def setUp(self):
        import cutover_day
        from bifrost import dume
        self.tool, self.dume = cutover_day, dume
        self.tmp = tempfile.TemporaryDirectory(prefix="p11-r-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ledger = self.root / "src" / "ledger.db"
        self.ledger.parent.mkdir()
        gw = dume.Gateway(str(self.ledger), now=lambda: 1795000009)
        try:
            for i in range(1, 4):
                self.assertEqual(gw.append({"ticket": str(i), "seq": 1, "source": "engine", "source_id": "t-%d" % i, "event": {"kind": "TICKET_CREATED"},
                                            "stage": 0, "actor": "dume-bot", "role": "Engine", "ts": 1795000000 + i})["status"], "accepted")
            got = gw.append({"ticket": "1", "seq": 2, "source": "engine", "source_id": "t-1b", "event": {"kind": "READY_CHECK_FAILED"}, "stage": 0,
                             "actor": "dume-bot", "role": "Engine", "ts": 1795000005})
            self.assertEqual(got["status"], "accepted", got)                                      # 4 events, 3 tickets: a count of events is not a count of rows
        finally:
            gw.close()

    def run_fn(self, fn, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = fn([str(a) for a in args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()


class RowCount(Base):
    """P11-06: 'the live import gives the same row count as the Active Sprint list': the check the day uses (b5-check), on a scratch ledger of 3 rows."""

    def b5(self, count_file):
        return self.run_fn(self.tool.main, "b5-check", self.ledger, "--count-file", count_file, "--work", self.root / "w", "--run")

    def test_the_row_count_line_names_both_counts_and_is_the_first_line_of_the_check(self):
        lst = self.root / "list.json"
        lst.write_text(json.dumps([{"row": i} for i in range(3)]))
        code, out, err = self.b5(lst)
        first = [l for l in out.splitlines() if l.split(" ", 1)[0] in ("OK", "FAIL", "NOT")][0]
        self.assertEqual(first, "OK row count: the ledger holds 3 row(s), the list 3", out + err)
        self.assertEqual(code, 0)

    def test_a_list_of_33_against_a_ledger_of_3_is_fail_exit_1_with_both_numbers(self):
        lst = self.root / "list.json"
        lst.write_text(json.dumps([{"row": i} for i in range(33)]))
        code, out, _ = self.b5(lst)
        self.assertEqual(code, 1)
        self.assertIn("FAIL row count: the ledger holds 3 row(s), the list 33", out.splitlines())

    def test_a_count_file_that_is_not_a_list_or_a_whole_number_is_not_checked_exit_2_and_writes_no_work_folder(self):
        for text in ('{"a": 1}', '"3"', "-1", "3.5", "not json"):
            with self.subTest(text=text):
                bad = self.root / "bad.json"
                bad.write_text(text)
                code, out, _ = self.b5(bad)
                self.assertEqual((code, out.startswith("NOT CHECKED count file"), (self.root / "w").exists()), (2, True, False), out)

    def test_the_count_is_read_from_the_state_table_of_the_ledger_never_from_the_list_alone(self):
        self.assertEqual(self.tool._row_count(str(self.ledger)), 3)
        n = self.root / "n.txt"
        n.write_text("3")
        self.assertEqual(self.tool._list_count(str(n)), 3)


class RebuildEqualsLive(Base):
    """P11-07: 'rebuild equals live': the command name, its dry form and its exit codes, as steps.md A4/B5 and cutover_day use them."""

    def test_the_check_runs_rebuild_selfcheck_verify_backup_in_this_order_flag_free_in_the_dry_plan(self):
        lst = self.root / "n.txt"
        lst.write_text("3")
        code, out, _ = self.run_fn(self.tool.main, "b5-check", self.ledger, "--count-file", lst, "--work", self.root / "w", "--python", "PY")
        cmds = [l.strip() for l in out.splitlines() if l.startswith("  PY -m bifrost.dume")]
        self.assertEqual((code, cmds), (0, ["PY -m bifrost.dume COPY rebuild", "PY -m bifrost.dume COPY selfcheck", "PY -m bifrost.dume COPY verify-backup"]))

    def test_the_real_run_has_an_ok_rebuild_line_with_exit_0_from_the_flag_free_command(self):
        lst = self.root / "n.txt"
        lst.write_text("3")
        code, out, _ = self.run_fn(self.tool.main, "b5-check", self.ledger, "--count-file", lst, "--work", self.root / "w", "--run")
        line = [l for l in out.splitlines() if l.startswith("OK rebuild [")]
        self.assertEqual(code, 0, out)
        self.assertEqual(len(line), 1, out)
        self.assertIn("bifrost.dume COPY rebuild exit 0]", line[0])
        self.assertNotIn("--no-catch-up", line[0])

    def test_dume_rebuild_of_a_good_ledger_exits_0_and_does_not_write_the_ledger(self):
        before = self.ledger.read_bytes(), (self.ledger.parent / "ledger.db.backup.jsonl").read_bytes()
        code, out, err = self.run_fn(self.dume.main, self.ledger, "rebuild")
        self.assertEqual(code, 0, out + err)
        self.assertEqual((self.ledger.read_bytes(), (self.ledger.parent / "ledger.db.backup.jsonl").read_bytes()), before)

    def test_rebuild_with_a_flag_is_refused_exit_2_and_names_the_dry_form(self):
        before = self.ledger.read_bytes()
        code, _, err = self.run_fn(self.dume.main, self.ledger, "rebuild", "--no-catch-up")
        self.assertEqual(code, 2)
        self.assertIn("REFUSED", err)
        self.assertIn("`dume LEDGER rebuild` (dry)", err)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_rebuild_out_makes_a_new_file_with_the_same_checksum_as_the_ledger(self):
        new = self.root / "new.db"
        code, out, err = self.run_fn(self.dume.main, self.ledger, "rebuild", "--out", new)
        self.assertEqual(code, 0, out + err)
        a, b = self.run_fn(self.dume.main, self.ledger, "checksum"), self.run_fn(self.dume.main, new, "checksum")
        self.assertEqual((a[0], b[0], a[1]), (0, 0, b[1]), (a, b))


if __name__ == "__main__":
    unittest.main()
