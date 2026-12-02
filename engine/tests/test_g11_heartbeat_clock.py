"""Row 1964 (G11, follow-up of Row 1943): a test that runs tools/heartbeat_check.py against the REAL clock stamps its beats from the real clock when it writes them, never from the module-level NOW taken at import."""
import ast
import time
import unittest
from pathlib import Path
from unittest import mock

import test_g11_heartbeat_hardening as hard
from bifrost import heartbeat

SRC = Path(hard.__file__).read_text()
OLD = "test_tool_exits_2_not_checked_for_a_bad_file"


def run_old_test(stale_by):
    """Run the ONE existing tool test (through a TestCase instance) with the module NOW made `stale_by` s old."""
    with mock.patch.object(hard, "NOW", int(time.time()) - stale_by):
        res = unittest.TestResult()
        hard.Hardening(OLD).run(res)
    return res


class FreshClock(hard.Base):
    def test_a_good_file_passes_when_the_module_clock_is_ten_minutes_old(self):
        res = run_old_test(600)
        self.assertEqual((res.testsRun, res.errors, res.failures), (1, [], []))

    def test_the_120_second_limit_is_exact_through_the_tool(self):
        # the limit of feed_events is 2 x 60 s = 120 s; margins of 20 s and 30 s (not 119/121) so test-run drift cannot flip a result; no sleep
        self.assertEqual(heartbeat.LATE_AFTER * heartbeat.JOBS["feed_events"]["interval"], 120)
        for age, code in ((100, 0), (150, 1)):
            now = int(time.time())
            self.put("".join(hard.line(j, now - (age if j == "feed_events" else 5)) for j in heartbeat.JOBS))
            r = self.tool()
            self.assertEqual(r.returncode, code, (age, r.stdout))
            self.assertEqual("feed_events" in r.stdout, code == 1, r.stdout)

    def test_the_hostile_cases_of_the_old_test_still_give_exit_2(self):
        fn = next(n for n in ast.walk(ast.parse(SRC)) if isinstance(n, ast.FunctionDef) and n.name == OLD)
        cases = next(a.value for a in ast.walk(fn) if isinstance(a, ast.Assign) and a.targets[0].id == "cases")
        self.assertEqual(len(cases.elts), 7)
        self.assertIn("heartbeat_check NOT CHECKED: heartbeat file unreadable", SRC)
        res = run_old_test(600)        # all 7 cases are run by the test itself, with a stale module clock
        self.assertEqual((res.errors, res.failures), ([], []))

    def test_only_one_test_runs_the_tool_against_the_module_clock(self):
        users = [n.name for n in ast.walk(ast.parse(SRC)) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")
                 and any(isinstance(c, ast.Call) and ast.unparse(c.func) == "self.tool" for c in ast.walk(n))]
        self.assertEqual(users, [OLD])

    def test_honesty_the_other_tests_are_unedited(self):
        # without a base copy the text of the other tests cannot be compared here (honesty_check does that against origin/main): this checks the 10 names and that nothing is skipped
        tree = ast.parse(SRC)
        names = sorted(n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"))
        self.assertEqual(len(names), 10)
        self.assertIn(OLD, names)
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and any("skip" in ast.unparse(d) for d in n.decorator_list)])
        self.assertNotIn("skipTest", SRC)


if __name__ == "__main__":
    unittest.main()
