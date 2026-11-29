"""W10-3 dry run of the loop cap (regression pins): the attempt counter file, the count at each block, the count held at 8 after the cap, a green run after the cap, not-checked
stops leaving the count alone, a damaged counter file reading as 0, and the allow note naming the failing steps. Each test drives the hook as the real script does (hook JSON in, decision out)."""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import stop_hook_pre_ci as h  # noqa: E402


class LoopCapDryRun(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.state = os.path.join(d.name, "state")
        os.mkdir(self.state)
        self.n = 0

    def fake(self, code, out=""):
        self.n += 1
        p = os.path.join(self.dir, f"fake{self.n}.py")
        Path(p).write_text(f"import sys\nprint({out!r})\nsys.exit({code})\n")
        return f"{sys.executable} {p}"

    def run_hook(self, cmd, sid="s1", active=True):
        out, err = io.StringIO(), io.StringIO()
        hook = {"session_id": sid, "hook_event_name": "Stop", "stop_hook_active": active}
        h.main(["--cmd", cmd, "--state", self.state], stdin=io.StringIO(json.dumps(hook)), stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def counter(self, sid="s1"):
        return Path(self.state, f"{sid}.count").read_text()

    def test_the_counter_file_is_one_per_session_and_holds_the_blocks_so_far(self):
        cmd = self.fake(1, "FAIL x")
        for i in range(1, 4):
            self.run_hook(cmd)
            self.assertEqual(self.counter(), str(i))
        self.run_hook(cmd, sid="s2")
        self.assertEqual((self.counter("s2"), self.counter()), ("1", "3"))
        self.assertEqual(sorted(os.listdir(self.state)), ["s1.count", "s2.count"])

    def test_the_eighth_block_says_8_of_8_and_the_count_stays_at_8_for_every_later_stop(self):
        cmd = self.fake(1, "FAIL x")
        reasons = [json.loads(self.run_hook(cmd)[0])["reason"] for _ in range(8)]
        self.assertIn("block 8 of 8", reasons[-1])
        for _ in range(3):
            out, err = self.run_hook(cmd)
            self.assertEqual((out, "stop allowed after 8 blocks" in err, self.counter()), ("", True, "8"))

    def test_the_note_after_the_cap_names_every_failing_step(self):
        cmd = self.fake(1, "FAIL compile_py39\nFAIL named_tests tests/test_x.py::test_a")
        for _ in range(8):
            self.run_hook(cmd)
        out, err = self.run_hook(cmd)
        self.assertEqual(out, "")
        self.assertIn("FAIL compile_py39", err)
        self.assertIn("FAIL named_tests tests/test_x.py::test_a", err)

    def test_a_green_run_after_the_cap_resets_so_the_next_failure_blocks_again(self):
        bad = self.fake(1, "FAIL x")
        for _ in range(9):
            self.run_hook(bad)
        self.assertEqual(self.run_hook(self.fake(0, "ok")), ("", ""))
        self.assertEqual(self.counter(), "0")
        self.assertIn("block 1 of 8", json.loads(self.run_hook(bad)[0])["reason"])

    def test_a_not_checked_stop_neither_counts_nor_resets(self):
        bad = self.fake(1, "FAIL x")
        for _ in range(3):
            self.run_hook(bad)
        for cmd in (self.fake(2, "boom"), self.fake(1, "Traceback"), "/nonexistent/pre_ci"):
            out, err = self.run_hook(cmd)
            self.assertEqual((out, "not checked" in err, self.counter()), ("", True, "3"), cmd)
        self.assertIn("block 4 of 8", json.loads(self.run_hook(bad)[0])["reason"])

    def test_a_damaged_or_negative_counter_file_reads_as_0(self):
        bad = self.fake(1, "FAIL x")
        for text in ("garbage", "-5", ""):
            Path(self.state, "s1.count").write_text(text)
            self.assertIn("block 1 of 8", json.loads(self.run_hook(bad)[0])["reason"], text)


if __name__ == "__main__":
    unittest.main()
