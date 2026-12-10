"""Row 2290: qa_run.sh --repo takes an optional --ref REF so the junit producer's output lands where tools/build_results.py reads it.
End to end: the producer's own qa_run argv is run through the REAL tools/qa_server/qa_run.sh on a tiny real git repo (the stub gate does not write the folder);
FACTS/<ref>-<head8>/junit.xml must come from qa_run.sh itself. No network, no gh."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import build_results  # noqa: E402
import junit_producer_cron as q  # noqa: E402

SCRIPT = str(ROOT / "tools" / "qa_server" / "qa_run.sh")
HONESTY = str(ROOT / "tools" / "honesty_check.py")
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="clark", GIT_AUTHOR_EMAIL="clark@users.noreply.github.com", GIT_COMMITTER_NAME="clark", GIT_COMMITTER_EMAIL="clark@users.noreply.github.com")
TEST_X = "import unittest\n\n\nclass A(unittest.TestCase):\n    def test_one(self):\n        self.assertEqual(1, 1)\n\n    def test_two(self):\n        self.assertEqual(2, 2)\n"
BODY = "Definition of done\nDoD-1 | AP1: x | engine/tests/test_x.py::test_one\nDoD-2 | AP2: y | engine/tests/test_x.py::test_two\n"


def git(cwd, *a):
    return subprocess.run(["git", *a], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.runs = os.path.join(self.tmp, "runs")
        self.gate = os.path.join(self.tmp, "gate.sh")
        Path(self.gate).write_text('#!/bin/bash\nwhile [ $# -gt 0 ] && [ "$1" != env ]; do shift; done\nexec "$@"\n')
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "engine", "tests"))
        git(self.repo, "init", "-q")
        Path(self.repo, "engine", "tests", "keep.txt").write_text("x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        Path(self.repo, "engine", "tests", "test_x.py").write_text(TEST_X)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "head")
        self.head = git(self.repo, "rev-parse", "HEAD")

    def env(self):
        e = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
        e.update(QA_RUNS=self.runs, QA_LOADGATE=self.gate, HONESTY=HONESTY)
        return e

    def qa(self, *extra, named=None, ref_for_named="local"):
        if named is not None:
            Path(self.runs, "named").mkdir(parents=True, exist_ok=True)
            Path(self.runs, "named", ref_for_named + ".txt").write_text(named)
        return subprocess.run(["bash", SCRIPT, "--repo", self.repo, "--head", self.head, "--base", self.base, *extra], env=self.env(), capture_output=True, text=True, timeout=180)


NAMED = "tests/test_x.py::test_one\ntests/test_x.py::test_two\n"


class RefOption(Base):
    def test_without_ref_the_folder_is_still_local(self):
        r = self.qa(named=NAMED)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        j = Path(self.runs, "facts", "local-" + self.head[:8], "junit.xml")
        self.assertTrue(j.is_file())
        self.assertEqual(ET.parse(j).getroot().get("ref"), "local")

    def test_ref_names_the_folder_and_the_junit_root(self):
        for ref in ("5", "row-7"):
            r = self.qa("--ref", ref, named=NAMED, ref_for_named=ref)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("QA %s %s" % (ref, self.head[:8]), r.stdout)
            j = Path(self.runs, "facts", "%s-%s" % (ref, self.head[:8]), "junit.xml")
            self.assertTrue(j.is_file(), r.stdout)
            self.assertEqual(ET.parse(j).getroot().get("ref"), ref)

    def test_a_bad_ref_is_refused_before_any_folder(self):
        for bad in ("", "a/b", "..", "-5", "5" * 41, "x1", "row-", "row-x", "5/../x", "../x", "Local", "row-7 ", "-1"):
            r = self.qa("--ref", bad)
            self.assertEqual(r.returncode, 2, (bad, r.stdout))
            self.assertIn("REFUSED", r.stdout)
            self.assertIn("NOT CHECKED", r.stdout)
            self.assertFalse(os.path.exists(os.path.join(self.runs, "facts")), bad)
        r = subprocess.run(["bash", SCRIPT, "--repo", self.repo, "--head", self.head, "--base", self.base, "--ref"], env=self.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(os.path.join(self.runs, "facts")))
        r = subprocess.run(["bash", SCRIPT, "12", "--ref", "5"], env=self.env(), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)
        self.assertIn("REFUSED", r.stdout)


class ProducerEndToEnd(Base):
    """the producer's real argv, run through the real qa_run.sh by a stub gate that writes nothing itself."""
    def run_tick(self, pr, t):
        calls = []
        outer = self

        def fake(argv, timeout, env=None):
            calls.append(list(argv))
            if argv[0] == "dume":
                return 0, ""
            if argv[0] == "bash":
                i = argv.index("qa_run.sh" if "qa_run.sh" in argv else [a for a in argv if a.endswith("qa_run.sh")][0])
                a = argv[i + 1:]
                a[a.index("--repo") + 1] = outer.repo        # the clone is faked: point at the real tiny repo
                a[a.index("--base") + 1] = outer.base
                e = dict(env or {}, QA_LOADGATE=outer.gate, HONESTY=HONESTY)
                return subprocess.run(["bash", argv[i], *a], env=e, capture_output=True, text=True, timeout=180).returncode, ""
            if "cat-file" in argv:
                return 0, ""
            if "rev-parse" in argv:
                return 0, "d" * 40 + "\n"
            return 0, ""
        row = {"stage_numbering": 2, "stage": 2, "pr": pr, "gh_state": {"head_sha": self.head}}
        if pr is None:
            row["branch"] = "row-%s" % t

        class A:
            pass
        a = A()
        a.runs, a.mirror, a.apply, a.bodies_map = self.runs, os.path.join(self.tmp, "mirror"), True, {t: BODY}
        os.makedirs(os.path.join(a.mirror, q.MIRROR_REPO), exist_ok=True)
        out = []
        rc = q.tick(a, {t: row}, out.append, fake)
        return rc, out, calls

    def test_the_producer_output_is_found_by_build_results(self):
        self.found(5, "1", "5")

    def test_a_branch_only_row_output_is_found_too(self):
        self.found(None, "9", "row-9")

    def found(self, pr, t, ref):
        if True:
            rc, out, calls = self.run_tick(pr, t)
            self.assertEqual(rc, 0, out)
            argv = [c for c in calls if c[0] == "bash"][0]
            self.assertEqual(argv[argv.index("--ref") + 1], ref)
            facts = os.path.join(self.runs, "facts")
            j = os.path.join(facts, "%s-%s" % (ref, self.head[:8]), "junit.xml")
            self.assertTrue(os.path.isfile(j), out)
            root = build_results.read_junit(facts, ref, self.head)      # build_results' own reader: head and root ref must match
            self.assertEqual(root.get("ref"), ref)
            self.assertFalse(os.path.exists(os.path.join(facts, "local-" + self.head[:8], "junit.xml")))

    def test_the_producer_qa_run_argv_carries_ref(self):
        rc, out, calls = self.run_tick(5, "1")
        argv = [c for c in calls if c[0] == "bash"][0]
        self.assertEqual(argv[-2:], ["--ref", "5"])


if __name__ == "__main__":
    unittest.main()
