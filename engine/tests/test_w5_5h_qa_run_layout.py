"""W5-5h: tools/qa_server/qa_run.sh reads only engine/tests (this repo's layout). A head that changes a test file anywhere else (clark keeps its tests in tests/)
must be NOT_CHECKED, exit 2, naming the file: never "tests: none changed ok" and a PASS (found 29-11 on a clark head, where honesty_check saw files: []).
L1 a test file under tests/ changed = NOT_CHECKED, exit 2, names it; L2 the same change next to an engine/tests change is still NOT_CHECKED; L3 a change only under engine/tests is unaffected (PASS);
L4 a non-test file outside engine/tests is not blocked; L5 the NOT_CHECKED line is the last line printed and no PASS word is in it."""
import os
import subprocess
import tempfile
import unittest

import test_w5_5c_qa_run_script as c


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.gate = os.path.join(cls.tmp.name, "gate.sh")
        with open(cls.gate, "w") as fh:
            fh.write('#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def repo(self, name, base_files, head_files):
        repo = os.path.join(self.tmp.name, name)
        os.makedirs(repo)
        c.git(repo, "init", "-q")
        shas = []
        for files, msg in ((base_files, "base"), (head_files, "head")):
            for rel, text in files.items():
                path = os.path.join(repo, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write(text)
            c.git(repo, "add", "-A")
            c.git(repo, "commit", "-q", "-m", msg)
            shas.append(c.git(repo, "rev-parse", "HEAD"))
        return repo, shas[0], shas[1]

    def qa(self, repo, base, head):
        env = dict(os.environ, QA_RUNS=os.path.join(self.tmp.name, "runs"), QA_LOADGATE=self.gate, HONESTY=c.HONESTY)
        for k in ("FACTS", "QA_NAMED", "PRE_CI_FROM"):
            env.pop(k, None)
        r = subprocess.run(["bash", c.SCRIPT, "--repo", repo, "--head", head, "--base", base], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()

    def test_l1_a_test_file_under_tests_is_not_checked(self):
        repo, base, head = self.repo("l1", {"tests/test_x.py": c.TWO}, {"tests/test_x.py": c.THREE})
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 2, out)
        self.assertEqual(out, "QA local %s NOT_CHECKED tests changed outside engine/tests (not this repo's layout): tests/test_x.py" % head[:8])

    def test_l2_next_to_an_engine_tests_change_it_is_still_not_checked(self):
        repo, base, head = self.repo("l2", {"engine/tests/test_a.py": c.TWO, "tests/test_x.py": c.TWO}, {"engine/tests/test_a.py": c.THREE, "tests/test_x.py": c.THREE})
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT_CHECKED tests changed outside engine/tests", out)
        self.assertIn("tests/test_x.py", out)

    def test_l3_a_change_only_under_engine_tests_is_unaffected(self):
        repo, base, head = self.repo("l3", {"engine/tests/test_a.py": c.TWO}, {"engine/tests/test_a.py": c.THREE})
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("QA local %s PASS " % head[:8]), out)

    def test_l4_a_non_test_file_outside_engine_tests_is_not_blocked(self):
        repo, base, head = self.repo("l4", {"engine/tests/test_a.py": c.TWO, "src/m.py": "A = 1\n"}, {"engine/tests/test_a.py": c.THREE, "src/m.py": "A = 2\n"})
        rc, out = self.qa(repo, base, head)
        self.assertEqual(rc, 0, out)

    def test_l5_the_line_has_no_pass_word(self):
        repo, base, head = self.repo("l5", {"tests/test_x.py": c.TWO}, {"tests/test_x.py": c.THREE})
        rc, out = self.qa(repo, base, head)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertNotIn("PASS", out)


if __name__ == "__main__":
    unittest.main()
