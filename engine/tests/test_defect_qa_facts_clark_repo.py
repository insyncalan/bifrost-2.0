"""qa_facts_make --clark-repo DIR: a row whose gh_state.repo is insyncalan/clark reads its base and its changed tests from the clark checkout, not from --repo (the bifrost checkout), where the clark head does not exist and the row was NOT CHECKED with "the base could not be read".
Fake KV rows, fake run folders, injected git readers, a temp HOME: no real git, KV, GitHub or clock (same fixtures as test_g11_v1_qa_facts_make)."""
import atexit
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from tests import test_g11_v1_qa_facts_make as g  # noqa: E402
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import qa_facts_make as qfm  # noqa: E402
BIFROST = "/some/checkout"
CLARK = tempfile.mkdtemp(prefix="clark-checkout-")      # row 2423 AP4: --clark-repo must be a real folder now
atexit.register(shutil.rmtree, CLARK, True)


def clark_row(n, pr, head=g.H):
    r = g.row(n, pr, head)
    r["gh_state"]["repo"] = "insyncalan/clark"
    return r


class ClarkRepo(g.Base):
    def run_main(self, rows, *args):
        """-> (code, text, calls): calls = [(reader, repo)] from the injected git readers"""
        calls = []

        def merge_base(repo, head):
            calls.append(("base", repo, head))
            return g.BASE

        def changed(repo, base, head):
            calls.append(("changed", repo, head))
            return list(g.CHANGED)
        argv = ["--repo", BIFROST, "--runs", self.runs, "--bodies", self.bodies] + list(args)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = qfm.main(argv, out=print, kv_open=lambda: g.Handle(rows), runner=self.runner, merge_base=merge_base, changed=changed)
        return code, buf.getvalue(), calls

    def test_a_clark_row_reads_its_base_and_changed_tests_from_the_clark_checkout(self):
        g.make_run(self.runs, 88, g.H, "QA 88 %s PASS" % g.H[:8], g.GOOD, g.CI_OK)
        code, text, calls = self.run_main({"1991": clark_row(1991, 88)}, "--clark-repo", CLARK)
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [("base", CLARK, g.H), ("changed", CLARK, g.H)])
        entry = json.loads(text[text.index("{"):text.index("would write")])["1991"]
        self.assertEqual(entry["start"]["repo"], CLARK)

    def test_a_bifrost_row_keeps_the_repo_even_with_clark_repo_given(self):
        g.make_run(self.runs, 77, g.H, "QA 77 %s PASS" % g.H[:8], g.GOOD, g.CI_OK)
        code, text, calls = self.run_main({"1991": g.row(1991, 77)}, "--clark-repo", CLARK)
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [("base", BIFROST, g.H), ("changed", BIFROST, g.H)])

    def test_two_rows_in_one_pass_each_use_their_own_checkout(self):
        g.make_run(self.runs, 77, g.H, "QA 77 %s PASS" % g.H[:8], g.GOOD, g.CI_OK)
        g.make_run(self.runs, 88, g.H2, "QA 88 %s PASS" % g.H2[:8], g.GOOD, g.CI_OK)
        code, text, calls = self.run_main({"1991": g.row(1991, 77), "1992": clark_row(1992, 88, g.H2)}, "--clark-repo", CLARK)
        self.assertEqual(code, 0, text)
        self.assertIn(("base", BIFROST, g.H), calls)
        self.assertIn(("base", CLARK, g.H2), calls)

    def test_without_clark_repo_a_clark_row_still_uses_repo(self):
        g.make_run(self.runs, 88, g.H, "QA 88 %s PASS" % g.H[:8], g.GOOD, g.CI_OK)
        with tempfile.NamedTemporaryFile("w", suffix=".json") as bf:      # row 2423 AP2: with no --clark-repo a clark row is NOT CHECKED unless a base file gives its base (see test_defect_qa_facts_clark_repo_checks); the old path then still reads --repo
            json.dump({"1991": g.BASE}, bf)
            bf.flush()
            code, text, calls = self.run_main({"1991": clark_row(1991, 88)}, "--base-file", bf.name)
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [("changed", BIFROST, g.H)])


class Wrapper(unittest.TestCase):
    """tools/qa_facts_run.py hands --clark-repo to qa_facts_make, and only there"""
    def go(self, *extra):
        import datetime
        import qa_facts_run as W
        with tempfile.TemporaryDirectory() as t:
            sd = os.path.join(t, "state")
            os.makedirs(sd)
            bodies = os.path.join(t, "bodies.json")
            with open(bodies, "w") as f:
                json.dump({}, f)
            calls = []

            def runner(cmd):
                calls.append(cmd)
                return 0, "ok line\n"
            argv = ["--state-dir", sd, "--bodies", bodies, "--repo", BIFROST, "--runs", os.path.join(t, "runs")] + list(extra)
            with contextlib.redirect_stderr(io.StringIO()):
                code = W.main(argv, runner=runner, now=lambda: datetime.datetime(2026, 12, 7, 10, 0), out=lambda x: None)
        return code, calls

    def test_the_wrapper_passes_clark_repo_to_qa_facts_make(self):
        code, calls = self.go("--clark-repo", CLARK)
        make = [c for c in calls if os.path.basename(c[1]) == "qa_facts_make.py"][0]
        self.assertIn("--clark-repo", make)
        self.assertEqual(make[make.index("--clark-repo") + 1], CLARK)

    def test_without_it_the_command_has_no_clark_repo(self):
        code, calls = self.go()
        make = [c for c in calls if os.path.basename(c[1]) == "qa_facts_make.py"][0]
        self.assertNotIn("--clark-repo", make)


if __name__ == "__main__":
    unittest.main()
