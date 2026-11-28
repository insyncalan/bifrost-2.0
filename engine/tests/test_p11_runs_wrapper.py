"""P11 step A1 / B1: engine/tools/hourly_run.sh runs a command, keeps its exit code first, and appends one JSON line {"now": seconds, "exit": rc} to the RUNS file
that tools/clean_days_check.py reads (docs/p11-cutover/steps.md A1). Scratch files only; nothing here touches a box, a cron or a ledger.
Run: cd engine && python3 -m unittest tests.test_p11_runs_wrapper"""
import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "hourly_run.sh"


def run(*args):
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=30)


class RunsWrapper(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p11-runs-")
        self.addCleanup(self.dir.cleanup)
        self.runs = Path(self.dir.name) / "runs.jsonl"

    def lines(self):
        return [json.loads(l) for l in self.runs.read_text().splitlines()]

    def test_a_failed_command_is_recorded_with_its_own_exit_not_the_exit_of_date(self):
        before = int(time.time())
        r = run(str(self.runs), "--", "bash", "-c", "exit 3")
        self.assertEqual(r.returncode, 3)
        (line,) = self.lines()
        self.assertEqual(line["exit"], 3)
        self.assertTrue(before <= line["now"] <= int(time.time()))
        self.assertIsInstance(line["now"], int)

    def test_a_good_command_is_exit_0_and_lines_are_appended(self):
        self.assertEqual(run(str(self.runs), "--", "true").returncode, 0)
        self.assertEqual(run(str(self.runs), "--", "false").returncode, 1)
        self.assertEqual([l["exit"] for l in self.lines()], [0, 1])

    def test_the_commands_output_is_passed_through(self):
        r = run(str(self.runs), "--", "echo", "hello")
        self.assertIn("hello", r.stdout)

    def test_a_command_that_cannot_start_is_recorded_not_exit_0(self):
        r = run(str(self.runs), "--", "/no/such/command-p11")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotEqual(self.lines()[0]["exit"], 0)

    def test_bad_arguments_write_nothing_and_exit_2(self):
        for args in ([], [str(self.runs)], [str(self.runs), "true"], [str(self.runs), "--"]):
            r = run(*args)
            self.assertEqual(r.returncode, 2, args)
        self.assertFalse(self.runs.exists())

    def test_second_argument_not_dashdash_is_usage_exit_2_and_command_not_run(self):
        marker = Path(self.dir.name) / "ran"
        r = run(str(self.runs), "-x", "touch", str(marker))
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage: hourly_run.sh", r.stderr)
        self.assertFalse(marker.exists())
        self.assertFalse(self.runs.exists())

    def test_a_runs_file_that_cannot_be_written_is_exit_2_and_the_command_is_not_run(self):
        marker = Path(self.dir.name) / "ran"
        r = run(str(Path(self.dir.name) / "no-folder" / "runs.jsonl"), "--", "touch", str(marker))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(marker.exists())

    def test_the_lines_are_what_clean_days_check_reads(self):
        run(str(self.runs), "--", "true")
        drift = Path(self.dir.name) / "drift.jsonl"
        drift.write_text("")
        r = subprocess.run(["python3", str(SCRIPT.parent / "clean_days_check.py"), "--drift-log", str(drift), "--runs", str(self.runs),
                            "--until", time.strftime("%Y-%m-%d", time.gmtime())], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 2, r.stderr)           # lines parsed (one run is not seven clean days: exit 1)


if __name__ == "__main__":
    unittest.main()
