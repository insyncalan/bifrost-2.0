"""P9b-04 Done 1: 7 days of shadow with 0 unexplained diffs (drift log), through the tools that exist: engine/tools/clean_days_check.py (drift log + runs file),
drift.shadow_verdict(days) and drift_job.daily_count. No new reader. Only what tests.test_p11_clean_days, tests.test_p9b_drift test_5 and
tests.test_p9b_drift_job test_4 do not already pin; each test here checks exit code and the whole printed lines, which those tests read as fields only.
A clean hour writes no drift line, so the proof of an hour is a run of the clock with exit 0 (the runs file)."""
import datetime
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
DUBAI = datetime.timezone(datetime.timedelta(hours=4))
H = 3600


def day_start(date):
    return int(datetime.datetime.strptime(date, "%Y-%m-%d").replace(tzinfo=DUBAI).timestamp())


def line(date, runs=24, diffs=0, unexplained=0, not_checked=0, clean=True):
    return json.dumps({"clean": clean, "date": date, "diffs": diffs, "not_checked": not_checked, "runs": runs, "unexplained": unexplained}, sort_keys=True)


DATES = ["2026-12-0%d" % n for n in range(1, 8)]


class TestSevenDaysThroughTheTools(unittest.TestCase):
    def setUp(self):
        import clean_days_check
        from bifrost import drift
        self.tool, self.drift_mod = clean_days_check, drift
        self.dir = tempfile.TemporaryDirectory(prefix="p9b04-")
        self.addCleanup(self.dir.cleanup)
        self.first = day_start("2026-12-01")
        self.runs = [{"now": self.first + h * H + 420, "exit": 0} for h in range(7 * 24)]      # 7 days x 24 runs, exit 0
        self.drift = []

    def hour(self, day, h):      # drift "hour" (epoch hour) of Dubai day number `day` (1-based), hour h
        return (self.first + (day - 1) * 24 * H + h * H) // H

    def write(self, name, lines):
        p = Path(self.dir.name, name)
        p.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
        return str(p)

    def run_tool(self, runs_path="default", drift_path=None, *more):
        out, err = io.StringIO(), io.StringIO()
        args = ["--drift-log", drift_path or self.write("drift.jsonl", self.drift), "--until", "2026-12-07", *more]
        if runs_path == "default":
            runs_path = self.write("tick.jsonl", self.runs)
        if runs_path:
            args += ["--runs", runs_path]
        with redirect_stdout(out), redirect_stderr(err):
            code = self.tool.main(args)
        return code, out.getvalue().splitlines()

    def verdict(self, printed):
        """The tool's own lines fed to shadow_verdict: (date, unexplained, every drill seen), a day that is not clean counts as a bad day."""
        days = [(d["date"], d["unexplained"] or (0 if d["clean"] else 1), set(self.drift_mod.DRILLS)) for d in map(json.loads, printed)]
        return self.drift_mod.shadow_verdict(days)

    def test_7_days_24_runs_each_with_explained_shadow_lines_prints_7_clean_lines_and_passes(self):
        self.drift = [{"key": "1712:status", "hour": self.hour(2, 5), "explained": True, "reason": "Keeper gap"},
                      {"key": "1713:release", "hour": self.hour(5, 20), "explained": True, "reason": "GitHub lag"}]
        code, printed = self.run_tool()
        want = [line(d) for d in DATES]
        want[1], want[4] = line(DATES[1], diffs=1), line(DATES[4], diffs=1)
        self.assertEqual((code, printed), (0, want))
        got = self.verdict(printed)
        self.assertEqual((got["pass"], got["clean_days"], got["missing_drills"]), (True, 7, []))

    def test_one_unexplained_line_in_the_middle_of_day_4_names_that_day_and_is_not_done(self):
        """The printed line carries the date and the count; the tool prints no ticket key (NOT pinned here, see the commit message)."""
        self.drift = [{"key": "1712:status", "hour": self.hour(4, 12)}]
        code, printed = self.run_tool()
        want = [line(d) for d in DATES]
        want[3] = line(DATES[3], diffs=1, unexplained=1, clean=False)
        self.assertEqual((code, printed), (1, want))
        got = self.verdict(printed)
        self.assertEqual((got["pass"], got["clean_days"]), (False, 3))      # days 5, 6, 7 only: the count restarted at day 4

    def test_a_day_with_23_runs_or_a_run_with_exit_1_is_not_clean_and_never_a_pass_with_an_empty_drift_log(self):
        del self.runs[2 * 24 + 9]                                                    # day 3: 09:07 missing (23 runs)
        code, printed = self.run_tool()
        want = [line(d) for d in DATES]
        want[2] = line(DATES[2], runs=23, clean=False)
        self.assertEqual((code, printed), (1, want))
        self.assertEqual(self.verdict(printed)["pass"], False)
        self.runs.insert(2 * 24 + 9, {"now": self.first + (2 * 24 + 9) * H + 420, "exit": 1})      # the run is there but failed
        self.assertEqual(self.run_tool(), (1, want))
        self.runs[2 * 24 + 9]["exit"] = 0                                            # the missing run restored: a pass again
        self.assertEqual(self.run_tool(), (0, [line(d) for d in DATES]))

    def test_a_runs_file_that_is_empty_torn_or_not_given_never_gives_a_clean_day(self):
        code, printed = self.run_tool(runs_path=self.write("empty.jsonl", []))
        self.assertEqual((code, printed), (1, [line(d, runs=0, clean=False) for d in DATES]))
        code, printed = self.run_tool(runs_path=None)
        self.assertEqual((code, printed), (1, [line(d, runs="not checked", clean=False) for d in DATES]))
        Path(self.dir.name, "torn.jsonl").write_text(json.dumps(self.runs[0]) + "\n" + '{"now": 17')      # last line cut off
        self.assertEqual(self.run_tool(runs_path=str(Path(self.dir.name, "torn.jsonl"))), (2, []))
        self.assertEqual(self.run_tool(runs_path=str(Path(self.dir.name, "none.jsonl"))), (2, []))

    def test_an_unexplained_line_on_the_8th_day_back_is_outside_the_7_day_window(self):
        self.drift = [{"key": "1712:status", "hour": (self.first - 3 * H) // H}]      # 30-11 21:xx
        code, printed = self.run_tool()
        self.assertEqual((code, printed), (0, [line(d) for d in DATES]))


if __name__ == "__main__":
    unittest.main()
