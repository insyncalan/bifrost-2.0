"""P11 pre-work (plan, "P11 Cutover"): the Active Sprint list becomes one TICKET_CREATED event per item at 0 Backlog, written through Dum-E. No old stage is read
and nothing of the old import (its MIGRATED event, its `legacy` record) is in the new module. One test per done box; the cutover itself and the Owner's signature are not here."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
ROWS = [{"row": 1701, "title": "Help panel", "stage": 5, "release": "1.3", "verdict": "APPROVE", "pr": 2400},
        {"row": 1702, "title": "Peek chips", "stage": 2, "release": "1.3"},
        {"row": 1703, "title": "Menu icons", "stage": 0, "release": "1.3"}]


class Cutover(unittest.TestCase):
    def setUp(self):
        from bifrost import cutover, dume
        self.cutover, self.dume = cutover, dume
        self.dir = tempfile.TemporaryDirectory(prefix="p11-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.list = os.path.join(self.dir.name, "active-sprint.json")
        Path(self.list).write_text(json.dumps(ROWS), encoding="utf-8")

    def events(self):
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        self.addCleanup(gw.close)
        return [dict(r) for r in gw.con.execute("SELECT ticket, seq, kind, stage, body, source, role FROM event_log ORDER BY id")], gw

    def test_same_row_count_as_the_list_and_every_item_starts_at_backlog(self):
        got = self.cutover.run(self.path, self.cutover.load(self.list), T0)
        self.assertEqual((got["rows"], got["created"], got["in_ledger"], got["rejected"]), (3, 3, 3, []))
        events, gw = self.events()
        self.assertEqual([(e["ticket"], e["seq"], e["kind"], e["stage"]) for e in events],
                         [("1701", 1, "TICKET_CREATED", 0), ("1702", 1, "TICKET_CREATED", 0), ("1703", 1, "TICKET_CREATED", 0)])
        self.assertEqual([(r["ticket"], r["stage"]) for r in gw.con.execute("SELECT ticket, stage FROM ticket_state ORDER BY ticket")], [("1701", 0), ("1702", 0), ("1703", 0)])

    def test_no_old_stage_is_carried(self):
        self.cutover.run(self.path, self.cutover.load(self.list), T0)
        for e in self.events()[0]:
            self.assertEqual(sorted(json.loads(e["body"])), ["active_sprint", "kind", "title"], e)
        src = (ENGINE / "bifrost" / "cutover.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"MIGRATED|legacy|old_stage|importer", src), [])

    def test_no_kept_test_file_refers_to_the_deleted_importer_module(self):
        import ast
        # one door left on purpose: a dry-run test that is skipped on a box with no 24-11 copy; it waits for a ruling (its helper is the only reference)
        waiting = {"test_cli_importer_25_11.py"}
        found = []
        for path in sorted((ENGINE / "tests").glob("*.py")):
            if path.name == Path(__file__).name or path.name in waiting:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Name) and node.id == "importer":
                    found.append((path.name, node.lineno, "name importer"))
                elif isinstance(node, ast.ImportFrom) and (node.module == "bifrost.importer" or any(a.name == "importer" for a in node.names)):
                    found.append((path.name, node.lineno, "from-import"))
                elif isinstance(node, ast.Import) and any(a.name.endswith(".importer") or a.name == "importer" for a in node.names):
                    found.append((path.name, node.lineno, "import"))
                elif isinstance(node, ast.Constant) and isinstance(node.value, str) and "bifrost." + "importer" in node.value:
                    found.append((path.name, node.lineno, "string"))
        self.assertEqual(found, [])

    def test_ticket_created_is_the_machine_event_that_starts_a_ticket_at_stage_0(self):
        from bifrost import github_lines
        diagram = (ENGINE / "xstate" / "diagram.mjs").read_text()
        self.assertIn('[*] --> S0: TICKET_CREATED', diagram)
        self.assertEqual(github_lines.MOVES["TICKET_CREATED"], "TICKET_CREATED")

    def test_rebuild_equals_live(self):
        got = self.cutover.run(self.path, self.cutover.load(self.list), T0)
        self.assertIs(got["rebuild_equals_live"], True)
        gw = self.events()[1]
        self.assertEqual(gw.self_check(), [])
        before, after = gw.rebuild()
        self.assertEqual(before, after)
        self.assertEqual(len(after), 3)

    def test_a_second_run_adds_nothing(self):
        rows = self.cutover.load(self.list)
        self.cutover.run(self.path, rows, T0)
        got = self.cutover.run(self.path, rows, T0 + 60)
        self.assertEqual((got["created"], got["duplicate"], got["in_ledger"]), (0, 3, 3))
        self.assertEqual(len(self.events()[0]), 3)

    def test_a_list_with_a_bad_or_repeated_row_writes_nothing(self):
        for bad in ({"title": "no number"}, {"row": 1701, "title": "again"}, {"row": "17x", "title": "x"}, "not a row"):
            got = self.cutover.run(self.path, ROWS + [bad], T0)
            self.assertEqual((got["created"], len(got["rejected"])), (0, 1), bad)
        self.assertFalse(os.path.exists(self.path))

    def test_command_is_a_dry_run_until_apply(self):
        out = io.StringIO()
        self.assertEqual(self.cutover.main([self.path, self.list], out=out), 0)
        self.assertIn("dry run: 3 rows", out.getvalue())
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.cutover.main([self.path, self.list, "--apply", "--now", str(T0)], out=out), 0)
        self.assertIn("3 rows in the list, 3 in the ledger", out.getvalue())
        self.assertEqual(self.cutover.main([self.path, os.path.join(self.dir.name, "none.json"), "--apply"], out=out), 2)

    def seed_other_event(self, ticket):
        """A ticket that already has an event of its own (not from the cutover), so the cutover's seq 1 would conflict."""
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            res = gw.append({"ticket": ticket, "seq": 1, "source": "other", "source_id": "x1", "stage": 0, "actor": "a", "role": "Engine", "ts": T0,
                             "event": {"kind": "TICKET_CREATED", "active_sprint": False, "title": "had it"}})
            self.assertEqual(res["status"], "accepted")
        finally:
            gw.close()

    def ledger_rows(self):
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            return [tuple(r) for r in gw.con.execute("SELECT * FROM event_log ORDER BY id")], gw.checksum()
        finally:
            gw.close()

    def test_non_ascii_digits_are_refused(self):
        for bad in ("\u00b2", "\u0663", "17\u0663"):
            got = self.cutover.run(self.path, ROWS + [{"row": bad, "title": "x"}], T0)
            self.assertEqual((got["created"], [n for n, _ in got["rejected"]]), (0, [3]), bad)
        self.assertFalse(os.path.exists(self.path))

    def test_17_and_017_are_one_ticket(self):
        got = self.cutover.run(self.path, [{"row": 17, "title": "a"}, {"row": "017", "title": "b"}], T0)
        self.assertEqual((got["created"], [n for n, _ in got["rejected"]]), (0, [1]))
        got = self.cutover.run(self.path, [{"row": "017", "title": "b"}], T0)
        self.assertEqual((got["created"], len(got["rejected"])), (0, 1))
        self.assertFalse(os.path.exists(self.path))

    def test_a_conflict_with_an_existing_ticket_writes_nothing_at_all(self):
        self.seed_other_event("1702")
        before = self.ledger_rows()
        got = self.cutover.run(self.path, ROWS, T0)
        self.assertEqual((got["created"], [w for w, _ in got["rejected"]]), (0, ["1702"]))
        self.assertEqual(self.ledger_rows(), before)
        out = io.StringIO()
        self.assertEqual(self.cutover.main([self.path, self.list, "--apply", "--now", str(T0)], out=out), 1)
        self.assertEqual(self.ledger_rows(), before)
        self.assertEqual(self.cutover.main([self.path, self.list], out=out), 1)

    def test_a_rerun_after_a_ticket_moved_on_still_adds_nothing(self):
        rows = self.cutover.load(self.list)
        self.cutover.run(self.path, rows, T0)
        gw = self.dume.Gateway(self.path, now=lambda: T0)
        try:
            res = gw.append({"ticket": "1701", "seq": 2, "source": "other", "source_id": "m1", "stage": 0, "actor": "a", "role": "Engine", "ts": T0,
                       "event": {"kind": "TITLE_CHANGED", "title": "new"}})
            self.assertEqual(res["status"], "accepted", res)
        finally:
            gw.close()
        before = self.ledger_rows()
        got = self.cutover.run(self.path, rows, T0 + 60)
        self.assertEqual((got["created"], got["duplicate"], got["rejected"]), (0, 3, []))
        self.assertEqual(self.ledger_rows(), before)

    def test_the_count_must_match_for_the_command_to_pass(self):
        orig = self.cutover.run
        def short(path, rows, ts, apply=True):
            got = orig(path, rows, ts, apply)
            got["in_ledger"] -= 1
            return got
        self.cutover.run = short
        self.addCleanup(setattr, self.cutover, "run", orig)
        self.assertEqual(self.cutover.main([self.path, self.list, "--apply", "--now", str(T0)], out=io.StringIO()), 1)

    def test_a_rebuild_that_differs_fails_the_command(self):
        orig = self.dume.Gateway.self_check
        self.dume.Gateway.self_check = lambda gw: ["ticket 1701: differs"]
        self.addCleanup(setattr, self.dume.Gateway, "self_check", orig)
        out = io.StringIO()
        self.assertEqual(self.cutover.main([self.path, self.list, "--apply", "--now", str(T0)], out=out), 1)
        self.assertIn("rebuild equals live: NO", out.getvalue())

    def test_a_dry_run_with_a_refused_row_exits_1(self):
        Path(self.list).write_text(json.dumps(ROWS + [{"title": "no number"}]), encoding="utf-8")
        out = io.StringIO()
        self.assertEqual(self.cutover.main([self.path, self.list], out=out), 1)
        self.assertIn("1 refused", out.getvalue())
        self.assertFalse(os.path.exists(self.path))

    def test_active_sprint_is_written_true(self):
        self.cutover.run(self.path, self.cutover.load(self.list), T0)
        for e in self.events()[0]:
            self.assertIs(json.loads(e["body"])["active_sprint"], True)

    def test_expect_refuses_a_different_row_count_and_writes_nothing(self):
        out = io.StringIO()
        for n in ("2", "4"):
            self.assertEqual(self.cutover.main([self.path, self.list, "--apply", "--expect", n, "--now", str(T0)], out=out), 2)
            self.assertEqual(self.cutover.main([self.path, self.list, "--expect", n], out=out), 2)
        self.assertIn("expected 2 rows, the list has 3", out.getvalue())
        self.assertFalse(os.path.exists(self.path))
        self.assertEqual(self.cutover.main([self.path, self.list, "--apply", "--expect", "3", "--now", str(T0)], out=out), 0)

    def test_run_twice_gives_the_same_checksum(self):
        args = [self.path, self.list, "--apply", "--now", str(T0)]
        self.assertEqual(self.cutover.main(args, out=io.StringIO()), 0)
        first = self.ledger_rows()
        self.assertEqual(self.cutover.main(args, out=io.StringIO()), 0)
        self.assertEqual(self.ledger_rows(), first)
        self.assertEqual(len(first[0]), 3)
        self.assertTrue(first[1])


if __name__ == "__main__":
    unittest.main()
