"""Row 2415 follow-up (AP6, AP7; Wanda WO-M74382, Jarvis WO-M74385): tools/qa_server/qa_run.sh with a PR number and NO named-tests file ($RUNS/named/<ref>.txt).
AP6 a MERGED PR takes the tests it added or changed (every `def test...` on a + line of the diff in engine/tests/test_*.py, merge-base to head) as its named tests: pre_ci gets them as "tests/<file>.py::<name>".
AP7 a PR that is not merged keeps today's answer: no named tests (pre_ci gets an empty list, its `named` step says "no named tests were given", NOT_CHECKED). A named file that exists is used as it is for both.
Offline like test_w5_5e_qa_run_pr_path: a fake `gh` (clone, checkout, Actions API, `pr view --json state`) and a fake pre_ci that writes the facts it was given to a file."""
import json
import os
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.environ.get("QA_RUN_SCRIPT_UNDER_TEST") or os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
OLD = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_old(self):\n        self.assertEqual(1, 1)\n"
NEW = OLD + "\n    def test_added_one(self):\n        self.assertEqual(2, 2)\n"
NEWFILE = "import unittest\n\n\nclass B(unittest.TestCase):\n    def test_b_one(self):\n        self.assertEqual(1, 1)\n\n    def test_b_two(self):\n        self.assertEqual(1, 1)\n"
GATE = '#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n'
FAKE_GH = r'''#!/bin/bash
case "$1 $2" in
  "repo clone") git clone -q "$FAKE_GH_ORIGIN" "$4"; exit $?;;
  "pr checkout") git checkout -q pr; exit $?;;
  "pr view") echo "$FAKE_GH_STATE"; exit 0;;
  "api repos/"*)
    case "$2" in
      */actions/runs?head_sha=*) echo 4242; exit 0;;
      */actions/runs/4242/jobs) echo '[{"name":"lint","status":"completed","conclusion":"success"}]'; exit 0;;
    esac;;
esac
exit 1
'''
FAKE_PRE_CI = "import json, os, sys\nopen(os.environ['FACTS_SEEN'], 'w').write(open(sys.argv[1]).read())\nsys.exit(0)\n"


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class QaMergedNamed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.origin = os.path.join(t, "origin")
        os.makedirs(self.origin)
        git(self.origin, "init", "-q", "-b", "main")
        self.write("engine/tests/test_a.py", OLD)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "base")
        git(self.origin, "checkout", "-q", "-b", "pr")
        self.write("engine/tests/test_a.py", NEW)      # one test added to an old file
        self.write("engine/tests/test_b.py", NEWFILE)      # a new file with two tests
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "head")
        git(self.origin, "checkout", "-q", "main")
        self.bindir = os.path.join(t, "bin")
        os.makedirs(os.path.join(t, "pre", "tools"))
        os.makedirs(self.bindir)
        for p, text, mode in ((os.path.join(self.bindir, "gh"), FAKE_GH, 0o755), (os.path.join(t, "gate.sh"), GATE, 0o755), (os.path.join(t, "honesty.py"), "import sys\nsys.exit(0)\n", 0o644),
                              (os.path.join(t, "pre", "tools", "pre_ci.py"), FAKE_PRE_CI, 0o644)):
            with open(p, "w") as fh:
                fh.write(text)
            os.chmod(p, mode)
        self.seen = os.path.join(t, "facts-seen.json")
        self.runs = os.path.join(t, "runs")

    def write(self, name, text):
        p = os.path.join(self.origin, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def run_qa(self, state, named=None):
        t = self.tmp.name
        env = dict(os.environ, PATH=self.bindir + os.pathsep + os.environ["PATH"], QA_RUNS=self.runs, QA_LOADGATE=os.path.join(t, "gate.sh"), HONESTY=os.path.join(t, "honesty.py"),
                   FAKE_GH_ORIGIN=self.origin, FAKE_GH_STATE=state, PRE_CI_FROM=os.path.join(t, "pre"), FACTS_SEEN=self.seen)
        for k in ("FACTS", "QA_NAMED"):
            env.pop(k, None)
        if named is not None:
            os.makedirs(os.path.join(self.runs, "named"), exist_ok=True)
            with open(os.path.join(self.runs, "named", "7.txt"), "w") as fh:
                fh.write(named)
        r = subprocess.run(["bash", SCRIPT, "7"], env=env, capture_output=True, text=True, timeout=120)
        self.out = r.stdout.strip()
        if not os.path.exists(self.seen):      # the script ended before pre_ci was called: say what it printed
            self.fail("qa_run said (rc %s): %s %s" % (r.returncode, self.out, r.stderr[-300:]))
        with open(self.seen) as fh:
            return r.returncode, json.load(fh)["named_tests"]

    def test_ap6_a_merged_pr_without_a_named_file_takes_its_changed_test_modules(self):
        rc, named = self.run_qa("MERGED")
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(named), ["tests/test_a.py::test_added_one", "tests/test_b.py::test_b_one", "tests/test_b.py::test_b_two"])

    def test_ap7_an_open_pr_without_a_named_file_stays_not_checked(self):
        for state in ("OPEN", "CLOSED", ""):      # not merged, or the state was not read: nothing is derived
            rc, named = self.run_qa(state)
            self.assertEqual(named, [], state)

    def test_ap6b_a_named_file_that_exists_is_used_as_it_is_even_for_a_merged_pr(self):
        rc, named = self.run_qa("MERGED", named="tests/test_b.py::test_b_one\n")
        self.assertEqual(named, ["tests/test_b.py::test_b_one"])

    def test_2421_a_module_name_with_sed_characters_is_never_put_in_a_sed_program(self):
        """Row 2421 (Stark's note on #1445): the module name sat inside the sed program, so a '#' broke it and an '&' was replaced by the match. Now the name is an argument: a sane module gives its names untouched,
        a module whose name has characters outside A-Za-z0-9_ (which pre_ci's named-test form cannot carry) gets no name and the verdict is NOT_CHECKED named:<module>, never a pass."""
        git(self.origin, "checkout", "-q", "pr")
        self.write("engine/tests/test_odd#hash.py", NEWFILE)
        self.write("engine/tests/test_odd&amp.py", NEWFILE)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "odd names")
        git(self.origin, "checkout", "-q", "main")
        rc, named = self.run_qa("MERGED")
        self.assertEqual(sorted(named), ["tests/test_a.py::test_added_one", "tests/test_b.py::test_b_one", "tests/test_b.py::test_b_two"])      # no garbled name, none for the odd files
        self.assertNotEqual(rc, 0)      # never a pass (the odd files cannot be imported as modules, so QA_FAILED tests:<module> speaks first; NOT_CHECKED named:<module> is the answer when their own run is fine)
        self.assertNotIn(" PASS", self.out)


if __name__ == "__main__":
    unittest.main()
