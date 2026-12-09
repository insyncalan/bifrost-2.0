"""Defect 2251: test_defect_2215.Authors.test_authors_file_fails_closed must not read the real ~/wo/state/pre-ci-authors.txt when its path is None.
Each test runs the existing test in a child process with a HOME that HOLDS an authors file (the box that has the file), so the result is the same on every box."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.abspath(os.path.join(HERE, ".."))
GUARD = "DEFECT_2251_INNER"      # set in the child runs of AP3; the children run only tests.test_defect_2215, which never imports this file (no recursion, no skip: the honesty check refuses a new skip)
TARGET = "tests.test_defect_2215.Authors.test_authors_file_fails_closed"
NAMES = "insyncalan\ndume\n"


def home_with_file():
    tmp = tempfile.TemporaryDirectory(prefix="t2251_")
    state = os.path.join(tmp.name, "wo", "state")
    os.makedirs(state)
    with open(os.path.join(state, "pre-ci-authors.txt"), "w") as fh:
        fh.write(NAMES)
    return tmp


def run(args, home, code=None):
    env = dict(os.environ, HOME=home, **{GUARD: "1"})
    cmd = [sys.executable] + (["-c", code] if code else ["-m", "unittest"] + args)
    return subprocess.run(cmd, cwd=ENGINE, env=env, capture_output=True, text=True, timeout=300)


class Isolation(unittest.TestCase):
    def test_authors_file_fails_closed_is_isolated_from_home(self):
        with home_with_file() as h:
            r = run([TARGET], h)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        self.assertIn("OK", r.stderr)

    def test_a_present_authors_file_does_not_change_the_none_case(self):
        code = (
            "import os, sys, unittest\n"
            "real = os.open\n"
            "seen = []\n"
            "def spy(p, *a, **k):\n"
            "    seen.append(str(p))\n"
            "    return real(p, *a, **k)\n"
            "os.open = spy\n"
            "s = unittest.defaultTestLoader.loadTestsFromName(%r)\n"
            "r = unittest.TextTestRunner(stream=open(os.devnull, 'w')).run(s)\n"
            "hit = [p for p in seen if p.endswith('pre-ci-authors.txt') and p.startswith(os.environ['HOME'])]\n"
            "print('RESULT', r.wasSuccessful(), 'HOME_FILE_OPENS', len(hit))\n" % TARGET
        )
        with home_with_file() as h:
            r = run([], h, code)
        self.assertIn("RESULT True HOME_FILE_OPENS 0", r.stdout, r.stdout + r.stderr[-1500:])


class WholeFile(unittest.TestCase):
    def test_the_whole_file_passes_with_real_and_empty_home(self):
        with tempfile.TemporaryDirectory(prefix="t2251_") as empty:
            for label, home in (("real HOME", os.path.expanduser("~")), ("empty HOME", empty)):
                r = run(["tests.test_defect_2215"], home)
                self.assertEqual(r.returncode, 0, label + "\n" + r.stderr[-1500:])
                self.assertIn("OK", r.stderr, label)


if __name__ == "__main__":
    unittest.main()
