"""Row 1825: docs/keeper-off-run.md (the copy-paste run sheet for tools/keeper_off.py --run) says what the code does: every step letter, the exact
NOT CHECKED line main prints for --go and --rollback, the exit codes, the make_rows commands, and that steps E to I are not run by it."""
import contextlib
import io
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
import keeper_off as k  # noqa: E402
import make_rows  # noqa: E402

DOC = REPO / "docs" / "keeper-off-run.md"


def doc():
    return DOC.read_text(encoding="utf-8")


def main_out(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = k.main(argv)
    return rc, buf.getvalue().strip()


class RunDoc(unittest.TestCase):
    def test_the_doc_exists_and_names_every_step_with_its_code_text(self):
        t = doc()
        for s, text in k.STEPS.items():
            self.assertIn("## Step %s" % s, t)
        for b in k.BLOCKERS:
            self.assertIn(b, t)

    def test_steps_e_to_i_are_marked_not_run_by_this_runbook(self):
        t = doc()
        for s in "EFGHI":
            sec = t.split("## Step %s" % s, 1)[1].split("\n## ", 1)[0]
            self.assertIn("needs Alan's go, not run by this runbook", sec, s)

    def test_the_exit_2_lines_are_quoted_exactly_as_main_prints_them(self):
        t = doc()
        rc, out = main_out(["--go", "x"])
        self.assertEqual(rc, 2)
        self.assertIn(out, t)
        rc, out = main_out(["--rollback"])
        self.assertEqual(rc, 2)
        self.assertIn(out, t)
        rc, out = main_out(["--run"])
        self.assertEqual(rc, 2)
        self.assertIn(out, t)

    def test_the_make_rows_commands_use_flags_the_tool_accepts(self):
        t = doc()
        for flag in ("--rows-in", "--merged-in", "--out"):
            self.assertIn(flag, t)
            self.assertIn(flag, make_rows.__doc__)
        self.assertIn("gh pr list -R insyncalan/clark --state merged --base main --json number,title,mergedAt,body --limit 1000", t)
        self.assertIn("rows=N old_merged=M", t)

    def test_the_plan_dry_run_text_is_quoted(self):
        self.assertIn(k.plan_text(), doc())

    def test_exit_codes_are_listed(self):
        t = doc()
        for pat in (r"exit 0\b", r"exit 1\b", r"exit 2\b", "Stopping the board writes is NOT built"):
            self.assertRegex(t, pat)


if __name__ == "__main__":
    unittest.main()
