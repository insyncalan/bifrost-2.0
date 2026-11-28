"""P12-10: the repo copy of the load gate. Only a release (LOADGATE_RELEASE=1) is forced
to start at timeout; any other start at timeout exits 75 without running the command."""
import os
import subprocess
import tempfile
import threading
import time
import unittest

GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "loadgate.sh")
TOWER_LOG = os.path.expanduser("~/wo/state/loadgate.log")


class LoadGateNoForce(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.load = os.path.join(self.d.name, "loadavg")
        self.log = os.path.join(self.d.name, "gate.log")
        self.sentinel = os.path.join(self.d.name, "ran")

    def setload(self, v):
        with open(self.load, "w") as f:
            f.write("%s %s %s 1/1 1\n" % (v, v, v))

    def run_gate(self, args, release=None, cmd=None, timeout=4):
        env = dict(os.environ, LOADGATE_LOADAVG=self.load, LOADGATE_CORES="4",
                   LOADGATE_LOG=self.log, LOADGATE_SLEEP="0")
        env.pop("LOADGATE_RELEASE", None)
        if release is not None:
            env["LOADGATE_RELEASE"] = release
        if cmd is None:
            cmd = ["touch", self.sentinel]
        return subprocess.run(["bash", GATE] + args + ["--"] + cmd, env=env,
                              capture_output=True, text=True, timeout=timeout)

    def lines(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [x for x in f.read().splitlines() if x]

    def ran(self):
        return os.path.exists(self.sentinel)

    def test_over_no_release_not_started(self):
        self.setload("5.00")
        r = self.run_gate(["-p", "70", "-w", "0"])
        self.assertEqual(r.returncode, 75)
        self.assertFalse(self.ran())
        ns = [x for x in self.lines() if "NOT STARTED" in x]
        self.assertEqual(len(ns), 1)
        self.assertIn("at 125% (limit 70)", ns[0])
        self.assertTrue(ns[0].endswith("touch " + self.sentinel))
        self.assertFalse([x for x in self.lines() if "FORCED" in x])
        self.assertEqual(r.stderr.strip(), "loadgate: not started: over the gate")

    def test_over_release_forced(self):
        self.setload("5.00")
        r = self.run_gate(["-p", "70", "-w", "0"], release="1")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(self.ran())
        fl = [x for x in self.lines() if "FORCED" in x]
        self.assertEqual(len(fl), 1)
        self.assertIn("FORCED after 0s at 125% (limit 70): release: touch", fl[0])
        self.assertFalse([x for x in self.lines() if "NOT STARTED" in x])

    def test_under_starts_quietly(self):
        self.setload("1.00")
        t = time.time()
        r = self.run_gate(["-p", "70", "-w", "0"])
        self.assertEqual(r.returncode, 0)
        self.assertTrue(self.ran())
        self.assertEqual(self.lines(), [])
        self.assertLess(time.time() - t, 2)

    def test_boundary_exactly_limit_is_over(self):
        self.setload("2.80")  # 70% of 4 cores
        r = self.run_gate(["-p", "70", "-w", "0"])
        self.assertEqual(r.returncode, 75)
        self.assertFalse(self.ran())
        self.setload("2.76")  # 69%
        r = self.run_gate(["-p", "70", "-w", "0"])
        self.assertEqual(r.returncode, 0)
        self.assertTrue(self.ran())

    def test_cores_override_is_used(self):
        self.setload("1.00")  # 100% of 1 core, whatever nproc says
        env = dict(os.environ, LOADGATE_LOADAVG=self.load, LOADGATE_CORES="1",
                   LOADGATE_LOG=self.log, LOADGATE_SLEEP="0")
        env.pop("LOADGATE_RELEASE", None)
        r = subprocess.run(["bash", GATE, "-p", "70", "-w", "0", "--", "touch", self.sentinel],
                           env=env, capture_output=True, text=True, timeout=4)
        self.assertEqual(r.returncode, 75)
        self.assertFalse(self.ran())

    def test_exit_code_passes_through(self):
        self.setload("1.00")
        r = self.run_gate(["-p", "70"], cmd=["bash", "-c", "exit 7"])
        self.assertEqual(r.returncode, 7)

    def test_missing_command_exit_2(self):
        self.setload("1.00")
        env = dict(os.environ, LOADGATE_LOADAVG=self.load, LOADGATE_CORES="4", LOADGATE_LOG=self.log)
        r = subprocess.run(["bash", GATE, "-p", "70"], env=env, capture_output=True, text=True, timeout=4)
        self.assertEqual(r.returncode, 2)
        self.assertIn("usage", r.stderr)
        self.assertEqual(self.lines(), [])

    def test_load_drops_after_retry(self):
        self.setload("5.00")
        tm = threading.Timer(0.3, self.setload, ["1.00"])
        self.addCleanup(tm.join)
        tm.start()
        r = self.run_gate(["-p", "70", "-w", "30"])
        self.assertEqual(r.returncode, 0)
        self.assertTrue(self.ran())
        txt = "\n".join(self.lines())
        self.assertNotIn("FORCED", txt)
        self.assertNotIn("NOT STARTED", txt)

    def test_only_exactly_1_is_release(self):
        self.setload("5.00")
        for v in ("0", "", "yes", "11", "true"):
            if os.path.exists(self.sentinel):
                os.remove(self.sentinel)
            r = self.run_gate(["-p", "70", "-w", "0"], release=v)
            self.assertEqual(r.returncode, 75, v)
            self.assertFalse(self.ran(), v)

    def test_wait_is_honoured(self):
        self.setload("5.00")
        t = time.time()
        r = self.run_gate(["-p", "70", "-w", "1"], release="1")
        self.assertEqual(r.returncode, 0)
        self.assertIn("FORCED after 1s", self.lines()[0])

    def test_log_path_env_leaves_tower_log_alone(self):
        before = os.stat(TOWER_LOG).st_mtime_ns if os.path.exists(TOWER_LOG) else None
        size = os.path.getsize(TOWER_LOG) if before else None
        self.setload("5.00")
        self.run_gate(["-p", "70", "-w", "0"])
        self.run_gate(["-p", "70", "-w", "0"], release="1")
        self.assertEqual(len(self.lines()), 2)
        after = os.stat(TOWER_LOG).st_mtime_ns if os.path.exists(TOWER_LOG) else None
        self.assertEqual(before, after)
        if size is not None:
            self.assertEqual(size, os.path.getsize(TOWER_LOG))


if __name__ == "__main__":
    unittest.main()
