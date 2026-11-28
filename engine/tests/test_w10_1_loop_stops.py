"""W10-1: the loop-stop-conditions check passes a rules file where every job row has an iteration cap, a budget cap, a circuit breaker, a stop signal and a state place (functional), fails and names the job and the missing field on a bad file, and does not pass what it could not check (regression)."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import check_loop_stops as c  # noqa: E402

GOOD = (Path(__file__).resolve().parent / "fixtures" / "loop_stops" / "good.md").read_text(encoding="utf-8")


def run(text):
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "rules.md")
        Path(f).write_text(text, encoding="utf-8")
        out, err = io.StringIO(), io.StringIO()
        code = c.main([f], stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()


def blank(text, job, col):
    """TEXT with cell number COL (0 = job name) of the table line of JOB replaced by an empty cell."""
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if ln.lower().startswith(job.lower() + " |"):
            cells = ln.split(" | ")
            cells[col] = ""
            lines[i] = " | ".join(cells)
    return "\n".join(lines) + "\n"


class LoopStops(unittest.TestCase):
    def test_the_good_file_passes_with_all_five_jobs(self):
        code, out, err = run(GOOD)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("5 jobs", out)

    def test_each_missing_field_fails_and_names_the_job_and_the_field(self):
        for job in c.MUST_EXIST:
            for col, (key, label) in enumerate(c.COLUMNS[1:], start=1):
                code, out, err = run(blank(GOOD, job, col))
                self.assertEqual(code, 1, f"{job} {label}")
                self.assertEqual(out.strip().splitlines(), [f"FAIL {job}: missing {label.lower()}"])

    def test_a_placeholder_cell_counts_as_missing_and_every_failure_is_listed(self):
        bad = GOOD.replace("20 helper spawns/day", "TBD").replace("3 errored ticks | no open PR", "none | no open PR")
        code, out, _ = run(bad)
        self.assertEqual(code, 1)
        self.assertEqual(out.strip().splitlines(), ["FAIL Build check: missing budget cap", "FAIL QA watch: missing circuit breaker"])

    def test_a_must_exist_job_with_no_row_fails_as_missing(self):
        code, out, _ = run("\n".join(ln for ln in GOOD.splitlines() if not ln.startswith("Retro |")) + "\n")
        self.assertEqual((code, out.strip()), (1, "FAIL Retro: missing, no row for this job in the table"))

    def test_the_table_may_use_edge_pipes_and_any_case(self):
        text = "\n".join("| " + ln + " |" if " | " in ln and not ln.startswith("---") else ln for ln in GOOD.splitlines()).replace("Build check", "BUILD CHECK")
        self.assertEqual(run(text)[0], 0)

    def test_a_file_it_cannot_read_or_with_no_table_is_not_a_pass(self):
        err = io.StringIO()
        self.assertEqual(c.main(["/no/such/file.md"], stderr=err), 2)
        self.assertIn("not checked", err.getvalue())
        code, out, err = run("# Loop stop conditions\nno table here\n")
        self.assertEqual((code, out, "not checked" in err), (2, "", True))

    def test_a_sixth_job_with_a_blank_breaker_fails_like_the_five(self):
        extra = "Dashboard sweep | 12 per day | 2 helpers per run | | the Head stops it | a log file\n"
        text = GOOD.replace("## Loop types", extra + "## Loop types") if False else GOOD.replace("Retro | 1 per morning", extra + "Retro | 1 per morning")
        code, out, _ = run(text)
        self.assertEqual((code, out.strip()), (1, "FAIL Dashboard sweep: missing circuit breaker"))

    def test_a_duplicate_job_row_fails(self):
        row = [ln for ln in GOOD.splitlines() if ln.startswith("QA watch |")][0]
        code, out, _ = run(GOOD.replace(row, row + "\n" + row.replace("QA watch", "qa watch")))
        self.assertEqual((code, out.strip()), (1, "FAIL qa watch: duplicate row"))

    def test_blank_stop_signal_and_state_cells_fail_together(self):
        text = blank(blank(GOOD, "Retro", 4), "Retro", 5)
        code, out, _ = run(text)
        self.assertEqual((code, out.strip()), (1, "FAIL Retro: missing stop signal, state place"))

    def test_a_wrong_cell_count_fails(self):
        row = [ln for ln in GOOD.splitlines() if ln.startswith("Retro |")][0]
        code, out, _ = run(GOOD.replace(row, row + " | surplus"))
        self.assertEqual((code, out.strip()), (1, "FAIL Retro: 7 cells, the header has 6"))
        code, out, _ = run(GOOD.replace(row, " | ".join(row.split(" | ")[:4])))
        self.assertEqual((code, out.strip()), (1, "FAIL Retro: 4 cells, the header has 6"))

    def test_columns_are_found_by_header_name_not_position(self):
        def swap(line):
            p = line.split(" | ")
            return " | ".join([p[0], p[3], p[1], p[2], p[5], p[4]]) if len(p) == 6 else line
        lines = [swap(ln) if " | " in ln and not ln.startswith("---") else ln for ln in GOOD.splitlines()]
        lines = [ln.replace("--- | --- | --- | --- | --- | ---", "--- | --- | --- | --- | --- | ---") for ln in lines]
        self.assertEqual(run("\n".join(lines) + "\n")[0], 0)
        broken = GOOD.replace("Circuit breaker", "Breaker")
        code, out, _ = run(broken)
        self.assertEqual(code, 1)
        self.assertIn("FAIL table: no Circuit breaker column in the header", out)

    def test_a_header_with_words_after_the_column_name_still_maps(self):
        code, out, _ = run(GOOD.replace("Budget cap", "Budget cap (recorded only)"))
        self.assertEqual(code, 0, out)

    def test_the_rules_file_in_the_repo_passes_and_does_not_say_the_budget_cap_reports(self):
        text = open(c.DEFAULT, encoding="utf-8").read()
        self.assertEqual(c.check(text)[0], [])
        self.assertNotIn("reports when the count reaches", text)

    def test_a_header_that_only_starts_like_a_column_does_not_match_it(self):
        code, out, _ = run(GOOD.replace("Budget cap", "Budget capital"))
        self.assertEqual(code, 1)
        self.assertIn("FAIL table: no Budget cap column in the header", out)

    def test_an_escaped_pipe_in_a_cell_counts_as_an_extra_cell(self):
        row = [ln for ln in GOOD.splitlines() if ln.startswith("Retro |")][0]
        code, out, _ = run(GOOD.replace(row, row.replace("1 per morning", "1 per morning \\| or less")))
        self.assertEqual((code, out.strip()), (1, "FAIL Retro: 7 cells, the header has 6"))

    def test_the_tools_compile_without_any_warning(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        for name in ("check_loop_stops.py", "stop_hook_pre_ci.py", "stop_hook_install.py"):
            path = os.path.join(root, "tools", name)
            p = subprocess.run([sys.executable, "-W", "error", "-c", "import sys, pathlib; compile(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'), sys.argv[1], 'exec')", path], capture_output=True, text=True)
            self.assertEqual((p.returncode, p.stderr), (0, ""), name)

    def test_the_default_file_is_docs_loop_stop_conditions(self):
        self.assertTrue(c.DEFAULT.endswith(os.path.join("docs", "loop-stop-conditions.md")))
        self.assertEqual(os.path.dirname(os.path.dirname(c.DEFAULT)), str(Path(__file__).resolve().parents[2]))


if __name__ == "__main__":
    unittest.main()
