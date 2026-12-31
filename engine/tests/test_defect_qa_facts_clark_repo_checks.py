"""Row 2423 follow-up (Romanoff NOT-COMPLETE done-check on 905f5608, AP4 and AP2; Wanda WO-M85602).
AP4 a --clark-repo that is not a folder, or is a link, is REFUSED rc 2 before any row is read (no KV open, no git).
AP2 a clark row with no --clark-repo given is NOT CHECKED with a line that says so (and no git read of --repo for it); a base file still wins by the old path; a bifrost row is unchanged.
Same fixtures as test_defect_qa_facts_clark_repo."""
import os
import sys
import tempfile
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from tests import test_defect_qa_facts_clark_repo as base  # noqa: E402
from tests import test_g11_v1_qa_facts_make as g  # noqa: E402


class Checks(base.ClarkRepo):
    def test_a_clark_repo_that_is_not_a_folder_is_refused_before_any_row_is_read(self):
        for bad in ("/no/such/folder", os.path.join(self.runs, "..", "nothing-here")):
            opened = []
            code, text, calls = self.run_main({}, "--clark-repo", bad)
            self.assertEqual(code, 2, text)
            self.assertIn("REFUSED: --clark-repo", text)
            self.assertEqual(calls, [])

    def test_a_clark_repo_that_is_a_file_is_refused(self):
        with tempfile.NamedTemporaryFile() as f:
            code, text, calls = self.run_main({"1": g.row(1, 77)}, "--clark-repo", f.name)
        self.assertEqual(code, 2, text)
        self.assertIn("REFUSED: --clark-repo", text)
        self.assertEqual(calls, [])

    def test_a_clark_repo_that_is_a_link_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            link = os.path.join(d, "link")
            os.symlink(base.CLARK, link)
            code, text, calls = self.run_main({"1": g.row(1, 77)}, "--clark-repo", link)
        self.assertEqual(code, 2, text)
        self.assertIn("REFUSED: --clark-repo", text)
        self.assertEqual(calls, [])

    def test_a_refused_clark_repo_never_opens_the_kv(self):
        import contextlib
        import io
        opened = []
        with contextlib.redirect_stdout(io.StringIO()) as buf, contextlib.redirect_stderr(io.StringIO()):
            code = base.qfm.main(["--repo", base.BIFROST, "--runs", self.runs, "--bodies", self.bodies, "--clark-repo", "/no/such/folder"], out=print, kv_open=lambda: opened.append(1), runner=self.runner)
        self.assertEqual((code, opened), (2, []))

    def test_a_clark_row_without_clark_repo_says_no_clark_repo_was_given(self):
        g.make_run(self.runs, 88, g.H, "QA 88 %s PASS" % g.H[:8], g.GOOD, g.CI_OK)
        code, text, calls = self.run_main({"1991": base.clark_row(1991, 88)})
        self.assertEqual(code, 2, text)
        self.assertIn("NOT CHECKED: ticket 1991:", text)
        self.assertIn("no --clark-repo was given", text)
        self.assertEqual(calls, [])

    def test_a_bifrost_row_without_clark_repo_is_unchanged(self):
        g.make_run(self.runs, 77, g.H, "QA 77 %s PASS" % g.H[:8], g.GOOD, g.CI_OK)
        code, text, calls = self.run_main({"1991": g.row(1991, 77)})
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [("base", base.BIFROST, g.H), ("changed", base.BIFROST, g.H)])


if __name__ == "__main__":
    unittest.main()
