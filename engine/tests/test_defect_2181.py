"""Row 2181: qa_run.sh, pickup_cron.sh, loadgate.sh and the printed cron lines hang, mis-quote or run on stale input without a NOT CHECKED line.
AP1 qa_run.sh diffs against the merge-base in both modes and keeps non-ASCII and spaced test names whole; AP2 pickup_cron.sh stops (rc 2, NOT CHECKED) when the builder crashes and clears the old --out files first;
AP3 every printed cron line carries timeout -k 10 N and a run that did not start or did not finish leaves a line in the log; AP4 loadgate.sh refuses -p or -w without a value; AP5 a normal run (builder rc 0 or 2, normal names) behaves as before.
Everything runs on stubs and throw-away repos: no network, no real row is moved."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOLS = os.path.join(REPO, "tools")
QA_RUN = os.path.join(TOOLS, "qa_server", "qa_run.sh")
LOADGATE = os.path.join(TOOLS, "qa_server", "loadgate.sh")
PICKUP_CRON = os.path.join(TOOLS, "pickup_cron.sh")
HONESTY = os.path.join(TOOLS, "honesty_check.py")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
PASSING = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.addCleanup(self.tmp.cleanup)


class QaRun(Tmp):
    def setUp(self):
        super().setUp()
        self.gate = os.path.join(self.d, "gate.sh")
        with open(self.gate, "w") as fh:
            fh.write('#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')      # stands in for loadgate.sh: no load wait

    def commit(self, repo, files, msg):
        for rel, text in files.items():
            path = os.path.join(repo, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(text)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", msg)
        return git(repo, "rev-parse", "HEAD")

    def forked(self, name, root_files, main_files, pr_files):
        """root commit; main moves on with main_files (a test added AFTER the PR branched); the PR branch adds pr_files on the root. -> (repo, main sha, pr sha)."""
        repo = os.path.join(self.d, name)
        os.makedirs(repo)
        git(repo, "init", "-q")
        root = self.commit(repo, root_files, "root")
        main = self.commit(repo, main_files, "main moves on")
        git(repo, "checkout", "-q", root)
        pr = self.commit(repo, pr_files, "pr")
        return repo, main, pr

    def run_qa(self, repo, base, head, *extra):
        env = dict(os.environ, QA_RUNS=os.path.join(self.d, "runs"), QA_LOADGATE=self.gate, HONESTY=HONESTY)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", QA_RUN, *extra, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip(), os.path.join(self.d, "runs", "facts", "local-" + head[:8])

    def test_qa_run_uses_the_merge_base_and_safe_names(self):
        # (1) engine mode, the main-added test: the PR changes no test, so the answer is NOT_CHECKED rc 2, never a pass
        repo, main, pr = self.forked("eng_main", {"engine/tests/test_a.py": PASSING}, {"engine/tests/test_late.py": PASSING}, {"tools/x.txt": "x\n"})
        rc, out, _ = self.run_qa(repo, main, pr)
        self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED no changed tests (nothing to run: a change with no test is not QA-passed)" % pr[:8]), out)
        # (2) clark mode, the main-added test is not a deletion by the PR
        stub = "import sys\nprint('ran', sys.argv[1:])\n"
        repo, main, pr = self.forked("clark_main", {"dev/run_tests.py": stub, "tests/test_a.py": PASSING}, {"tests/test_late.py": PASSING}, {"tests/test_new.py": PASSING})
        rc, out, facts = self.run_qa(repo, main, pr, "--clark")
        self.assertNotIn("test_deleted", out)
        self.assertTrue(os.path.isfile(os.path.join(facts, "test_new.py.log")), os.listdir(facts))
        # (3) a non-ASCII name next to an ASCII one: both run and both are named (the quoted path used to be dropped)
        repo, main, pr = self.forked("eng_utf8", {"engine/tests/test_a.py": PASSING}, {"engine/tests/test_late.py": PASSING},
                                     {"engine/tests/test_é.py": PASSING, "engine/tests/test_y.py": PASSING})
        rc, out, facts = self.run_qa(repo, main, pr)
        self.assertEqual(rc, 0, out)
        self.assertIn("tests: test_y, test_é ok", out)
        self.assertTrue(os.path.isfile(os.path.join(facts, "test_é.log")), os.listdir(facts))
        # the non-ASCII test alone is not a false QA_FAILED
        repo, main, pr = self.forked("eng_utf8_alone", {"engine/tests/test_a.py": PASSING}, {"engine/tests/test_late.py": PASSING}, {"engine/tests/test_é.py": PASSING})
        rc, out, _ = self.run_qa(repo, main, pr)
        self.assertEqual(rc, 0, out)
        self.assertIn("tests: test_é ok", out)
        # (4) a name with a space, a tab or a glob character is not run and not blamed on the PR: NOT_CHECKED rc 2 with the name in the line, no verdict on the PR and no log for it
        for label, name, shown in (("space", "test_a b.py", "test_a b.py"), ("tab", "test_t\tab.py", "test_t\\tab.py"), ("glob", "test_*.py", "test_*.py"), ("query", "test_q?.py", "test_q?.py")):
            repo, main, pr = self.forked("eng_" + label, {"engine/tests/test_a.py": PASSING}, {"engine/tests/test_late.py": PASSING}, {"engine/tests/" + name: PASSING})
            rc, out, facts = self.run_qa(repo, main, pr)
            self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED unsafe test file name: %s" % (pr[:8], shown)), label + ": " + out)
            self.assertFalse([f for f in os.listdir(facts) if f.endswith(".log")], label)
        # the same in clark mode
        stub = "import sys\nprint('ran', sys.argv[1:])\n"
        repo, main, pr = self.forked("clark_space", {"dev/run_tests.py": stub, "tests/test_a.py": PASSING}, {"tests/test_late.py": PASSING}, {"tests/test_a b.py": PASSING})
        rc, out, _ = self.run_qa(repo, main, pr, "--clark")
        self.assertEqual((rc, out), (2, "QA local %s NOT_CHECKED unsafe test file name: test_a b.py" % pr[:8]), out)


class PickupCron(Tmp):
    def setUp(self):
        super().setUp()
        self.st = os.path.join(self.d, "state")
        self.ck = os.path.join(self.d, "ck")
        os.makedirs(self.st)
        os.makedirs(os.path.join(self.ck, "tools"))
        self.py = os.path.join(self.d, "py.sh")
        with open(self.py, "w") as fh:      # the interpreter stub: the builder writes one fresh file and exits INPUTS_RC; the tick prints TICK RAN and lists what it was given
            fh.write('#!/bin/bash\ncase "$1" in\n'
                     '  *pickup_inputs.py) shift; while [ $# -gt 0 ]; do [ "$1" = --out ] && O=$2; shift; done; mkdir -p "$O"; echo fresh > "$O/claims.json"; exit "${INPUTS_RC:-0}";;\n'
                     '  *pickup_tick_run.py) [ -n "$TICK_SLEEP" ] && exec sleep "$TICK_SLEEP"; echo "TICK RAN"; ls "$PICKUP_STATE/pickup-inputs"; exit 0;;\nesac\n')
        os.chmod(self.py, 0o755)
        self.inputs = os.path.join(self.st, "pickup-inputs")
        os.makedirs(self.inputs)
        for n in ("claims.json", "stale.json"):
            with open(os.path.join(self.inputs, n), "w") as fh:
                fh.write("old\n")

    def run_cron(self, rc):
        env = dict(os.environ, PICKUP_STATE=self.st, PICKUP_CHECKOUT=self.ck, PICKUP_PYTHON=self.py, PICKUP_QUOTE="test words 07-12 10:00", INPUTS_RC=str(rc))
        env.pop("PICKUP_CLARK_CHECKOUT", None)
        env.pop("PICKUP_INPUTS_EXTRA", None)
        return subprocess.run(["bash", PICKUP_CRON], capture_output=True, text=True, env=env, timeout=60)

    def test_pickup_cron_stops_on_a_crashed_builder(self):
        r = self.run_cron(1)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)      # main's script (row 2159, pinned) passes the builder's own rc on: not 0, never the tick's
        self.assertEqual(len([ln for ln in r.stdout.splitlines() if ln.startswith("NOT CHECKED")]), 1, r.stdout)
        self.assertNotIn("TICK RAN", r.stdout)
        kept = os.listdir(self.inputs) if os.path.isdir(self.inputs) else []
        self.assertNotIn("stale.json", kept)       # the old --out files were removed before the builder ran
        for n in kept:
            with open(os.path.join(self.inputs, n)) as fh:
                self.assertNotEqual(fh.read(), "old\n")

    def test_normal_runs_behave_as_today_2181(self):
        for rc in (0, 2):       # builder rc 0 or 2 (a fact NOT CHECKED): the tick runs on the fresh files, the wrapper exits with the tick's code
            with open(os.path.join(self.inputs, "stale.json"), "w") as fh:
                fh.write("old\n")
            r = self.run_cron(rc)
            self.assertEqual(r.returncode, 0, "builder rc %d: %s" % (rc, r.stdout + r.stderr))
            self.assertIn("TICK RAN", r.stdout)
            self.assertIn("claims.json", r.stdout)
            self.assertNotIn("stale.json", r.stdout)
        # no pickup words: unchanged, NOT CHECKED rc 2, nothing runs
        env = {k: v for k, v in os.environ.items() if k != "PICKUP_QUOTE"}
        r = subprocess.run(["bash", PICKUP_CRON], capture_output=True, text=True, env=dict(env, PICKUP_STATE=self.d + "/none"), timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("NOT CHECKED: no pickup words", r.stdout)
        # loadgate with a value and a quiet box still runs the command and returns its code
        la = os.path.join(self.d, "loadavg")
        with open(la, "w") as fh:
            fh.write("0.01 0.01 0.01 1/100 1\n")
        env = dict(os.environ, LOADGATE_LOADAVG=la, LOADGATE_CORES="4", LOADGATE_SLEEP="0", LOADGATE_LOG=os.path.join(self.d, "lg.log"))
        r = subprocess.run(["bash", LOADGATE, "-p", "70", "-w", "5", "--", "sh", "-c", "echo hi; exit 3"], capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual((r.returncode, r.stdout.strip()), (3, "hi"))


CRON_TOOLS = (
    ("merge_tick_run.py", lambda d: ["--repo", "o/r", "--state-dir", d, "--checkout", "/c"]),
    ("board_tick.py", lambda d: ["--state-dir", d, "--checkout", "/c"]),
    ("ready_tick_run.py", lambda d: ["--state-dir", d, "--checkout", "/c"]),
    ("live_gates_run.py", lambda d: ["--state-dir", d, "--checkout", "/c"]),
    ("release_tick_run.py", lambda d: ["--state-dir", d, "--repo-dir", "/c"]),
    ("release_exec.py", lambda d: ["--state-dir", d, "--repo-dir", "/c"]),
    ("box_state.py", lambda d: ["--prom", "http://127.0.0.1:9090", "--boxes", d + "/boxes.json", "--state", d + "/state.json"]),
    ("queue_tick_run.py", lambda d: ["--state-dir", d, "--repo-dir", "/c"]),
)


class CronLines(Tmp):
    def printed(self, tool, args):
        r = subprocess.run([sys.executable, os.path.join(TOOLS, tool), "--print-cron", *args(self.d), "--python", "/bin/true"], capture_output=True, text=True, timeout=60, cwd=self.d)
        self.assertEqual(r.returncode, 0, "%s: %s" % (tool, r.stdout + r.stderr))
        lines = [ln for ln in r.stdout.splitlines() if ln and not ln.startswith("#")]
        self.assertEqual(len(lines), 1, "%s: %r" % (tool, r.stdout))
        return lines[0]

    def test_every_printed_cron_line_has_a_timeout(self):
        os.makedirs(os.path.join(self.d, "logs"), exist_ok=True)
        with open(os.path.join(self.d, "boxes.json"), "w") as fh:
            fh.write("box-a\n")
        for tool, args in CRON_TOOLS:
            line = self.printed(tool, args)
            self.assertRegex(line, r"flock -n \S+ timeout -k 10 \d+ ", "%s: %s" % (tool, line))
            # the lock is held (a hung run): the line still runs, does not wait and leaves one NOT CHECKED line in the log
            m = re.search(r">> (\S+) 2>&1", line)
            log = m.group(1)
            os.makedirs(os.path.dirname(log), exist_ok=True)
            lock = re.search(r"flock -n (\S+) ", line).group(1)
            holder = subprocess.Popen(["flock", lock, "sleep", "20"])
            try:
                for _ in range(100):
                    if os.path.exists(lock):
                        break
                    subprocess.run(["sleep", "0.05"])
                subprocess.run(["sleep", "0.3"])
                cmdline = line.split(" ", 5)[5]
                r = subprocess.run(["sh", "-c", cmdline], capture_output=True, text=True, timeout=30)
            finally:
                holder.kill()
                holder.wait()
            with open(log) as fh:
                text = fh.read()
            self.assertEqual(len([ln for ln in text.splitlines() if ln.startswith("NOT CHECKED")]), 1, "%s: %r %r" % (tool, text, r.stderr))


class LoadGate(Tmp):
    def test_loadgate_refuses_a_missing_value(self):
        env = dict(os.environ, LOADGATE_CORES="4", LOADGATE_SLEEP="0", LOADGATE_LOG=os.path.join(self.d, "lg.log"))
        for argv in (["-p"], ["-w"], ["-p", "--", "echo", "x"], ["-w", "--", "echo", "x"], ["-p", "70", "-w"]):
            r = subprocess.run(["bash", LOADGATE, *argv], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(r.returncode, 2, "%s: %r %r" % (argv, r.stdout, r.stderr))
            self.assertNotIn("x", r.stdout)
            self.assertIn("usage", r.stderr)

    def test_loadgate_refuses_a_bad_load_reading_and_a_bad_number(self):
        ran = os.path.join(self.d, "ran")
        for reading in ("abc 0 0", "nan 0 0", "-5 0 0", "", "inf 0 0"):       # a reading that is not a number >= 0 must refuse (rc 2), never run the command
            la = os.path.join(self.d, "la")
            with open(la, "w") as fh:
                fh.write(reading + "\n")
            env = dict(os.environ, LOADGATE_LOADAVG=la, LOADGATE_CORES="4", LOADGATE_SLEEP="0", LOADGATE_LOG=os.path.join(self.d, "lg.log"))
            r = subprocess.run(["bash", LOADGATE, "-p", "70", "-w", "2", "--", "sh", "-c", "touch " + ran], capture_output=True, text=True, env=env, timeout=20)
            self.assertEqual(r.returncode, 2, "%r: %r %r" % (reading, r.stdout, r.stderr))
            self.assertFalse(os.path.exists(ran), reading)
            self.assertIn("NOT CHECKED", r.stderr)
        env = dict(os.environ, LOADGATE_CORES="4", LOADGATE_SLEEP="0", LOADGATE_LOG=os.path.join(self.d, "lg.log"))
        for argv in (["-w", "x"], ["-w", "-5"], ["-w", "1.5"], ["-p", "x"], ["-p", "-1"]):     # a non-numeric -w or -p is a usage error, not an endless wait
            r = subprocess.run(["bash", LOADGATE, *argv, "--", "touch", ran], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(r.returncode, 2, "%s: %r %r" % (argv, r.stdout, r.stderr))
            self.assertIn("usage", r.stderr)
            self.assertFalse(os.path.exists(ran), argv)


class LoadGateEmpty(Tmp):
    def test_loadgate_refuses_an_empty_value_up_front(self):
        ran = os.path.join(self.d, "ran")
        la = os.path.join(self.d, "la")
        with open(la, "w") as fh:
            fh.write("0.1 0 0\n")
        env = dict(os.environ, LOADGATE_LOADAVG=la, LOADGATE_CORES="4", LOADGATE_SLEEP="0", LOADGATE_LOG=os.path.join(self.d, "lg.log"))
        for argv in (["-p", "", "-w", "2"], ["-p", "70", "-w", ""], ["-p", ""], ["-w", ""]):
            r = subprocess.run(["bash", LOADGATE, *argv, "--", "touch", ran], capture_output=True, text=True, env=env, timeout=10)
            self.assertEqual(r.returncode, 2, "%s: %r %r" % (argv, r.stdout, r.stderr))
            self.assertIn("usage", r.stderr)
            self.assertNotIn("integer expression", r.stderr)
            self.assertFalse(os.path.exists(ran), argv)


class PickupCronGuards(PickupCron):
    def test_pickup_cron_does_not_start_while_the_lock_is_held(self):
        lock = os.path.join(self.st, "pickup-cron.lock")
        holder = subprocess.Popen(["flock", "-n", lock, "sleep", "20"])
        self.addCleanup(holder.kill)
        for _ in range(50):
            if os.path.exists(lock):
                break
            time.sleep(0.1)
        time.sleep(0.5)
        r = self.run_cron(0)
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("TICK RAN", r.stdout)
        self.assertIn("NOT CHECKED", r.stdout)

    def test_pickup_cron_is_killed_at_its_timeout(self):
        env = dict(os.environ, PICKUP_STATE=self.st, PICKUP_CHECKOUT=self.ck, PICKUP_PYTHON=self.py, PICKUP_QUOTE="test words 07-12 10:00", PICKUP_TIMEOUT="2", TICK_SLEEP="60")
        env.pop("PICKUP_CLARK_CHECKOUT", None)
        env.pop("PICKUP_INPUTS_EXTRA", None)
        t0 = time.time()
        r = subprocess.run(["bash", PICKUP_CRON], capture_output=True, text=True, env=env, timeout=40)
        self.assertEqual(r.returncode, 124, r.stdout + r.stderr)
        self.assertLess(time.time() - t0, 30)


class LoadGateEdges(Tmp):
    def env(self, la=None):
        e = dict(os.environ, LOADGATE_CORES="4", LOADGATE_SLEEP="0", LOADGATE_LOG=os.path.join(self.d, "lg.log"))
        if la:
            e["LOADGATE_LOADAVG"] = la
        return e

    def test_loadgate_refuses_a_number_too_big_or_not_ascii(self):
        ran = os.path.join(self.d, "ran")
        la = os.path.join(self.d, "la")
        with open(la, "w") as fh:
            fh.write("0.1 0 0\n")
        for argv in (["-p", "99999999999999999999"], ["-p", "\u0663"], ["-w", "99999999999999999999"], ["-w", "\u0663"]):
            r = subprocess.run(["bash", LOADGATE, *argv, "--", "touch", ran], capture_output=True, text=True, env=self.env(la), timeout=10)
            self.assertEqual(r.returncode, 2, "%s: %r %r" % (argv, r.stdout, r.stderr))
            self.assertNotIn("integer expression", r.stderr)
            self.assertIn("usage", r.stderr)
            self.assertFalse(os.path.exists(ran), argv)

    def test_loadgate_refuses_a_reading_of_22_digits_or_a_fifo(self):
        ran = os.path.join(self.d, "ran")
        la = os.path.join(self.d, "la")
        with open(la, "w") as fh:
            fh.write("9999999999999999999999 0 0\n")
        r = subprocess.run(["bash", LOADGATE, "-p", "70", "-w", "2", "--", "touch", ran], capture_output=True, text=True, env=self.env(la), timeout=20)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertNotIn("integer expression", r.stderr)
        self.assertIn("NOT CHECKED", r.stderr)
        self.assertFalse(os.path.exists(ran))
        fifo = os.path.join(self.d, "fifo")
        os.mkfifo(fifo)
        r = subprocess.run(["bash", LOADGATE, "-p", "70", "-w", "2", "--", "touch", ran], capture_output=True, text=True, env=self.env(fifo), timeout=20)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stderr)
        self.assertFalse(os.path.exists(ran))


class PickupCronEdges(PickupCron):
    def test_pickup_cron_refuses_a_lock_that_is_not_a_plain_file(self):
        os.mkfifo(os.path.join(self.st, "pickup-cron.lock"))
        r = self.run_cron(0)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout)
        self.assertNotIn("TICK RAN", r.stdout)

    def test_pickup_cron_stops_with_rc_2_when_old_inputs_remain(self):
        # a find stub: the clearing (-exec rm) "succeeds" but leaves an entry behind, as an undeletable one would
        bindir = os.path.join(self.d, "bin")
        os.makedirs(bindir)
        fake = os.path.join(bindir, "find")
        with open(fake, "w") as fh:
            fh.write('#!/bin/bash\nfor a in "$@"; do [ "$a" = -exec ] && exit 0; done\necho leftover\n')
        os.chmod(fake, 0o755)
        env = dict(os.environ, PICKUP_STATE=self.st, PICKUP_CHECKOUT=self.ck, PICKUP_PYTHON=self.py, PICKUP_QUOTE="test words 07-12 10:00", PATH=bindir + os.pathsep + os.environ["PATH"])
        env.pop("PICKUP_CLARK_CHECKOUT", None)
        env.pop("PICKUP_INPUTS_EXTRA", None)
        r = subprocess.run(["bash", PICKUP_CRON], capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED: old inputs remain", r.stdout)
        self.assertNotIn("TICK RAN", r.stdout)

    def test_pickup_cron_refuses_a_timeout_that_is_not_a_positive_whole_number(self):
        for bad in ("0", "abc", "-5", "", "1.5", "99999999999999999999"):
            env = dict(os.environ, PICKUP_STATE=self.st, PICKUP_CHECKOUT=self.ck, PICKUP_PYTHON=self.py, PICKUP_QUOTE="test words 07-12 10:00", PICKUP_TIMEOUT=bad)
            env.pop("PICKUP_CLARK_CHECKOUT", None)
            env.pop("PICKUP_INPUTS_EXTRA", None)
            r = subprocess.run(["bash", PICKUP_CRON], capture_output=True, text=True, env=env, timeout=30)
            self.assertEqual(r.returncode, 2, "%r: %r %r" % (bad, r.stdout, r.stderr))
            self.assertIn("NOT CHECKED", r.stdout, bad)
            self.assertNotIn("TICK RAN", r.stdout, bad)


if __name__ == "__main__":
    unittest.main()
