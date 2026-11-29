"""W5-5g: tools/qa_server/loadgate.sh pinned by itself with its env hooks (fake load file, fake cores, own log). No real load."""
import os
import subprocess
import tempfile
import threading
import time
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
GATE = os.environ.get("W5_5G_GATE", os.path.join(REPO, "tools", "qa_server", "loadgate.sh"))


SHIM = """#!/usr/bin/env python3
import os, subprocess, sys, time
a = sys.argv[1:]
if a and a[0].startswith("+%%s"):
    st = %r
    if not os.path.exists(st):
        off = 0.99 - (time.time() %% 1)
        open(st, "w").write(repr(off))
    off = float(open(st).read())
    t = time.time() + off
    if a[0] == "+%%s":
        print(int(t))
    else:
        print("%%d.%%09d" %% (int(t), int((t %% 1) * 1e9)))
    sys.exit(0)
os.execv("/bin/date", ["date"] + a)
"""


class LoadgateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.la = os.path.join(self.tmp, "loadavg")
        self.log = os.path.join(self.tmp, "sub", "gate.log")
        self.marker = os.path.join(self.tmp, "ran")

    def load(self, one_min):
        with open(self.la, "w") as fh:
            fh.write("%s 0.00 0.00 1/100 1\n" % one_min)

    def run_gate(self, *args, **env):
        e = dict(os.environ, LOADGATE_LOADAVG=self.la, LOADGATE_CORES="4", LOADGATE_LOG=self.log, LOADGATE_SLEEP="0")
        e.pop("LOADGATE_RELEASE", None)
        e.update(env)
        return subprocess.run(["bash", GATE] + list(args), capture_output=True, text=True, env=e, timeout=60)

    def cmd(self, code=0):
        return ["--", "sh", "-c", "echo ran > %s; echo out-here; exit %d" % (self.marker, code)]

    def logtext(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log) as fh:
            return fh.read()

    def test_under_the_percent_runs_and_passes_exit_code(self):
        self.load("1.00")   # 25% of 4 cores
        p = self.run_gate("-p", "70", *self.cmd(7))
        self.assertEqual(p.returncode, 7)
        self.assertIn("out-here", p.stdout)
        self.assertTrue(os.path.exists(self.marker))

    def test_under_the_percent_exit_zero(self):
        self.load("1.00")
        self.assertEqual(self.run_gate("-p", "70", *self.cmd(0)).returncode, 0)

    def test_under_start_without_wait_writes_no_log_line(self):
        self.load("1.00")
        self.run_gate("-p", "70", *self.cmd())
        self.assertEqual(self.logtext(), "")

    def test_log_dir_is_created(self):
        self.load("1.00")
        self.run_gate("-p", "70", *self.cmd())
        self.assertTrue(os.path.isdir(os.path.dirname(self.log)))

    def test_over_the_percent_exits_75_without_running(self):
        self.load("3.00")   # 75% of 4 cores
        p = self.run_gate("-p", "70", "-w", "0", *self.cmd())
        self.assertEqual(p.returncode, 75)
        self.assertFalse(os.path.exists(self.marker))
        self.assertNotIn("out-here", p.stdout)
        self.assertIn("loadgate: not started: over the gate", p.stderr)

    def test_log_line_says_why(self):
        self.load("3.00")
        self.run_gate("-p", "70", "-w", "0", *self.cmd())
        t = self.logtext()
        self.assertIn("NOT STARTED after 0s at 75% (limit 70): sh -c", t)

    def test_percent_value_is_honoured(self):
        self.load("3.00")   # 75%
        self.assertEqual(self.run_gate("-p", "70", "-w", "0", *self.cmd()).returncode, 75)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(self.run_gate("-p", "100", "-w", "0", *self.cmd()).returncode, 0)
        self.assertTrue(os.path.exists(self.marker))

    def test_load_equal_to_the_percent_is_over(self):
        self.load("4.00")   # exactly 100%
        self.assertEqual(self.run_gate("-p", "100", "-w", "0", *self.cmd()).returncode, 75)
        self.assertFalse(os.path.exists(self.marker))

    def test_default_percent_is_80(self):
        self.load("3.00")   # 75% under 80
        self.assertEqual(self.run_gate("-w", "0", *self.cmd()).returncode, 0)
        self.load("3.40")   # 85%
        self.assertEqual(self.run_gate("-w", "0", *self.cmd()).returncode, 75)

    def test_cores_hook_scales_the_percent(self):
        self.load("3.00")
        self.assertEqual(self.run_gate("-p", "70", "-w", "0", *self.cmd(), LOADGATE_CORES="8").returncode, 0)

    def test_wait_ends_still_high_exits_75_after_waiting(self):
        self.load("3.00")
        t0 = time.time()
        p = self.run_gate("-p", "70", "-w", "1", *self.cmd(), LOADGATE_SLEEP="1")
        self.assertEqual(p.returncode, 75)
        self.assertGreaterEqual(time.time() - t0, 1)
        self.assertFalse(os.path.exists(self.marker))
        self.assertRegex(self.logtext(), r"NOT STARTED after [1-9]\d*s at 75% \(limit 70\)")

    def test_a_second_boundary_at_start_does_not_end_the_wait_early(self):
        # fake clock: shifted so the first read sits at x.99 s, i.e. the whole second rolls over 10 ms later
        shim_dir = os.path.join(self.tmp, "bin")
        os.makedirs(shim_dir)
        shim = os.path.join(shim_dir, "date")
        state = os.path.join(self.tmp, "clock_offset")
        with open(shim, "w") as fh:
            fh.write(SHIM % (state,))
        os.chmod(shim, 0o755)
        self.load("3.00")
        t0 = time.time()
        p = self.run_gate("-p", "70", "-w", "1", *self.cmd(), LOADGATE_SLEEP="0.05",
                          PATH=shim_dir + os.pathsep + os.environ["PATH"])
        self.assertEqual(p.returncode, 75)
        self.assertGreaterEqual(time.time() - t0, 1.0)
        self.assertFalse(os.path.exists(self.marker))

    def test_wait_then_load_drops_runs_and_logs_waited(self):
        self.load("3.00")
        threading.Timer(1.5, self.load, args=("1.00",)).start()
        p = self.run_gate("-p", "70", "-w", "30", *self.cmd(3), LOADGATE_SLEEP="1")
        self.assertEqual(p.returncode, 3)
        self.assertTrue(os.path.exists(self.marker))
        self.assertRegex(self.logtext(), r"waited [1-9]\d*s, start at 25% \(limit 70\): sh -c")

    def test_release_forces_the_start_at_max_wait(self):
        self.load("3.00")
        p = self.run_gate("-p", "70", "-w", "0", *self.cmd(5), LOADGATE_RELEASE="1")
        self.assertEqual(p.returncode, 5)
        self.assertTrue(os.path.exists(self.marker))
        self.assertIn("FORCED after 0s at 75% (limit 70): release: sh -c", self.logtext())

    def test_release_only_when_exactly_1(self):
        self.load("3.00")
        for v in ("0", "yes", "true", ""):
            p = self.run_gate("-p", "70", "-w", "0", *self.cmd(), LOADGATE_RELEASE=v)
            self.assertEqual(p.returncode, 75, v)
        self.assertFalse(os.path.exists(self.marker))

    def test_release_does_not_skip_the_wait(self):
        self.load("3.00")
        p = self.run_gate("-p", "70", "-w", "2", *self.cmd(), LOADGATE_RELEASE="1", LOADGATE_SLEEP="1")
        self.assertEqual(p.returncode, 0)
        # the script counts whole seconds of `date +%s`: it can log 2s after about one real second, or 3s on a slow box; the pin is "it waited, then forced", not the wall clock
        self.assertRegex(self.logtext(), r"FORCED after [2-9]s")

    def test_no_arguments_is_usage_error_2(self):
        self.load("1.00")
        p = self.run_gate()
        self.assertEqual(p.returncode, 2)
        self.assertIn("usage: loadgate.sh", p.stderr)

    def test_options_but_no_command_is_usage_error_2(self):
        self.load("1.00")
        p = self.run_gate("-p", "70", "-w", "5", "--")
        self.assertEqual(p.returncode, 2)
        self.assertIn("usage: loadgate.sh", p.stderr)
        self.assertEqual(self.logtext(), "")

    def test_command_not_found_gives_shell_exec_failure(self):
        self.load("1.00")
        p = self.run_gate("-p", "70", "--", "no-such-command-w5-5g")
        self.assertEqual(p.returncode, 127)

    def test_command_without_double_dash_still_runs(self):
        self.load("1.00")
        p = self.run_gate("sh", "-c", "exit 4")
        self.assertEqual(p.returncode, 4)


if __name__ == "__main__":
    unittest.main()
