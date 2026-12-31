"""Row 2418 follow-up (Romanoff NOT-COMPLETE done-check on 54e5e054, AP3; Wanda WO-M85602): tools/qa_server/qa_run.sh --clark passes CLARK_CHROME to the clark tests only when it is ONE line, an ABSOLUTE path, an existing executable regular file.
A relative path (even to an existing executable file), a missing path, a file that is not executable and a multi-line value are not passed (the name is absent) AND are said: the verdict line ends with `CLARK_CHROME not used: <why>` and the same line is in <output folder>/clark_chrome.txt.
An unset CLARK_CHROME says nothing. Offline, on the fixtures of test_defect_qa_clark_chrome."""
import glob
import os
import stat
import unittest

import test_defect_qa_clark_chrome as base
import test_w5_5c_qa_run_script as c
import test_w5_5i_qa_run_clark as k


class Valid(unittest.TestCase):
    setUpClass = classmethod(k.Clark.setUpClass.__func__)
    tearDownClass = classmethod(k.Clark.tearDownClass.__func__)
    repo = k.Clark.repo
    qa = k.Clark.qa

    def run_with(self, name, value):
        files = dict(k.BASE_FILES, **{"dev/run_tests.py": base.SEEN})
        repo, b, head = self.repo(name, {"tests/test_a.py": c.TWO + "\n# changed\n"}, base_files=files)
        old = os.environ.get("CLARK_CHROME")
        try:
            os.environ.pop("CLARK_CHROME", None) if value is None else os.environ.__setitem__("CLARK_CHROME", value)
            rc, out = self.qa(repo, b, head)
        finally:
            os.environ.pop("CLARK_CHROME", None) if old is None else os.environ.__setitem__("CLARK_CHROME", old)
        self.assertEqual(rc, 0, out)
        with open(os.path.join(repo, "..", "env_seen.log")) as fh:
            return fh.read().strip().splitlines()[-1].split(" ")[0], out

    def exe(self, name="chrome"):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(p, 0o755)
        return p

    def said(self, name, value, why):
        seen, out = self.run_with(name, value)
        self.assertEqual(seen, "CHROME=<absent>", value)
        self.assertIn("CLARK_CHROME not used: " + why, out.splitlines()[-1])
        files = glob.glob(os.path.join(self.tmp.name, "runs", "*", "clark_chrome.txt")) + glob.glob(os.path.join(self.tmp.name, "**", "clark_chrome.txt"), recursive=True)
        self.assertTrue(any("CLARK_CHROME not used: " + why in open(f).read() for f in files), files)

    def test_a_relative_path_to_an_existing_executable_is_not_passed_and_is_said(self):
        self.said("v1", os.path.relpath(self.exe("rel_chrome")), "not an absolute path")

    def test_a_missing_path_is_not_passed_and_is_said(self):
        self.said("v2", os.path.join(self.tmp.name, "nope"), "not an executable file")

    def test_a_file_that_is_not_executable_is_not_passed_and_is_said(self):
        plain = os.path.join(self.tmp.name, "plain.txt")
        with open(plain, "w") as fh:
            fh.write("x")
        os.chmod(plain, stat.S_IRUSR | stat.S_IWUSR)
        self.said("v3", plain, "not an executable file")

    def test_a_multi_line_value_is_not_passed_and_is_said(self):
        self.said("v4", self.exe("multi") + "\n/bin/sh", "more than one line")

    def test_an_unset_value_says_nothing(self):
        seen, out = self.run_with("v5", None)
        self.assertEqual(seen, "CHROME=<absent>")
        self.assertNotIn("CLARK_CHROME not used", out)

    def test_a_valid_absolute_executable_is_passed_and_says_nothing(self):
        p = self.exe("good")
        seen, out = self.run_with("v6", p)
        self.assertEqual(seen, "CHROME=" + p)
        self.assertNotIn("CLARK_CHROME not used", out)


if __name__ == "__main__":
    unittest.main()
