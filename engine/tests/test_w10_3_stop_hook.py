"""W10-3: the Stop hook blocks a stop while pre-CI fails and names what failed (functional); it allows the 9th stop and anything not checked (regression)."""
import io
import json
import os
import sys
import tempfile
import subprocess
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import stop_hook_install as inst  # noqa: E402
import stop_hook_pre_ci as h  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "pre_ci"
TOOLS = Path(__file__).resolve().parents[2] / "tools"


class StopHook(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.state = os.path.join(d.name, "state")
        os.mkdir(self.state)

    def fake(self, code, out="", sleep=0):
        self.n = getattr(self, "n", 0) + 1
        p = os.path.join(self.dir, f"fake{self.n}.py")
        Path(p).write_text(f"import sys, time\ntime.sleep({sleep})\nprint({out!r})\nsys.exit({code})\n")
        return f"{sys.executable} {p}"

    def run_hook(self, cmd, sid="s1", timeout=30, active=True):
        out, err = io.StringIO(), io.StringIO()
        hook = {"session_id": sid, "hook_event_name": "Stop", "stop_hook_active": active}
        code = h.main(["--cmd", cmd, "--state", self.state, "--timeout", str(timeout)], stdin=io.StringIO(json.dumps(hook)), stdout=out, stderr=err)
        return code, out.getvalue(), err.getvalue()

    def test_a_failing_step_blocks_the_stop_and_the_reason_names_it(self):
        code, out, err = self.run_hook(self.fake(1, "FAIL named_tests: tests/test_x.py::test_a"))
        self.assertEqual(code, 0)
        got = json.loads(out)
        self.assertEqual(got["decision"], "block")
        self.assertIn("FAIL named_tests: tests/test_x.py::test_a", got["reason"])
        self.assertIn("block 1 of 8", got["reason"])

    def test_a_crash_with_a_traceback_is_not_checked_and_every_fail_line_is_named(self):
        code, out, err = self.run_hook(self.fake(1, "Traceback (most recent call last):\n  File x\nValueError: boom"))
        self.assertEqual((code, out, "no FAIL line" in err), (0, "", True))
        many = "\n".join(f"FAIL step{i}" for i in range(40)) + "\nsummary line"
        reason = json.loads(self.run_hook(self.fake(1, many))[1])["reason"]
        self.assertTrue(all(f"FAIL step{i}" in reason for i in range(40)))

    def test_a_green_run_allows_and_resets_the_count(self):
        self.run_hook(self.fake(1, "FAIL x"))
        self.run_hook(self.fake(1, "FAIL x"))
        self.assertEqual(self.run_hook(self.fake(0, "ok"))[1], "")
        self.assertIn("block 1 of 8", json.loads(self.run_hook(self.fake(1, "FAIL x"))[1])["reason"])

    def test_the_ninth_stop_is_allowed_with_a_note_and_the_count_is_per_session(self):
        cmd = self.fake(1, "FAIL x")
        for i in range(8):
            self.assertEqual(json.loads(self.run_hook(cmd)[1])["decision"], "block", i)
        code, out, err = self.run_hook(cmd)
        self.assertEqual((out, "stop allowed after 8 blocks" in err), ("", True))
        self.assertIn("block 1 of 8", json.loads(self.run_hook(cmd, sid="s2")[1])["reason"])

    def test_a_stop_that_is_not_a_continuation_starts_a_new_count(self):
        cmd = self.fake(1, "FAIL x")
        for _ in range(3):
            self.run_hook(cmd)
        self.assertIn("block 1 of 8", json.loads(self.run_hook(cmd, active=False)[1])["reason"])
        self.assertIn("block 2 of 8", json.loads(self.run_hook(cmd)[1])["reason"])

    def test_exit_2_a_timeout_a_missing_command_and_bad_input_are_not_checked_and_never_block(self):
        for cmd, kw in ((self.fake(2, "boom"), {}), (self.fake(0, "", sleep=3), {"timeout": 1}), ("/nonexistent/pre_ci", {}), ("", {})):
            code, out, err = self.run_hook(cmd, **kw)
            self.assertEqual((code, out, "not checked" in err), (0, "", True), cmd)
        for bad in ("not json", json.dumps({"session_id": "../x"}), json.dumps({})):
            err = io.StringIO()
            out = io.StringIO()
            h.main(["--cmd", self.fake(1, "FAIL"), "--state", self.state], stdin=io.StringIO(bad), stdout=out, stderr=err)
            self.assertEqual((out.getvalue(), "not checked" in err.getvalue()), ("", True), bad)


class EndToEnd(unittest.TestCase):
    """The script as the hook runs it: a process, the hook JSON on stdin, a pre_ci.py fixture as the command."""

    def hook(self, fixture, state, active=True):
        cmd = f"{sys.executable} {FX / fixture}"
        return subprocess.run([sys.executable, str(TOOLS / "stop_hook_pre_ci.py"), "--cmd", cmd, "--state", state], input=json.dumps({"session_id": "e2e", "hook_event_name": "Stop", "stop_hook_active": active}),
                              capture_output=True, text=True, timeout=60)

    def test_a_failing_fixture_blocks_naming_its_steps_and_a_green_one_passes(self):
        with tempfile.TemporaryDirectory() as state:
            bad = self.hook("failing_pre_ci.py", state)
            self.assertEqual(bad.returncode, 0)
            got = json.loads(bad.stdout)
            self.assertEqual(got["decision"], "block")
            self.assertIn("FAIL named_tests tests/test_x.py::test_a", got["reason"])
            self.assertIn("FAIL compile_py39", got["reason"])
            ok = self.hook("green_pre_ci.py", state)
            self.assertEqual((ok.returncode, ok.stdout), (0, ""))


class Install(unittest.TestCase):
    def test_the_hook_is_added_once_and_other_settings_are_kept(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            Path(f).write_text(json.dumps({"permissions": {"allow": ["Bash(ls)"]}, "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "other"}]}]}}))
            for _ in range(2):
                out = io.StringIO()
                self.assertEqual(inst.main(["--settings", f, "--pre-ci", "python3 pre_ci.py", "--apply"], stdout=out), 0)
            cfg = json.loads(Path(f).read_text())
            self.assertEqual(cfg["permissions"], {"allow": ["Bash(ls)"]})
            cmds = [h["command"] for g in cfg["hooks"]["Stop"] for h in g["hooks"]]
            self.assertEqual((len(cmds), cmds[0], "stop_hook_pre_ci.py" in cmds[1]), (2, "other", True))
            self.assertEqual(cfg["hooks"]["Stop"][1]["hooks"][0]["type"], "command")

    def test_a_dry_run_writes_nothing_and_a_bad_settings_file_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "settings.json")
            out = io.StringIO()
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x"], stdout=out), 0)
            self.assertEqual((os.path.exists(f), "Stop" in out.getvalue()), (False, True))
            Path(f).write_text("[1]")
            err = io.StringIO()
            self.assertEqual(inst.main(["--settings", f, "--pre-ci", "x", "--apply"], stderr=err), 2)
            self.assertEqual(Path(f).read_text(), "[1]")


if __name__ == "__main__":
    unittest.main()
