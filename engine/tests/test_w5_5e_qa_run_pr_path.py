"""W5-5e: the PR path of tools/qa_server/qa_run.sh (qa_run.sh <pr>), offline: a fake `gh` on PATH.
The fake answers the three calls the script makes: `gh repo clone SLUG DIR -- -q` (clones a local fixture origin), `gh pr checkout N` (checks out the branch pr),
`gh api repos/SLUG/actions/runs?head_sha=SHA --jq ...` (prints a run id) and `gh api repos/SLUG/actions/runs/ID/jobs --jq ...` (prints the [{name,status,conclusion}] list the --jq would give).
E1 all Actions jobs success = ci pass; E2 a failed job = QA_FAILED ci; E3 a job in progress = NOT_CHECKED ci; E4 a Mac job failing, a skipped job and a mergify check are ignored;
E5 a failing clone and a failing pr checkout = NOT_CHECKED with the exact words; E6 no run for the head = NOT_CHECKED ci.
QA_RUN_SCRIPT_UNDER_TEST points the tests at a broken copy (red-first checks only)."""
import json
import os
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SCRIPT = os.environ.get("QA_RUN_SCRIPT_UNDER_TEST") or os.path.join(REPO, "tools", "qa_server", "qa_run.sh")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
PASSING = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n"
GATE_PLAIN = '#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n'
FAKE_GH = r'''#!/bin/bash
echo "$@" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "repo clone") [ -n "${FAKE_GH_CLONE_FAIL:-}" ] && exit 1; git clone -q "$FAKE_GH_ORIGIN" "$4"; exit $?;;
  "pr checkout") [ -n "${FAKE_GH_CHECKOUT_FAIL:-}" ] && exit 1; git checkout -q pr; exit $?;;
  "api repos/"*)
    case "$2" in
      */actions/runs?head_sha=*) [ -n "${FAKE_GH_NO_RUN:-}" ] && { echo null; exit 0; }; echo 4242; exit 0;;
      */actions/runs/4242/jobs) cat "$FAKE_GH_JOBS"; exit 0;;
    esac;;
esac
exit 1
'''


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


def job(name, status="completed", conclusion="success"):
    return {"name": name, "status": status, "conclusion": conclusion}


class QaRunPrPath(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.origin = os.path.join(t, "origin")
        os.makedirs(self.origin)
        git(self.origin, "init", "-q", "-b", "main")
        self.write("engine/tests/test_a.py", PASSING)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "base")
        git(self.origin, "checkout", "-q", "-b", "pr")
        self.write("engine/tests/test_b.py", PASSING)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "head")
        self.head = git(self.origin, "rev-parse", "HEAD")
        git(self.origin, "checkout", "-q", "main")
        self.bindir = os.path.join(t, "bin")
        os.makedirs(self.bindir)
        p = os.path.join(self.bindir, "gh")
        with open(p, "w") as fh:
            fh.write(FAKE_GH)
        os.chmod(p, 0o755)
        self.gate = os.path.join(t, "gate.sh")
        with open(self.gate, "w") as fh:
            fh.write(GATE_PLAIN)
        self.honesty = os.path.join(t, "honesty.py")
        with open(self.honesty, "w") as fh:
            fh.write("import sys\nsys.exit(0)\n")
        self.log = os.path.join(t, "gh.log")
        self.jobs = os.path.join(t, "jobs.json")

    def write(self, name, text):
        p = os.path.join(self.origin, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def run_qa(self, jobs=(), **extra):
        with open(self.jobs, "w") as fh:
            json.dump(list(jobs), fh)
        env = dict(os.environ, PATH=self.bindir + os.pathsep + os.environ["PATH"], QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=self.gate,
                   HONESTY=self.honesty, FAKE_GH_LOG=self.log, FAKE_GH_ORIGIN=self.origin, FAKE_GH_JOBS=self.jobs, **extra)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", SCRIPT, "7"], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()

    def ci_txt(self):
        with open(os.path.join(self.tmp.name, "runs", "facts", "7-" + self.head[:8], "ci.txt")) as fh:
            return fh.read().strip()

    def test_e1_all_actions_jobs_success_is_ci_pass(self):
        rc, out = self.run_qa([job("lint"), job("unit tests")])
        self.assertEqual((rc, out), (0, "QA 7 %s PASS honesty ok; tests: test_b ok; pre-CI NOT RUN; ci pass; scope/read/by-eye NOT RUN here" % self.head[:8]))
        self.assertEqual(self.ci_txt(), "pass")
        with open(self.log) as fh:
            calls = fh.read()
        self.assertIn("/actions/runs?head_sha=%s" % self.head, calls)
        self.assertIn("/actions/runs/4242/jobs", calls)

    def test_e2_one_failed_job_is_qa_failed_ci(self):
        rc, out = self.run_qa([job("lint"), job("unit tests", conclusion="failure")])
        self.assertEqual((rc, out), (1, "QA 7 %s QA_FAILED ci" % self.head[:8]))
        self.assertEqual(self.ci_txt(), "fail")

    def test_e3_one_job_in_progress_is_not_checked_ci(self):
        rc, out = self.run_qa([job("lint"), job("unit tests", status="in_progress", conclusion=None)])
        self.assertEqual((rc, out), (2, "QA 7 %s NOT_CHECKED ci" % self.head[:8]))
        self.assertEqual(self.ci_txt(), "not_checked")

    def test_e4_mac_skipped_and_mergify_are_ignored(self):
        rc, out = self.run_qa([job("lint"), job("macOS shard 1", conclusion="failure"), job("docs", conclusion="skipped"), job("Mergify Merge Protections", conclusion="failure")])
        self.assertEqual(rc, 0)
        self.assertIn(" PASS ", out)
        self.assertIn("ci pass", out)
        self.assertEqual(self.ci_txt(), "pass")

    def test_e4b_only_ignored_jobs_is_not_a_pass(self):
        rc, out = self.run_qa([job("macOS shard 1"), job("docs", conclusion="skipped")])
        self.assertEqual((rc, out), (2, "QA 7 %s NOT_CHECKED ci" % self.head[:8]))

    def test_e5_failing_clone_is_not_checked_clone_failed(self):
        rc, out = self.run_qa(FAKE_GH_CLONE_FAIL="1")
        self.assertEqual((rc, out), (2, "QA 7 NOT_CHECKED clone failed"))

    def test_e5b_failing_pr_checkout_is_not_checked(self):
        rc, out = self.run_qa(FAKE_GH_CHECKOUT_FAIL="1")
        self.assertEqual((rc, out), (2, "QA 7 NOT_CHECKED pr checkout failed"))

    def test_e6_no_run_for_the_head_is_not_checked_ci(self):
        rc, out = self.run_qa([job("lint")], FAKE_GH_NO_RUN="1")
        self.assertEqual((rc, out), (2, "QA 7 %s NOT_CHECKED ci" % self.head[:8]))


if __name__ == "__main__":
    unittest.main()
