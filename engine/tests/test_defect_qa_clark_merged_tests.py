"""Row 2419 (P0, Jarvis WO-M74457 / WO-M74460): qa_run.sh --clark on a MERGED clark PR. Its diff against main is empty (the PR is part of main), so the clark branch said NOT_CHECKED no changed tests and the
catch-up route (row 2415) could not give QA facts. AP1 a merged PR with an empty local diff takes the test files of its own file list (GitHub, read in the script's own env) and runs them at the PR head, one file at a
time; a removed file is QA_FAILED test_deleted. AP2 a PR that is not merged keeps NOT_CHECKED no changed tests. AP3 an unread state or an unread file list is NOT_CHECKED, never a pass. AP4 a file list whose head is not the
checked-out head is not used, both heads are named. The non-empty local diff (AP5) is test_w5_5i_qa_run_clark.k1. Offline: a fake gh on PATH (clone, checkout, pr view, api) and the stub dev/ tools of test_w5_5i."""
import os
import subprocess
import tempfile
import unittest

import test_w5_5c_qa_run_script as c
import test_w5_5i_qa_run_clark as k

FAKE_GH = r'''#!/bin/bash
echo "$*" >> "$FAKE_GH_LOG"
case "$1 $2" in
  "repo clone") git clone -q "$FAKE_GH_ORIGIN" "$4"; exit $?;;
  "pr checkout") git checkout -q pr; exit $?;;
  "pr view") [ -n "${FAKE_STATE_FAIL:-}" ] && exit 1; echo "$FAKE_STATE"; exit 0;;
  "api repos/"*)
    case "$2" in
      */actions/runs*) echo "completed success"; exit 0;;
      */pulls/7/files*) [ -n "${FAKE_FILES_FAIL:-}" ] && exit 1; printf '%b' "$FAKE_FILES"; exit 0;;
      */pulls/7) echo "$FAKE_PHEAD"; exit 0;;
    esac;;
esac
exit 1
'''
FILES = "modified\\ttests/test_a.py\\nremoved\\ttests/test_b.py\\nmodified\\tsrc/m.txt\\n"


def git(cwd, *a):
    return c.git(cwd, *a)


class ClarkMerged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.origin = os.path.join(t, "origin")
        os.makedirs(self.origin)
        git(self.origin, "init", "-q", "-b", "main")
        files = dict(k.BASE_FILES, **{"tests/test_b.py": c.TWO})
        self.put(files)
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "base")
        git(self.origin, "checkout", "-q", "-b", "pr")
        self.put({"tests/test_a.py": c.TWO + "\n# changed\n"})
        git(self.origin, "rm", "-q", "tests/test_b.py")
        git(self.origin, "add", "-A")
        git(self.origin, "commit", "-q", "-m", "the PR")
        self.head = git(self.origin, "rev-parse", "HEAD")
        git(self.origin, "checkout", "-q", "main")
        git(self.origin, "merge", "-q", "--ff-only", "pr")      # merged: main holds the change, the diff of the PR head against main is empty
        self.bindir = os.path.join(t, "bin")
        os.makedirs(self.bindir)
        for p, text in ((os.path.join(self.bindir, "gh"), FAKE_GH), (os.path.join(t, "gate.sh"), '#!/bin/bash\necho "$@" >> "$GATE_LOG"\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')):
            with open(p, "w") as fh:
                fh.write(text)
            os.chmod(p, 0o755)
        self.log = os.path.join(t, "gh.log")

    def put(self, files):
        for rel, text in files.items():
            p = os.path.join(self.origin, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as fh:
                fh.write(text)

    def qa(self, state="MERGED", phead=None, **extra):
        t = self.tmp.name
        env = dict(os.environ, PATH=self.bindir + os.pathsep + os.environ["PATH"], QA_RUNS=os.path.join(t, "runs"), QA_LOADGATE=os.path.join(t, "gate.sh"), FAKE_GH_LOG=self.log,
                   FAKE_GH_ORIGIN=self.origin, FAKE_STATE=state, FAKE_PHEAD=phead or self.head, FAKE_FILES=FILES, GATE_LOG=os.path.join(t, "gate.log"), **extra)
        for n in ("FACTS", "QA_NAMED", "PRE_CI_FROM", "QA_GH", "FAKE_RUN"):
            env.pop(n, None)
        r = subprocess.run(["bash", c.SCRIPT, "--clark", "7"], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()

    def test_ap1_a_merged_clark_pr_takes_its_own_file_list(self):
        rc, out = self.qa()
        self.assertEqual(rc, 1, out)      # the removed test_b.py fails the QA
        self.assertIn("QA_FAILED", out)
        self.assertIn("test_deleted:test_b.py", out)
        self.assertNotIn("no changed tests", out)
        with open(os.path.join(self.tmp.name, "gate.log")) as fh:
            self.assertRegex(fh.read(), r"dev/run_tests\.py --with-quarantined test_a\.py")      # test_a.py ran at the head; src/m.txt is not a test and ran nothing

    def test_ap2_an_open_clark_pr_stays_not_checked(self):
        for state in ("OPEN", "CLOSED"):
            rc, out = self.qa(state=state)
            self.assertEqual(rc, 2, state)
            self.assertIn("NOT_CHECKED no changed tests", out)

    def test_ap3_an_unread_state_or_file_list_is_not_checked(self):
        for extra in ({"FAKE_STATE_FAIL": "1"}, {"FAKE_FILES_FAIL": "1"}):
            rc, out = self.qa(**extra)
            self.assertEqual(rc, 2, out)
            self.assertIn("NOT_CHECKED", out)
            self.assertNotIn("PASS", out)

    def test_ap4_a_file_list_for_another_head_is_not_used_and_both_heads_are_named(self):
        other = "d" * 40
        rc, out = self.qa(phead=other)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT_CHECKED", out)
        self.assertIn(self.head[:8], out)
        self.assertIn(other[:8], out)


if __name__ == "__main__":
    unittest.main()
