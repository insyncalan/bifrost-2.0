"""W10-2: the builder-goal check lists every goal line of a good file and fails a row with no /goal start, no turn cap, a cap that differs from the line, no checkable end, a bad version, a duplicate seat; an unreadable file is not checked (2)."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import check_goal_lines as g  # noqa: E402

GOOD = (Path(__file__).resolve().parent / "fixtures" / "goals" / "good.md").read_text(encoding="utf-8")
REAL = (Path(__file__).resolve().parents[2] / "docs" / "builder-goals.md").read_text(encoding="utf-8")
ROW = "| builder-1 | 2.1.325 | `/goal my open PR is merged and run_tests exits 0 on main, or stop after 60 turns` | `gh pr view --json state` (run on the PR's branch) is MERGED and `cd engine && python3 run_tests.py` exits 0 on main | 60 |"


def run(text):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "goals.md")
        Path(f).write_text(text, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        return g.main([f], stdout=out, stderr=err), out.getvalue(), err.getvalue()


def with_row(new):
    return GOOD.replace(ROW, new, 1)


class Goals(unittest.TestCase):
    def test_the_good_file_lists_one_line_per_builder_and_exits_0(self):
        code, out, _ = run(GOOD)
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("goal builder-"), 5)
        self.assertIn("goal builder-nomerge (any): /goal my PR has a read APPROVE on its head and CI green, or stop after 60 turns", out)
        self.assertNotIn("<n>", GOOD.split("| builder-1")[1].split("\n")[0])
        self.assertIn("goal builder-3 (2.1.332): /goal my open PR is merged", out)

    def test_the_file_in_the_docs_folder_passes(self):
        self.assertEqual(run(REAL)[0], 0)

    def test_the_fixture_has_the_row_the_tests_edit(self):
        self.assertIn(ROW, GOOD)

    def test_a_goal_line_without_the_goal_start_fails(self):
        code, out, _ = run(with_row(ROW.replace("`/goal my", "`my")))
        self.assertEqual((code, "does not start with '/goal '" in out), (1, True))

    def test_a_goal_line_without_a_turn_cap_fails_and_a_cap_that_differs_fails(self):
        code, out, _ = run(with_row(ROW.replace(", or stop after 60 turns", "")))
        self.assertTrue(code == 1 and "no 'stop after N turns'" in out)
        code, out, _ = run(with_row(ROW.replace("| 60 |", "| 30 |")))
        self.assertTrue(code == 1 and "Turn cap '30'" in out)
        code, out, _ = run(with_row(ROW.replace("60 turns", "500 turns").replace("| 60 |", "| 500 |")))
        self.assertEqual(code, 1)

    def test_a_done_when_with_no_command_or_no_end_fails(self):
        code, out, _ = run(with_row(ROW.replace("`gh pr view --json state` (run on the PR's branch) is MERGED and `cd engine && python3 run_tests.py` exits 0 on main", "when it feels done")))
        self.assertTrue(code == 1 and "Done-when" in out)

    def test_an_empty_cell_a_placeholder_and_a_bad_version_fail(self):
        self.assertEqual(run(with_row(ROW.replace("| 60 |", "|  |")))[0], 1)
        self.assertEqual(run(with_row(ROW.replace("2.1.325", "tbd")))[0], 1)
        code, out, _ = run(with_row(ROW.replace("2.1.325", "v2")))
        self.assertTrue(code == 1 and "not like 2.1.325" in out)

    def test_a_long_line_and_a_duplicate_seat_fail(self):
        code, out, _ = run(with_row(ROW.replace("my open PR", "my open PR " + "x" * 300)))
        self.assertTrue(code == 1 and "characters" in out)
        code, out, _ = run(GOOD.replace("| builder-2 |", "| builder-1 |"))
        self.assertTrue(code == 1 and "duplicate row" in out)

    def test_the_typed_not_relayed_statement_is_required(self):
        code, out, _ = run(GOOD.replace("TYPED", "set").replace("typed", "set").replace("relayed", "sent"))
        self.assertTrue(code == 1 and "TYPED" in out)

    def test_an_unreadable_file_or_a_file_with_no_table_is_not_checked(self):
        self.assertEqual(g.main([os.path.join(tempfile.gettempdir(), "no-such-goals.md")], io.StringIO(), io.StringIO()), 2)
        self.assertEqual(run("no table here\n")[0], 2)
        self.assertEqual(run("| Seat | Claude Code |\n|---|---|\n")[0], 2)


PLAN = (Path(__file__).resolve().parents[2] / "docs" / "plan-v2.0.md").read_text(encoding="utf-8")
KIND_LABELS = (("Build row", "build"), ("Reader", "reader"), ("Main fix", "main-fix"), ("Plan or docs row", "plan-docs"))


def seat_rows(text):
    """seat -> (version, goal line, done when) of every table row"""
    out = {}
    for line in text.splitlines():
        c = g.cells(line)
        if len(c) == 5 and c[0] != "Seat" and not c[0].startswith("-"):
            out[c[0]] = (c[1], c[2].replace("`", ""), c[3])
    return out


def plan_kinds():
    """kind -> the goal line of docs/plan-v2.0.md (lines 123 to 126), by the label that starts the bullet"""
    found = {}
    for label, kind in KIND_LABELS:
        line = [l for l in PLAN.splitlines() if l.startswith("  - " + label)]
        assert len(line) == 1, label
        found[kind] = line[0].split("`")[1]
    return found


def kind_of(seat):
    return "build" if seat.startswith("builder-") else seat


class Kinds(unittest.TestCase):
    def test_the_file_lists_a_reader_goal_and_a_main_fix_goal_and_a_plan_docs_goal(self):
        rows = seat_rows(REAL)
        for seat in ("reader", "main-fix", "plan-docs"):
            self.assertIn(seat, rows)
            self.assertTrue(rows[seat][1].startswith("/goal Done when "), rows[seat][1])
            self.assertTrue(rows[seat][1].endswith(", or stop after 60 turns"), rows[seat][1])
        self.assertIn("2.1.310", [v for v, _, _ in rows.values()])

    def test_each_done_when_names_the_command_of_plan_lines_123_to_126(self):
        rows, kinds = seat_rows(REAL), plan_kinds()
        needle = {"build": "run_tests.py", "reader": "~/wo/queue.md", "main-fix": "python3 dev/tools/core_select.py --check", "plan-docs": "gh pr view --json state"}
        for kind, goal in kinds.items():
            row = rows[kind if kind != "build" else "builder-1"]
            self.assertIn(needle[kind], row[2], kind)
            if kind != "build":  # the goal text is the plan's, word for word, with only the turn cap added
                self.assertEqual(row[1], goal.replace("`", "") + ", or stop after 60 turns", kind)

    def test_a_done_when_naming_a_missing_tool_path_fails(self):
        code, out, _ = run(with_row(ROW.replace("`cd engine && python3 run_tests.py`", "`python3 tools/no_such_tool.py`")))
        self.assertTrue(code == 1 and "tools/no_such_tool.py" in out and "does not exist" in out, out)
        self.assertEqual(run(with_row(ROW.replace("`cd engine && python3 run_tests.py`", "`python3 tools/check_goal_lines.py`")))[0], 0)

    def test_the_plan_kinds_and_the_seats_table_do_not_differ(self):
        self.assertEqual({kind_of(s) for s in seat_rows(REAL)}, set(plan_kinds()))
        self.assertEqual({kind_of(s) for s in seat_rows(GOOD)}, set(plan_kinds()))


if __name__ == "__main__":
    unittest.main()
