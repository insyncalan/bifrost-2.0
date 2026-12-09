"""Row 2124 (clark-plan #2124): the tower's heartbeat already watches the listeners of Cap, Hawkeye, Stark and Parker (heartbeat.py line 30, live); its 5 tests were plain functions, so `python3 -m unittest` found 0 of them and CI never ran them.
tower-patch/heartbeat_all_listeners_unittest.patch turns them into one unittest.TestCase (same 5 names, same checks; SRC may be set by HEARTBEAT_SRC). Base files are the pinned live tower files in tower-patch/fixtures (sha256 checked).
Here: the old file finds 0 tests (the defect), the patched file finds and passes 5 against the pinned live heartbeat.py, and 4 broken copies of heartbeat.py each make it fail (it can fail). Nothing is written outside a temp directory; it needs the `patch` program (a missing one is an error, never a skip).
LIMIT: the live ssh check of the four boxes and the live unit files are NOT CHECKED here (a unit test must not need the network)."""
import hashlib, os, re, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); TP = os.path.join(HERE, "..", "..", "tower-patch"); FX = os.path.join(TP, "fixtures")
PATCH = os.path.join(TP, "heartbeat_all_listeners_unittest.patch")
HB = (os.path.join(FX, "heartbeat.live-6e14dec4.py"), "6e14dec4c2768534")
OLD = (os.path.join(FX, "test_heartbeat_all_listeners.live-f041709d.py"), "f041709dca7e54a6")
NAMES = ["test_a_listener_down_three_minutes_escalates_once", "test_a_lead_with_no_unit_shows_no_listener", "test_a_stopped_listener_shows_down", "test_a_unit_file_exists_for_each_lead_and_reader", "test_every_lead_and_reader_has_a_listener_line"]


def rd(p):
    with open(p, "rb") as f: return f.read()


class Unittest2124(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        for p, sha in (HB, OLD): assert hashlib.sha256(rd(p)).hexdigest().startswith(sha), "%s is not the pinned file" % p
        c.tmp = tempfile.mkdtemp(); os.makedirs(os.path.join(c.tmp, "tests")); os.makedirs(os.path.join(c.tmp, "wo"))
        c.hb = os.path.join(c.tmp, "wo", "heartbeat.py"); shutil.copy(HB[0], c.hb)
        c.old = os.path.join(c.tmp, "tests", "test_heartbeat_all_listeners.py"); shutil.copy(OLD[0], c.old)
        c.new_dir = os.path.join(c.tmp, "patched"); os.makedirs(os.path.join(c.new_dir, "tests")); c.new = os.path.join(c.new_dir, "tests", "test_heartbeat_all_listeners.py"); shutil.copy(OLD[0], c.new)
        r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=c.new_dir, capture_output=True, text=True)
        assert r.returncode == 0 and "fuzz" not in r.stdout and "offset" not in r.stdout, r.stdout + r.stderr
    @classmethod
    def tearDownClass(c): shutil.rmtree(c.tmp, ignore_errors=True)

    def unittest_run(self, test_file, hb, verbose=False):
        """python3 -m unittest on one test file; HOME points into the temp folder so the old file's ~/wo/heartbeat.py is the pinned copy"""
        env = dict(os.environ, HOME=self.tmp, HEARTBEAT_SRC=hb); env.pop("PYTHONPATH", None)
        r = subprocess.run([sys.executable, "-W", "ignore", "-m", "unittest", "-v", "test_heartbeat_all_listeners"], cwd=os.path.dirname(test_file), capture_output=True, text=True, env=env, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def mutant(self, name, old, new):
        s = rd(HB[0]).decode(); self.assertEqual(s.count(old), 1, name); p = os.path.join(self.tmp, "wo", "heartbeat_" + name + ".py")
        with open(p, "w") as f: f.write(s.replace(old, new))
        return p

    def test_the_old_file_finds_no_test_under_unittest(self):
        rc, out = self.unittest_run(self.old, self.hb)
        self.assertIn("Ran 0 tests", out)      # the defect: nothing ran (the exit code differs by python version, so it is not pinned)

    def test_the_patch_gives_one_testcase_with_the_5_names_and_all_pass(self):
        rc, out = self.unittest_run(self.new, self.hb)
        self.assertEqual(rc, 0, out); self.assertIn("Ran 5 tests", out)
        self.assertEqual(sorted(re.findall(r"(test_\w+) \(", out)), sorted(NAMES), out)
        self.assertNotIn("skipped", out)

    def test_it_can_fail_four_broken_heartbeats_are_caught(self):
        cases = [("no_parker", '("Parker", "parker", "100.94.209.68")', '("Parker2", "parker2", "100.94.209.68")', "test_every_lead_and_reader_has_a_listener_line"),
                 ("missing_is_ok", 'if load == "not-found": return "warn", "no listener"', 'if load == "not-found": return "ok", "ok"', "test_a_lead_with_no_unit_shows_no_listener"),
                 ("never_down", 'else ("down", "down")', 'else ("ok", "ok")', "test_a_stopped_listener_shows_down"),
                 ("tells_every_run", "if bad >= 3 and not told:", "if bad >= 3:", "test_a_listener_down_three_minutes_escalates_once")]
        for name, old, new, fails in cases:
            rc, out = self.unittest_run(self.new, self.mutant(name, old, new))
            self.assertNotEqual(rc, 0, name); self.assertRegex(out, r"(FAIL|ERROR): %s " % fails, (name, out[-600:]))


if __name__ == "__main__":
    unittest.main()
