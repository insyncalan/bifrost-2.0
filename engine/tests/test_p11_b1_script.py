"""P11 step B1 pre-flight as a command: `cutover_day.py b1-preflight` (checks of docs/p11-cutover/b1-preflight.md). The repo it reads is a temp folder made here
(real files, a stub clean-days tool, stub test files); ledgers are made with the repo's own bifrost.dume Gateway. Nothing is read from a box, no sleep.
Run: cd engine && python3 -m unittest tests.test_p11_b1_script"""
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tools"))

STUB_CLEAN = """import json, sys
cfg = json.load(open(__file__.replace("clean_days_check.py", "stub_clean.json")))
for i in range(cfg.get("lines", 7)):
    print(json.dumps({"date": "2026-11-%02d" % (i + 1), "diffs": cfg["diffs"] if i == 0 else 0, "clean": cfg["clean"]}))
sys.exit(cfg["code"])
"""
STUB_CUTOVER = """import json, sys
n = len(json.load(open(sys.argv[2])))
print("dry run: %d rows, 0 refused, nothing written" % (n + int(open(__file__.replace("cutover.py", "off_by.txt")).read())))
"""
PASSING_TEST = "import unittest\nclass T(unittest.TestCase):\n    def test_the_copy_put_back(self):\n        pass\n"
FAILING_TEST = "import unittest\nclass T(unittest.TestCase):\n    def test_the_copy_put_back(self):\n        self.fail('x')\n"
PLAN = "Open question P11-Q1 | OPEN | a\nOpen question P11-Q2 | OPEN | b\n"
LINE = re.compile(r"^(PASS|FAIL|NOT CHECKED) (\d+) ", re.M)


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(Path(root).rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


class Base(unittest.TestCase):
    def setUp(self):
        import cutover_day
        from bifrost import dume
        self.tool, self.dume = cutover_day, dume
        tmp = tempfile.TemporaryDirectory(prefix="p11b1-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo, self.live, self.work = self.root / "repo", self.root / "live", self.root / "work"
        self.live.mkdir()
        self.put("engine/tools/clean_days_check.py", STUB_CLEAN)
        self.put("engine/tools/cutover_day.py", "# stub\n")
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 0, "diffs": 0, "clean": True}))
        self.put("docs/p11-cutover/steps.md", "# steps\n")
        self.put("docs/p9b-drift/done.json", json.dumps({"items": [{"id": "P9b-04", "passes": True}, {"id": "P9b-05", "passes": True}]}))
        self.put("docs/implementation-plan.md", PLAN)
        self.put("engine/tests/__init__.py", "")
        self.put("engine/tests/test_p11_clean_days.py", PASSING_TEST)
        self.put("engine/tests/test_p11_cutover_day.py", PASSING_TEST)
        self.put("engine/bifrost/__init__.py", "")
        self.put("engine/bifrost/cutover.py", STUB_CUTOVER)
        self.put("engine/bifrost/off_by.txt", "0")
        self.put("hourly.sh", "#!/bin/sh\nrun\nrc=$?\nprintf x\n")
        self.drift, self.runs, self.count = self.live / "drift.jsonl", self.live / "RUNS.jsonl", self.live / "active-sprint.json"
        self.drift.write_text("")
        self.runs.write_text('{"now": 1, "exit": 0}\n')
        self.count.write_text(json.dumps([{"row": i} for i in range(33)]))
        self.ledger = self.live / "ledger.db"
        gw = self.dume.Gateway(str(self.ledger), now=lambda: 1795000003)
        try:
            for i in (1, 2, 3):
                got = gw.append({"ticket": str(i), "seq": 1, "source": "engine", "source_id": "t-%d" % i, "event": {"kind": "TICKET_CREATED"}, "stage": 0,
                                 "actor": "dume-bot", "role": "Engine", "ts": 1795000000 + i})
                self.assertEqual(got["status"], "accepted", got)
        finally:
            gw.close()

    def put(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def run_b1(self, *extra, full=True, work=None):
        args = ["b1-preflight", "--repo", self.repo, "--work", work or self.work]
        if full:
            args += ["--drift-log", self.drift, "--runs", self.runs, "--until", "2026-11-07", "--count-file", self.count, "--ledger", self.ledger,
                     "--wrapper", self.repo / "hourly.sh"]
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = self.tool.main([str(a) for a in args + list(extra)])
            except SystemExit as e:
                code = e.code
        states = {int(n): s for s, n in LINE.findall(out.getvalue())}
        return code, states, out.getvalue()

    def only(self, n, want, *extra, full=True):
        code, states, out = self.run_b1(*extra, full=full)
        self.assertEqual(states.get(n), want, out)
        return code, states, out


class B1Preflight(Base):
    def test_everything_in_order_and_run_gives_fourteen_lines_all_pass_and_exit_0(self):
        code, states, out = self.run_b1("--run")
        self.assertEqual((code, sorted(states), set(states.values())), (0, list(range(1, 14)), {"PASS"}), out)
        self.assertIn("B1 PASSED", out)

    def test_dry_never_exits_0_because_check_9_needs_a_copy(self):
        code, states, out = self.run_b1()
        self.assertEqual((code, states[9]), (2, "NOT CHECKED"), out)
        self.assertEqual({n for n, s in states.items() if s != "PASS"}, {9}, out)
        self.assertIn("B1 NOT PASSED", out)

    def test_dry_writes_nothing_and_run_writes_only_under_work(self):
        before = tree(self.root)
        self.run_b1()
        self.assertEqual((tree(self.root), self.work.exists()), (before, False))
        self.run_b1("--run")
        after = tree(self.root)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith("work/")}, before)
        self.assertTrue(any(k.startswith("work/") for k in after))

    def test_a_work_folder_inside_the_ledger_folder_is_refused_exit_2(self):
        code, states, out = self.run_b1("--run", work=self.live / "w")
        self.assertEqual((code, states, (self.live / "w").exists()), (2, {}, False), out)
        self.assertIn("refused", out)

    def test_a_missing_ledger_file_is_refused_exit_2(self):
        self.ledger.unlink()
        code, states, out = self.run_b1("--run")
        self.assertEqual((code, states), (2, {}), out)
        self.assertIn("refused", out)
        self.assertIn("ledger.db", out)

    def test_check_1_a_missing_tool_file_fails(self):
        (self.repo / "docs/p11-cutover/steps.md").unlink()
        code, _, out = self.only(1, "FAIL")
        self.assertEqual(code, 1)
        self.assertIn("steps.md", out)

    def test_check_2_p9b_not_done_fails_and_unreadable_is_not_checked(self):
        self.put("docs/p9b-drift/done.json", json.dumps({"items": [{"id": "P9b-04", "passes": True}, {"id": "P9b-05", "passes": False}]}))
        self.only(2, "FAIL")
        self.put("docs/p9b-drift/done.json", json.dumps({"items": [{"id": "P9b-04", "passes": True}]}))
        self.only(2, "FAIL")
        self.put("docs/p9b-drift/done.json", "{not json")
        self.only(2, "NOT CHECKED")

    def test_check_3_files_missing_or_empty_runs_fail_and_not_given_is_not_checked(self):
        self.runs.write_text("")
        self.only(3, "FAIL")
        self.runs.unlink()
        self.only(3, "FAIL")
        self.runs.write_text("x\n")
        self.drift.unlink()
        self.only(3, "FAIL")
        self.only(3, "NOT CHECKED", full=False)

    def test_check_4_clean_days(self):
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 1, "diffs": 0, "clean": False}))
        self.only(4, "FAIL")
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 2, "diffs": 0, "clean": False}))
        self.only(4, "NOT CHECKED")
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 0, "diffs": 0, "clean": True, "lines": 6}))
        self.only(4, "FAIL")
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 0, "diffs": 0, "clean": False}))
        self.only(4, "FAIL")
        self.only(4, "NOT CHECKED", full=False)

    def test_check_4_a_tool_that_cannot_start_is_not_checked(self):
        (self.repo / "engine/tools/clean_days_check.py").unlink()
        self.only(4, "NOT CHECKED")

    def test_check_5_a_drift_difference_fails_even_when_the_tool_says_clean(self):
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 0, "diffs": 1, "clean": True}))
        self.only(5, "FAIL")
        self.only(4, "PASS")

    def test_check_5_is_not_checked_when_check_4_did_not_run(self):
        self.put("engine/tools/stub_clean.json", json.dumps({"code": 2, "diffs": 0, "clean": True}))
        self.only(5, "NOT CHECKED")

    def test_check_6_wrapper_without_the_rc_line_fails_and_not_given_is_not_checked(self):
        self.put("hourly.sh", "run\nprintf x\n")
        self.only(6, "FAIL")
        self.put("hourly.sh", "run\nrc=0\nprintf x\n")
        self.only(6, "FAIL")
        (self.repo / "hourly.sh").unlink()
        self.only(6, "NOT CHECKED")
        self.only(6, "NOT CHECKED", full=False)

    def test_check_7_import_dry(self):
        self.put("engine/bifrost/off_by.txt", "1")
        self.only(7, "FAIL")
        (self.repo / "engine/bifrost/cutover.py").unlink()
        _, _, out = self.only(7, "NOT CHECKED")
        self.assertIn("not on main", out)
        self.assertFalse(self.work.exists())

    def test_check_7_import_dry_writes_no_ledger(self):
        self.run_b1("--run")
        self.assertEqual([p.name for p in self.work.rglob("*.db")], ["ledger.db"])

    def test_check_8_drill_test_fails_when_it_fails_and_is_not_checked_when_it_is_not_there(self):
        self.put("engine/tests/test_p11_clean_days.py", FAILING_TEST)
        self.only(8, "FAIL")
        self.put("engine/tests/test_p11_clean_days.py", "import unittest\n")
        self.only(8, "NOT CHECKED")

    def test_check_9_and_10_are_dry_plans_without_run_and_need_the_ledger_and_count_file(self):
        self.only(10, "PASS")
        self.only(10, "NOT CHECKED", full=False)
        (self.live / "ledger.db.backup.jsonl").unlink()
        code, states, out = self.run_b1()
        self.assertEqual((code, states), (2, {}), out)

    def test_check_9_a_broken_copy_fails_under_run(self):
        (self.live / "ledger.db.backup.jsonl").write_text("")
        self.only(9, "FAIL", "--run")

    def test_check_11_count(self):
        _, _, out = self.only(11, "PASS")
        self.assertIn("33", out)
        self.count.write_text('"x"')
        self.only(11, "NOT CHECKED")
        self.count.unlink()
        self.only(11, "NOT CHECKED")
        self.only(11, "NOT CHECKED", full=False)

    def test_check_12_open_questions_need_two_open_lines(self):
        self.put("docs/implementation-plan.md", "Open question P11-Q1 | OPEN | a\n")
        self.only(12, "FAIL")
        self.put("docs/implementation-plan.md", "Open question P11-Q1 | OPEN | a\nOpen question P11-Q2 | ANSWERED | b\n")
        self.only(12, "FAIL")
        (self.repo / "docs/implementation-plan.md").unlink()
        self.only(12, "NOT CHECKED")

    def test_check_13_test_set(self):
        self.put("engine/tests/test_p11_cutover_day.py", FAILING_TEST)
        self.only(13, "FAIL")
        self.put("engine/tests/test_p11_cutover_day.py", "import nothing_here_xyz\n")
        self.only(13, "FAIL")

    def test_a_fail_beats_a_not_checked_in_the_exit_code(self):
        (self.repo / "docs/p11-cutover/steps.md").unlink()
        code, states, _ = self.run_b1()
        self.assertEqual((code, states[1], states[9]), (1, "FAIL", "NOT CHECKED"))

    def test_the_stop_line_names_the_checks_that_block_b2(self):
        self.count.unlink()
        _, _, out = self.run_b1("--run")
        self.assertIn("B1 NOT PASSED", out)
        self.assertRegex(out, r"B1 NOT PASSED.*\b11\b")

    def test_the_stop_line_names_check_7_when_only_the_import_dry_is_missing(self):
        (self.repo / "engine/bifrost/cutover.py").unlink()
        _, _, out = self.run_b1("--run")
        self.assertRegex(out, r"B1 NOT PASSED: check\(s\) 7 not PASS")

    def test_not_checked_checks_alone_give_exit_2_not_0(self):
        (self.repo / "hourly.sh").unlink()
        code, states, _ = self.run_b1("--run")
        self.assertEqual((code, [n for n, s in states.items() if s != "PASS"]), (2, [6]))

    def test_a_check_other_than_4_7_9_11_does_not_block_the_stop_line(self):
        (self.repo / "hourly.sh").unlink()
        code, _, out = self.run_b1("--run")
        self.assertEqual(code, 2)
        self.assertIn("B1 PASSED", out.replace("NOT PASSED", ""))
        self.assertIn("not every check passed", out)

    def test_a_dry_run_writes_no_pycache_or_pyc_outside_work(self):
        def files():
            return {str(p.relative_to(self.root)) for p in self.root.rglob("*") if "__pycache__" in p.parts or p.suffix == ".pyc"}
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        seen = []
        real = subprocess.run

        def spy(argv, *a, **kw):
            seen.append((list(argv), (kw.get("env") or {}).get("PYTHONDONTWRITEBYTECODE")))
            return real(argv, *a, **kw)
        before = files()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(self.tool.subprocess, "run", spy):
            code, states, out = self.run_b1()
        self.assertEqual(files() - before, set(), out)
        python_runs = [(argv, flag) for argv, flag in seen if "bifrost.dume" not in argv and ("-m" in argv or any(x.endswith("clean_days_check.py") for x in argv))]
        self.assertEqual(len(python_runs), 4, python_runs)
        for argv, flag in python_runs:
            self.assertEqual((argv[1], flag), ("-B", "1"), argv)

    def test_unittest_state_needs_at_least_one_test_run(self):
        st = self.tool._unittest_state
        self.assertEqual(st((0, "", "Ran 1 test in 0.001s\n\nOK\n"))[0], "PASS")
        self.assertEqual(st((0, "", "Ran 3 tests in 0.001s\n\nOK\n"))[0], "PASS")
        state, detail = st((0, "", "Ran 0 tests in 0.000s\n\nOK\n"))
        self.assertEqual((state, detail), ("NOT CHECKED", "exit 0, Ran 0 tests"))
        state, detail = st((0, "", "OK\n"))
        self.assertEqual((state, detail), ("NOT CHECKED", "exit 0, no Ran line"))

    def test_the_command_has_no_apply_flag(self):
        code, _, _ = self.run_b1("--apply")
        self.assertEqual(code, 2)
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = self.tool.main(["b1-preflight", "--repo", str(self.repo), "--work", str(self.work), "--apply"])
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments: --apply", err.getvalue())
        self.assertNotIn("invalid choice", err.getvalue())


