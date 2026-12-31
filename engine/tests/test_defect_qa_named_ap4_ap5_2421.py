"""Row 2421 follow-up (Romanoff NOT-COMPLETE done-check on a2c251a3; Wanda WO-M85233): tools/qa_server/qa_run.sh.
AP4 a name step that fails (the diff or the python that reads it) leaves the derived list empty and the verdict NOT_CHECKED named:<module>, never a pass.
AP5 the 2181 check refuses a changed test file whose name has `#`, `;` or `&` (beside whitespace and glob characters) before any run: rc 2, `NOT_CHECKED unsafe test file name`, pre_ci never called.
Offline like test_defect_qa_merged_named_tests (its fake gh, fake pre_ci and repo are reused)."""
import os
import stat
import subprocess
import unittest

import test_defect_qa_merged_named_tests as M

FAIL_PY = '#!/bin/bash\ncase "$*" in *\'tests/%s.py::%s\'*) exit 3;; esac\nexec REAL "$@"\n'
NEWFILE = M.NEWFILE


class Base(unittest.TestCase):
    setUp = M.QaMergedNamed.setUp
    write = M.QaMergedNamed.write

    def odd_pr(self, name):
        M.git(self.origin, "checkout", "-q", "pr")
        self.write("engine/tests/" + name, NEWFILE)
        M.git(self.origin, "add", "-A")
        M.git(self.origin, "commit", "-q", "-m", "odd name")
        M.git(self.origin, "checkout", "-q", "main")

    def go(self, state="MERGED", fail_py=False):
        t = self.tmp.name
        bindir = self.bindir
        if fail_py:
            real = subprocess.run(["bash", "-c", "command -v python3"], capture_output=True, text=True).stdout.strip()
            p = os.path.join(bindir, "python3")
            with open(p, "w") as fh:
                fh.write(FAIL_PY.replace("REAL", real))
            os.chmod(p, 0o755)
        env = dict(os.environ, PATH=bindir + os.pathsep + os.environ["PATH"], QA_RUNS=self.runs, QA_LOADGATE=os.path.join(t, "gate.sh"), HONESTY=os.path.join(t, "honesty.py"),
                   FAKE_GH_ORIGIN=self.origin, FAKE_GH_STATE=state, PRE_CI_FROM=os.path.join(t, "pre"), FACTS_SEEN=self.seen)
        for k in ("FACTS", "QA_NAMED"):
            env.pop(k, None)
        r = subprocess.run(["bash", M.SCRIPT, "7"], env=env, capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout.strip()


class Ap5(Base):
    def check(self, name):
        self.odd_pr(name)
        rc, out = self.go()
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT_CHECKED unsafe test file name: " + name, out)
        self.assertFalse(os.path.exists(self.seen), "pre_ci must not run")
        self.assertNotIn(" PASS", out)

    def test_a_hash_in_a_changed_test_file_name_is_refused_before_any_run(self):
        self.check("test_odd#hash.py")

    def test_a_semicolon_in_a_changed_test_file_name_is_refused_before_any_run(self):
        self.check("test_odd;semi.py")

    def test_an_ampersand_in_a_changed_test_file_name_is_refused_before_any_run(self):
        self.check("test_odd&amp.py")

    def test_a_clean_name_is_not_refused(self):
        rc, out = self.go()
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(self.seen))


class Ap4(Base):
    def test_a_failed_name_step_leaves_the_list_empty_and_the_verdict_not_checked(self):
        rc, out = self.go(fail_py=True)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT_CHECKED", out)
        self.assertIn("named:", out)
        self.assertNotIn(" PASS", out)
        self.assertTrue(os.path.exists(self.seen))
        import json
        with open(self.seen) as fh:
            self.assertEqual(json.load(fh)["named_tests"], [])


if __name__ == "__main__":
    unittest.main()
