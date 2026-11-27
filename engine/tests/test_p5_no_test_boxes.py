"""P5 plan boxes that had no test: P5-10 (CI is not part of the Build exit) and P5-11 (the build checks take their facts from what they are given: a recorded
fixture stream while P9a is held). Fixtures only: no network, no ledger."""
import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
HEAD = "a" * 40
FIVE = {"done_signal", "named_tests_in_change", "tests_first", "pre_ci_green", "scan_clean"}


def exit_facts(**change):
    named = ["tests/test_a.py::test_one"]
    f = {"ticket": "1712", "head": HEAD, "base_sha": "c" * 40, "ready_for_qa": {"head": HEAD, "pr": 2500, "ticket": "1712"}, "named_tests": named,
         "tests_in_change": list(named), "base_run": {"sha": "c" * 40, "results": {t: "fail" for t in named}}, "pre_ci": {"head": HEAD, "result": "pass"},
         "scan": {"head": HEAD, "result": "clean"}}
    f.update(change)
    return f


class NoCiAtBuildExit(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def test_p5_10_the_exit_check_has_five_checks_and_none_is_ci(self):
        got = self.build.exit_check(exit_facts(done_check=None, ready_for_qa=None, named_tests=[], pre_ci=None, scan=None, tests_in_change=[], base_run=None))
        self.assertEqual({x["check"] for x in got["failing"]}, FIVE)
        self.assertEqual(len(got["failing"]), 5)

    def test_p5_10_a_head_with_no_ci_fact_passes_the_exit_and_a_failed_ci_fact_does_not_change_the_answer(self):
        self.assertEqual(self.build.exit_check(exit_facts())["result"], "pass")
        for ci in (None, {"head": HEAD, "result": "fail"}, {"head": HEAD, "result": "running"}):
            self.assertEqual(self.build.exit_check(exit_facts(ci=ci, github_ci=ci))["result"], "pass", ci)

    def test_p5_10_the_exit_check_starts_nothing(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("started a process")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started a process")):
            self.assertEqual(self.build.exit_check(exit_facts())["result"], "pass")


class FactsFromTheFixture(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def test_p5_11_the_checks_run_with_the_network_the_ledger_and_processes_shut(self):
        shut = AssertionError("read live")
        with mock.patch.object(socket, "socket", side_effect=shut), mock.patch.object(socket, "create_connection", side_effect=shut), \
                mock.patch.object(sqlite3, "connect", side_effect=shut), mock.patch.object(subprocess, "run", side_effect=shut), \
                mock.patch.object(subprocess, "Popen", side_effect=shut):
            self.assertEqual(self.build.exit_check(exit_facts())["result"], "pass")
            self.assertEqual(self.build.exit_check(exit_facts(pre_ci={"head": "b" * 40, "result": "pass"}))["result"], "fail")
            with tempfile.TemporaryDirectory() as d:
                Path(d, f"{HEAD}.json").write_text(json.dumps({"head": HEAD, "result": "pass"}))
                rec = self.build.pre_ci_record(d, HEAD)
                self.assertEqual(self.build.exit_check(exit_facts(pre_ci=rec))["result"], "pass")
                self.assertIsNone(self.build.pre_ci_record(d, "d" * 40))

    def test_p5_11_the_pre_ci_result_is_what_the_fixture_says_and_nothing_else(self):
        for result, want in (("pass", "pass"), ("fail", "fail"), (None, "fail")):
            got = self.build.exit_check(exit_facts(pre_ci={"head": HEAD, "result": result}))
            self.assertEqual(got["result"], want)

    def test_p5_11_the_build_module_imports_no_network_client(self):
        src = (ENGINE / "bifrost" / "build.py").read_text(encoding="utf-8")
        for word in ("urllib", "requests", "http.client", "import socket", "aiohttp"):
            self.assertNotIn(word, src)


if __name__ == "__main__":
    unittest.main()