STUB_CUTOVER_EXIT = """import json, sys
n = len(json.load(open(sys.argv[2])))
{line}sys.exit({code})
"""


class B1Review(Base):
    def stub7(self, code, dry=True):
        line = 'print("dry run: %d rows, 0 refused, nothing written" % n)\n' if dry else 'print("something else")\n'
        self.put("engine/bifrost/cutover.py", STUB_CUTOVER_EXIT.format(line=line, code=code))

    def test_check_7_exit_code_and_dry_line_both_decide(self):
        for code, dry, want in ((0, True, "PASS"), (1, True, "FAIL"), (2, True, "NOT CHECKED"), (1, False, "FAIL"), (2, False, "NOT CHECKED"), (0, False, "NOT CHECKED")):
            self.stub7(code, dry)
            self.only(7, want)

    def test_unittest_state_exit_1_counts_as_failed_only_with_the_word_FAILED(self):
        st = self.tool._unittest_state
        self.assertEqual(st((1, "", "Ran 2 tests in 0.1s\n\nFAILED (failures=1)\n"))[0], "FAIL")
        self.assertEqual(st((1, "", "Traceback\nImportError: x\n"))[0], "NOT CHECKED")
        self.assertEqual(st((1, "", "Ran 2 tests in 0.1s\n\nOK\n"))[0], "NOT CHECKED")
        self.assertEqual(st((2, "", "FAILED\n"))[0], "NOT CHECKED")
        self.assertEqual(st(None)[0], "NOT CHECKED")

    def test_check_10_follows_the_b5_check_exit_code_and_needs_a_row_count(self):
        for code, want in ((0, "PASS"), (1, "FAIL"), (2, "NOT CHECKED")):
            with mock.patch.object(self.tool, "b5_check", lambda ns, c=code: c):
                self.only(10, want)
        self.count.unlink()
        self.only(10, "NOT CHECKED")

    def test_check_12_a_closed_line_that_says_open_in_its_text_fails(self):
        self.put("docs/implementation-plan.md", "Open question P11-Q1 | OPEN | a\nOpen question P11-Q2 | CLOSED | was OPEN until the 5th\n")
        self.only(12, "FAIL")
        self.put("docs/implementation-plan.md", "Open question P11-Q1 | OPEN | a\nOpen question P11-Q2 | OPEN | b\n")
        self.only(12, "PASS")

    def test_every_flag_of_every_want_list_is_needed(self):
        full = {"--drift-log": self.drift, "--runs": self.runs, "--until": "2026-11-07", "--count-file": self.count, "--wrapper": self.repo / "hourly.sh"}
        for n, flags in ((3, ("--drift-log", "--runs")), (4, ("--drift-log", "--runs", "--until")), (6, ("--wrapper",)), (11, ("--count-file",))):
            for gone in flags:
                args = ["b1-preflight", "--repo", self.repo, "--work", self.work]
                for k, v in full.items():
                    if k != gone:
                        args += [k, v]
                out, err = io.StringIO(), io.StringIO()
                with redirect_stdout(out), redirect_stderr(err):
                    self.tool.main([str(x) for x in args])
                states = {int(m): s for s, m in LINE.findall(out.getvalue())}
                self.assertEqual(states.get(n), "NOT CHECKED", (n, gone, out.getvalue(), err.getvalue()))
                line = [x for x in out.getvalue().splitlines() if x.startswith("NOT CHECKED %d " % n)][0]
                self.assertIn("not given: " + gone, line)


if __name__ == "__main__":
    unittest.main()
