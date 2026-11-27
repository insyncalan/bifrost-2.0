"""A1 pass rule (owner ruling 27-11 ~22:50 via the lead): the last 24 hourly runs with zero unexplained diffs. clean_days_check.a1_last_24_runs(drift, runs).
Drift lines carry "hour" (epoch hour), no run id; a clean hour writes no line, so the runs come from the clock's run lines (now, exit), as in the 7-day check."""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))
H = 3600
BASE = 500000       # first epoch hour


def runs(n, start=BASE):
    return [{"now": (start + i) * H + 420, "exit": 0} for i in range(n)]


class A1Last24(unittest.TestCase):
    def setUp(self):
        import clean_days_check
        self.t = clean_days_check

    def test_24_clean_runs_pass(self):
        r = self.t.a1_last_24_runs([], runs(24))
        self.assertEqual((r["verdict"], r["runs"], r["unexplained"]), ("PASS", 24, 0), r)

    def test_explained_diffs_do_not_spoil(self):
        r = self.t.a1_last_24_runs([{"key": "a", "hour": BASE + 3, "explained": True, "kind": "status_alias"}], runs(24))
        self.assertEqual((r["verdict"], r["diffs"]), ("PASS", 1), r)

    def test_23_runs_not_enough(self):
        r = self.t.a1_last_24_runs([], runs(23))
        self.assertEqual((r["verdict"], r["runs"]), ("NOT ENOUGH RUNS", 23), r)

    def test_one_unexplained_diff_in_run_24_fails(self):
        r = self.t.a1_last_24_runs([{"key": "a", "hour": BASE + 23, "explained": False}], runs(24))
        self.assertEqual((r["verdict"], r["unexplained"]), ("FAIL", 1), r)

    def test_old_format_line_without_explained_counts_unexplained(self):
        r = self.t.a1_last_24_runs([{"key": "a", "hour": BASE + 5}], runs(24))
        self.assertEqual((r["verdict"], r["unexplained"]), ("FAIL", 1), r)

    def test_a_diff_older_than_the_last_24_runs_is_not_counted(self):
        r = self.t.a1_last_24_runs([{"key": "a", "hour": BASE - 1, "explained": False}], runs(25, BASE - 1)[1:])
        self.assertEqual(r["verdict"], "PASS", r)
        r = self.t.a1_last_24_runs([{"key": "a", "hour": BASE, "explained": False}], runs(25, BASE))
        self.assertEqual(r["verdict"], "PASS", r)       # 25 runs: window is hours BASE+1..BASE+24

    def test_a_gap_inside_the_window_fails_naming_the_hour(self):
        rs = [r for r in runs(25) if r["now"] // H != BASE + 10]       # 24 runs, hours BASE..BASE+24 minus BASE+10
        r = self.t.a1_last_24_runs([], rs)
        self.assertEqual(r["verdict"], "FAIL", r)
        self.assertEqual(r.get("reason"), f"gap: no run in hour {BASE + 10}", r)

    def test_a_gap_older_than_the_window_is_ignored(self):
        rs = runs(5, BASE - 20) + runs(24, BASE)                       # hole at BASE-15..BASE-1, before the last 24 hours
        self.assertEqual(self.t.a1_last_24_runs([], rs)["verdict"], "PASS")

    def test_gap_with_fewer_than_24_runs_total_is_not_enough(self):
        rs = [r for r in runs(24) if r["now"] // H != BASE + 10]
        self.assertEqual(self.t.a1_last_24_runs([], rs)["verdict"], "NOT ENOUGH RUNS")

    def test_two_runs_in_one_hour_do_not_fill_a_gap(self):
        rs = [r for r in runs(25) if r["now"] // H != BASE + 10] + [{"now": (BASE + 9) * H + 1, "exit": 0}]
        self.assertEqual(self.t.a1_last_24_runs([], rs)["reason"], f"gap: no run in hour {BASE + 10}")

    def test_a_not_checked_line_is_not_checked(self):
        r = self.t.a1_last_24_runs([{"key": "n", "hour": BASE + 9, "line": "NOT CHECKED board"}], runs(24))
        self.assertEqual((r["verdict"], r["not_checked"]), ("NOT CHECKED", 1), r)

    def test_a_failed_run_fails(self):
        rs = runs(24)
        rs[7]["exit"] = 2
        self.assertEqual(self.t.a1_last_24_runs([], rs)["verdict"], "FAIL")

    def test_empty_log_and_no_runs(self):
        self.assertEqual(self.t.a1_last_24_runs([], [])["verdict"], "NOT ENOUGH RUNS")
        self.assertEqual(self.t.a1_last_24_runs([], None)["verdict"], "NOT CHECKED")       # clean hours write no line: no run lines, no count

    def test_two_runs_in_one_hour_are_one_run(self):
        rs = runs(23) + [{"now": (BASE + 22) * H + 900, "exit": 0}]
        self.assertEqual(self.t.a1_last_24_runs([], rs)["runs"], 23)

    def test_same_input_twice_same_result_and_input_untouched(self):
        d, r = [{"key": "a", "hour": BASE + 1, "explained": False}], runs(24)
        before = json.dumps([d, r])
        self.assertEqual(self.t.a1_last_24_runs(d, r), self.t.a1_last_24_runs(d, r))
        self.assertEqual(before, json.dumps([d, r]))

    def test_bad_line_is_valueerror(self):
        with self.assertRaises(ValueError):
            self.t.a1_last_24_runs([{"hour": "x"}], runs(24))

    def test_unexplained_diff_wins_over_a_not_checked_line(self):
        d = [{"key": "n", "hour": BASE + 9, "line": "NOT CHECKED board"}, {"key": "a", "hour": BASE + 4, "explained": False}]
        r = self.t.a1_last_24_runs(d, runs(24))
        self.assertEqual((r["verdict"], r["unexplained"], r["not_checked"]), ("FAIL", 1, 1), r)

    def test_failed_run_wins_over_a_not_checked_line(self):
        rs = runs(24)
        rs[7]["exit"] = 2
        r = self.t.a1_last_24_runs([{"key": "n", "hour": BASE + 9, "line": "NOT CHECKED board"}], rs)
        self.assertEqual((r["verdict"], r["failed_runs"]), ("FAIL", 1), r)

    def test_a_diff_in_the_first_window_hour_counts(self):
        r = self.t.a1_last_24_runs([{"key": "a", "hour": BASE + 1, "explained": False}], runs(25, BASE))      # window BASE+1..BASE+24
        self.assertEqual((r["verdict"], r["unexplained"]), ("FAIL", 1), r)

    def test_a_diff_in_the_last_window_hour_counts_and_one_after_is_outside(self):
        self.assertEqual(self.t.a1_last_24_runs([{"key": "a", "hour": BASE + 23, "explained": False}], runs(24))["verdict"], "FAIL")
        self.assertEqual(self.t.a1_last_24_runs([{"key": "a", "hour": BASE + 24, "explained": False}], runs(24))["verdict"], "PASS")

    def test_a_run_at_the_end_of_its_hour_belongs_to_that_hour(self):
        rs = [{"now": (BASE + i) * H + 3599, "exit": 0} for i in range(24)]
        self.assertEqual(self.t.a1_last_24_runs([], rs)["verdict"], "PASS")
        rs = [{"now": (BASE + i) * H, "exit": 0} for i in range(24)]
        self.assertEqual(self.t.a1_last_24_runs([], rs)["verdict"], "PASS")
        rs[5]["now"] = (BASE + 4) * H + 3599      # still hour BASE+4: hour BASE+5 has no run
        self.assertEqual(self.t.a1_last_24_runs([], rs)["verdict"], "NOT ENOUGH RUNS")

    def test_a_failed_run_at_the_end_of_the_hour_before_the_window_is_outside(self):
        rs = runs(25) + [{"now": BASE * H + 3599, "exit": 2}]      # failed run in hour BASE, window is BASE+1..BASE+24
        r = self.t.a1_last_24_runs([], rs)
        self.assertEqual((r["verdict"], r["failed_runs"]), ("PASS", 0), r)

    def test_runs_counts_only_the_window(self):
        r = self.t.a1_last_24_runs([], runs(30))
        self.assertEqual((r["verdict"], r["runs"]), ("PASS", 24), r)


class A1Cli(unittest.TestCase):
    def go(self, drift, rs, *more):
        import clean_days_check
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        def p(n, x):
            Path(d.name, n).write_text("".join(json.dumps(i) + "\n" for i in x))
            return str(Path(d.name, n))
        args = ["--drift-log", p("d.jsonl", drift), "--until", "2026-12-07", *more]
        if rs is not None:
            args += ["--runs", p("r.jsonl", rs)]
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = clean_days_check.main(args)
        return code, [json.loads(x) for x in out.getvalue().splitlines() if x.strip()]

    def test_flag_adds_one_line_and_leaves_the_7_day_output_and_exit_alone(self):
        c0, o0 = self.go([], runs(24))
        c1, o1 = self.go([], runs(24), "--a1")
        self.assertEqual((c0, o0), (c1, o1[:-1]))
        self.assertEqual(o1[-1]["a1_last_24_runs"]["verdict"], "PASS")

    def test_without_flag_no_extra_line(self):
        _, o = self.go([], runs(24))
        self.assertTrue(all("a1_last_24_runs" not in x for x in o))


if __name__ == "__main__":
    unittest.main()
