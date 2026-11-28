"""P5-11: until the hold on P9a is lifted, READY_FOR_QA and pre-CI results come from a recorded fixture stream. The stream here is a fixed list of steps (what the
done signal says, what the pre-CI record folder holds, what the scan says), played in order through the real exit command (bifrost.build.main) on a scratch ledger.
Two plays of the same stream give the same answers. No network, no clock (--now is given), no sleep, nothing reads GitHub."""
import contextlib
import io
import json
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A, B, BASE = "a" * 40, "b" * 40, "c" * 40
NAMED = ["tests/test_a.py::test_one", "tests/test_a.py::test_two"]

# each step: the done signal, the pre-CI records on disk {head: result}, the scan result, and the answer the exit command must give: (exit code, failing checks)
STREAM = [
    {"signal": {"head": A, "pr": 2500, "ticket": "1712"}, "pre_ci": {}, "scan": "clean", "want": (1, ["pre_ci_green"])},
    {"signal": {"head": A, "pr": 2500, "ticket": "1712"}, "pre_ci": {B: "pass"}, "scan": "clean", "want": (1, ["pre_ci_green"])},
    {"signal": {"head": A, "pr": 2500, "ticket": "1712"}, "pre_ci": {A: "fail"}, "scan": "clean", "want": (1, ["pre_ci_green"])},
    {"signal": {"head": B, "pr": 2500, "ticket": "1712"}, "pre_ci": {A: "pass"}, "scan": "clean", "want": (1, ["done_signal"])},
    {"signal": {"head": A, "pr": 2500, "ticket": "1712"}, "pre_ci": {A: "pass"}, "scan": "dirty", "want": (1, ["scan_clean"])},
    {"signal": {"head": A, "pr": 2500, "ticket": "1712"}, "pre_ci": {A: "pass"}, "scan": "clean", "want": (0, [])},
]


class RecordedStream(unittest.TestCase):
    def setUp(self):
        from bifrost import build, dume
        self.build, self.dume = build, dume

    def play(self, steps):
        """Play the steps on a fresh scratch ledger. -> [(exit code, result, failing checks, printed envelopes)]."""
        got = []
        with tempfile.TemporaryDirectory(prefix="p5-11-") as d:
            gw = self.dume.Gateway(os.path.join(d, "ledger.db"), now=lambda: T0)
            self.addCleanup(gw.close)
            for n, step in enumerate(steps, 1):
                folder = os.path.join(d, "pre-ci-%d" % n)
                os.mkdir(folder)
                for head, result in step["pre_ci"].items():
                    Path(folder, head + ".json").write_text(json.dumps({"head": head, "result": result}))
                facts = {"ticket": "1712", "head": A, "base_sha": BASE, "ready_for_qa": step["signal"], "named_tests": NAMED, "tests_in_change": NAMED,
                         "base_run": {"sha": BASE, "results": {t: "fail" for t in NAMED}}, "scan": {"head": A, "result": step["scan"]}}
                path = os.path.join(d, "facts-%d.json" % n)
                Path(path).write_text(json.dumps(facts))
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = self.build.main([os.path.join(d, "ledger.db"), "exit", path, "--pre-ci", folder, "--now", str(T0 + n)])
                envs = [json.loads(x) for x in out.getvalue().splitlines() if x.startswith("{")]
                body = envs[0]["event"]
                got.append((code, body["result"], [x["check"] for x in body["failing"]], envs))
        return got

    def test_p5_11_the_stream_drives_the_exit_to_the_recorded_answers(self):
        shut = AssertionError("read live")
        with mock.patch.object(socket, "socket", side_effect=shut), mock.patch.object(socket, "create_connection", side_effect=shut):
            got = self.play(STREAM)
        self.assertEqual([(c, f) for c, _, f, _ in got], [s["want"] for s in STREAM])
        self.assertEqual([r for _, r, _, _ in got], ["fail"] * 5 + ["pass"])

    def test_p5_11_two_plays_of_the_stream_end_in_the_same_envelopes(self):
        first, second = self.play(STREAM), self.play(STREAM)
        self.assertEqual([x[3] for x in first], [x[3] for x in second])
        self.assertEqual(first[-1][3][0]["event"]["kind"], "BUILD_EXIT_CHECKED")
        self.assertEqual(first[-1][3][0]["result"], "pass")

    def test_p5_11_a_record_of_another_head_in_the_file_of_this_head_is_not_this_heads_result(self):
        from bifrost import build
        with tempfile.TemporaryDirectory() as d:
            Path(d, A + ".json").write_text(json.dumps({"head": B, "result": "pass"}))
            self.assertIsNone(build.pre_ci_record(d, A))
            Path(d, A + ".json").write_text(json.dumps({"head": A, "result": "pass"}))
            self.assertEqual(build.pre_ci_record(d, A), {"head": A, "result": "pass"})
            Path(d, A[:39] + ".json").write_text(json.dumps({"head": A[:39], "result": "pass"}))
            self.assertIsNone(build.pre_ci_record(d, A[:39]))                                    # a head is the full sha

    def test_p5_11_a_fact_of_another_head_given_straight_to_the_check_is_refused(self):
        facts = {"ticket": "1712", "head": A, "base_sha": BASE, "ready_for_qa": {"head": A, "pr": 2500, "ticket": "1712"}, "named_tests": NAMED,
                 "tests_in_change": NAMED, "base_run": {"sha": BASE, "results": {t: "fail" for t in NAMED}}, "pre_ci": {"head": A, "result": "pass"},
                 "scan": {"head": A, "result": "clean"}}
        self.assertEqual(self.build.exit_check(facts)["result"], "pass")
        got = self.build.exit_check(dict(facts, pre_ci={"head": B, "result": "pass"}))
        self.assertEqual([x["check"] for x in got["failing"]], ["pre_ci_green"])

    def test_p5_11_a_pre_ci_result_that_is_not_pass_never_passes(self):
        for result in ("fail", "running", "error", None, "PASS", ""):
            got = self.play([dict(STREAM[-1], pre_ci={A: result})])
            self.assertEqual((got[0][0], got[0][2]), (1, ["pre_ci_green"]), result)

    def test_p5_11_a_record_file_that_is_not_an_object_is_no_record(self):
        from bifrost import build
        for text in ("[]", '["head"]', '"%s"' % A, "7", "null", "true", "{"):
            with tempfile.TemporaryDirectory() as d:
                Path(d, A + ".json").write_text(text)
                self.assertIsNone(build.pre_ci_record(d, A), text)

    def test_p5_11_a_scan_of_another_head_is_not_a_scan_of_this_head(self):
        facts = {"ticket": "1712", "head": A, "base_sha": BASE, "ready_for_qa": {"head": A, "pr": 2500, "ticket": "1712"}, "named_tests": NAMED,
                 "tests_in_change": NAMED, "base_run": {"sha": BASE, "results": {t: "fail" for t in NAMED}}, "pre_ci": {"head": A, "result": "pass"},
                 "scan": {"head": A, "result": "clean"}}
        self.assertEqual(self.build.exit_check(facts)["result"], "pass")
        got = self.build.exit_check(dict(facts, scan={"head": B, "result": "clean"}))
        self.assertEqual([x["check"] for x in got["failing"]], ["scan_clean"])
        self.assertIn("no scan result for this head", got["failing"][0]["why"])
        got = self.build.exit_check(dict(facts, scan={"result": "clean"}))
        self.assertEqual([x["check"] for x in got["failing"]], ["scan_clean"])


if __name__ == "__main__":
    unittest.main()
