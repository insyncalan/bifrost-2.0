"""Row 2063 (Bifrost 2.0, G11): every test_sa_* security test is run by engine/run_tests.py in CI, and the listing BIF id to test file holds.
Standard library only: run_tests.py and the workflow are read as text. A new test_sa_* file must be added to LISTING."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "engine" / "tests"
RUN_TESTS = ROOT / "engine" / "run_tests.py"
WORKFLOW = ROOT / ".github" / "workflows" / "bifrost-ci.yml"
BIF = re.compile(r"BIF-\d+")

# BIF id -> the test file that names it (BIF-02, 04, 06, 07 have no file yet; their rows add their ids here)
LISTING = {
    "BIF-01": "test_sa_qa_env_scrub.py",
    "BIF-03": "test_sa_read_full_head.py",
    "BIF-05": "test_sa_merge_gate_files.py",
    "BIF-08": "test_sa_qa_submit_need.py",
    "BIF-09": "test_sa_input_validation.py",
    "BIF-10": "test_sa_input_validation.py",
}


def sa_files():
    return sorted(TESTS.glob("test_sa_*.py"))


def first_line(path):
    return Path(path).read_text().splitlines()[0]


class RunTestsFindsThem(unittest.TestCase):
    def test_run_tests_discovers_the_tests_dir_with_a_pattern_that_matches_every_sa_file(self):
        text = RUN_TESTS.read_text()
        m = re.search(r'discover\(str\(here / "tests"\), pattern="([^"]+)"', text)
        self.assertIsNotNone(m, "run_tests.py does not discover here / tests with a literal pattern")
        files = sa_files()
        self.assertEqual(len(files), 5, [f.name for f in files])
        import fnmatch
        for f in files:
            self.assertTrue(fnmatch.fnmatch(f.name, m.group(1)), "%s not matched by %s" % (f.name, m.group(1)))

    def test_no_sa_file_sits_in_a_subfolder_the_discovery_does_not_enter(self):
        deep = [str(p) for p in TESTS.rglob("test_sa_*.py") if p.parent != TESTS]
        self.assertEqual(deep, [])

    def test_run_tests_does_not_skip_names(self):
        words = re.findall(r"skip|exclude|ignore|deselect", RUN_TESTS.read_text(), re.I)
        self.assertEqual(words, [])

    def test_the_ci_job_runs_run_tests_on_every_pull_request_and_push(self):
        lines = WORKFLOW.read_text().splitlines()
        head = "\n".join(lines[:6])
        self.assertIn("pull_request:", head)
        self.assertRegex(head, r"push:\s*\n\s*branches: \[main\]")
        hits = [i for i, l in enumerate(lines) if l.strip() == "run: python3 engine/run_tests.py"]
        self.assertEqual(len(hits), 1, hits)
        i = hits[0]
        step = [lines[i]]
        j = i - 1
        while j >= 0 and not lines[j].lstrip().startswith("- "):
            step.insert(0, lines[j])
            j -= 1
        step.insert(0, lines[j])
        self.assertFalse([l for l in step if l.strip().startswith("if:")], step)


class EverySaFileNamesItsBifId(unittest.TestCase):
    def test_each_sa_file_names_at_least_one_bif_id_in_its_docstring(self):
        files = sa_files()
        self.assertEqual(len(files), 5)
        for f in files:
            self.assertTrue(BIF.findall(first_line(f)), "%s names no BIF id on line 1" % f.name)

    def test_each_listed_bif_id_is_named_by_its_file_and_the_file_exists(self):
        self.assertEqual(len(LISTING), 6)
        for bif, name in LISTING.items():
            path = TESTS / name
            self.assertTrue(path.is_file(), "%s: %s is missing" % (bif, name))
            self.assertIn(bif, BIF.findall(first_line(path)), "%s: %s does not name it" % (bif, name))

    def test_each_sa_file_is_in_the_listing(self):
        listed = set(LISTING.values())
        unlisted = [f.name for f in sa_files() if f.name not in listed]
        self.assertEqual(unlisted, [], "add the new file's BIF ids to LISTING")


if __name__ == "__main__":
    unittest.main()
