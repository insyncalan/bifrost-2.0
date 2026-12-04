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
DRAFT_IF = "if: github.event.pull_request.draft == false || startsWith(github.head_ref, 'mergify/merge-queue/')"

# BIF id -> the test file that names it (BIF-04 has no file yet; its row adds its id here)
LISTING = {
    "BIF-01": "test_sa_qa_env_scrub.py",
    "BIF-02": "test_sa_ledger_authority.py",
    "BIF-03": "test_sa_read_full_head.py",
    "BIF-04": "test_sa_collector_row_attribution.py",
    "BIF-05": "test_sa_merge_gate_files.py",
    "BIF-06": "test_sa_ledger_authority.py",
    "BIF-07": "test_sa_ledger_authority.py",
    "BIF-08": "test_sa_qa_submit_need.py",
    "BIF-09": "test_sa_input_validation.py",
    "BIF-10": "test_sa_input_validation.py",
}
# a follow-up file that names no BIF id itself -> the listed file whose ids it covers
COMPANIONS = {"test_sa_qa_submit_need_pins.py": "test_sa_qa_submit_need.py", "test_sa_qa_submit_read_cap.py": "test_sa_qa_submit_need.py",
              "test_sa_db_perms_symlink.py": "test_sa_ledger_authority.py", "test_sa_ledger_forged_role.py": "test_sa_ledger_authority.py",
              "test_sa_ledger_writer_check.py": "test_sa_ledger_authority.py", "test_sa_ledger_writer_column.py": "test_sa_ledger_authority.py",
              "test_sa_ledger_marker_race.py": "test_sa_ledger_authority.py"}


def sa_files():
    return sorted(TESTS.glob("test_sa_*.py"))


def first_line(path):
    return Path(path).read_text().splitlines()[0]


def skip_ways(text):
    """AP3: every way found in run_tests.py or the run line of dropping tests from the run."""
    pats = [r"skip", r"exclude", r"ignore", r"deselect", r"marker", r"filter", r"testNamePatterns",
            r"(?<![\w-])--?(?:k|m|ignore|deselect|exclude)\b", r"\|\|\s*true", r"\.remove\(", r"\bdel\s"]
    return [m.group(0) for pat in pats for m in re.finditer(pat, text, re.I)]


def workflow_problems(text):
    """AP4: the ways the CI job can silently not run run_tests.py; an empty list means it runs on every pull request and push."""
    lines = text.splitlines()
    out = []
    on = []
    start = [n for n, l in enumerate(lines) if l.rstrip() == "on:"]
    for l in lines[start[0] + 1:] if start else []:
        if l and not l[0].isspace():
            break
        on.append(l)
    on_text = "\n".join(on)
    if "pull_request:" not in on_text:
        out.append("no pull_request trigger")
    if not re.search(r"push:\s*\n\s*branches: \[main\]", on_text):
        out.append("no push to main trigger")
    if re.search(r"^\s*(paths|paths-ignore|branches-ignore|tags|tags-ignore):", on_text, re.M):
        out.append("a paths or ignore filter on the trigger")
    hits = [i for i, l in enumerate(lines) if l.strip() == "run: python3 engine/run_tests.py"]
    if len(hits) != 1:
        return out + ["run step count %d" % len(hits)]
    i = hits[0]
    j = i
    while j >= 0 and not lines[j].lstrip().startswith("- "):
        j -= 1
    ind = len(lines[j]) - len(lines[j].lstrip())
    e = i + 1
    while e < len(lines) and (not lines[e].strip() or len(lines[e]) - len(lines[e].lstrip()) > ind):
        e += 1
    step = lines[j:e]      # the whole step item: keys after run: count too
    k = j
    while k >= 0 and lines[k].strip() != "steps:":
        k -= 1
    m = k
    while m >= 0 and not re.match(r"^  [\w-]+:\s*$", lines[m]):
        m -= 1
    job = lines[m:k + 1]
    for name, part in (("step", step), ("job", job)):
        for l in part:
            t = l.strip()
            if t.startswith("if:") and not (name == "job" and t == DRAFT_IF):
                out.append("%s has a condition: %s" % (name, t))
            if t.startswith("continue-on-error:"):
                out.append("%s has continue-on-error" % name)
    return out


class RunTestsFindsThem(unittest.TestCase):
    def test_run_tests_discovers_the_tests_dir_with_a_pattern_that_matches_every_sa_file(self):
        text = RUN_TESTS.read_text()
        m = re.search(r'discover\(str\(here / "tests"\), pattern="([^"]+)"', text)
        self.assertIsNotNone(m, "run_tests.py does not discover here / tests with a literal pattern")
        files = sa_files()
        self.assertTrue(files)
        import fnmatch
        matched = [f for f in files if fnmatch.fnmatch(f.name, m.group(1))]
        self.assertEqual(len(matched), len(files), [f.name for f in files if f not in matched])

    def test_no_sa_file_sits_in_a_subfolder_the_discovery_does_not_enter(self):
        deep = [str(p) for p in TESTS.rglob("test_sa_*.py") if p.parent != TESTS]
        self.assertEqual(deep, [])

    def test_run_tests_does_not_skip_names(self):
        self.assertEqual(skip_ways(RUN_TESTS.read_text()), [])

    def test_skip_check_sees_each_way_of_dropping_tests(self):
        for bad in ("suite = x  # skip", "exclude = ['a']", "--ignore=tests/a.py", "pytest -k 'not sa'", "-m 'not slow'",
                    "--deselect a", "main() || true", "suite.remove(t)", "del suite[0]", "filter(f, suite)"):
            self.assertTrue(skip_ways(bad), bad)
        for good in ("suite = discover(here, pattern='test_*.py')", "sys.exit(0 if result.wasSuccessful() else 1)",
                     "pattern = 'test_*.py'  # -> every file"):
            self.assertEqual(skip_ways(good), [], good)

    def test_the_ci_job_runs_run_tests_on_every_pull_request_and_push(self):
        self.assertEqual(workflow_problems(WORKFLOW.read_text()), [])

    def test_workflow_check_sees_each_way_a_step_can_silently_not_run(self):
        base = ("name: x\non:\n  pull_request:\n  push:\n    branches: [main]\njobs:\n  engine:\n"
                "    runs-on: ubuntu-latest\n    steps:\n      - uses: a/b@1\n      - name: t\n        run: python3 engine/run_tests.py\n")
        self.assertEqual(workflow_problems(base), [])
        self.assertEqual(workflow_problems(base + "      - name: after\n        if: always()\n        run: echo done\n"), [])      # a LATER step may carry its own if:
        bad = {
            "step continue-on-error": base.replace("        run:", "        continue-on-error: true\n        run:"),
            "job continue-on-error": base.replace("    runs-on", "    continue-on-error: true\n    runs-on"),
            "step if false": base.replace("        run:", "        if: false\n        run:"),
            "step if expression false": base.replace("        run:", "        if: ${{ false }}\n        run:"),
            "job if false": base.replace("    runs-on", "    if: false\n    runs-on"),
            "paths filter": base.replace("  pull_request:\n", "  pull_request:\n    paths: ['docs/**']\n"),
            "paths-ignore filter": base.replace("    branches: [main]\n", "    branches: [main]\n    paths-ignore: ['engine/**']\n"),
            "no push trigger": base.replace("  push:\n    branches: [main]\n", ""),
            "run with or true": base.replace("run_tests.py", "run_tests.py || true"),
            "step if false after run": base + "        if: false\n",
            "step continue-on-error after run": base + "        continue-on-error: true\n",
            "step if false after run, another step follows": base + "        if: false\n      - name: after\n        run: echo done\n",
        }
        for name, text in bad.items():
            self.assertTrue(workflow_problems(text), name)


class EverySaFileNamesItsBifId(unittest.TestCase):
    def test_each_sa_file_names_at_least_one_bif_id_in_its_docstring(self):
        files = sa_files()
        self.assertTrue(files)
        for f in files:
            if f.name in COMPANIONS:
                parent = TESTS / COMPANIONS[f.name]
                self.assertTrue(BIF.findall(first_line(parent)), "%s: its file %s names no BIF id" % (f.name, parent.name))
                continue
            self.assertTrue(BIF.findall(first_line(f)), "%s names no BIF id on line 1" % f.name)

    def test_each_listed_bif_id_is_named_by_its_file_and_the_file_exists(self):
        self.assertTrue(LISTING)
        for bif, name in LISTING.items():
            path = TESTS / name
            self.assertTrue(path.is_file(), "%s: %s is missing" % (bif, name))
            self.assertIn(bif, BIF.findall(first_line(path)), "%s: %s does not name it" % (bif, name))
        for name, parent in COMPANIONS.items():
            self.assertTrue((TESTS / name).is_file(), name)
            self.assertIn(parent, LISTING.values(), "%s: its file %s is not listed" % (name, parent))

    def test_each_sa_file_is_in_the_listing(self):
        listed = set(LISTING.values()) | set(COMPANIONS)
        unlisted = [f.name for f in sa_files() if f.name not in listed]
        self.assertEqual(unlisted, [], "add the new file's BIF ids to LISTING")


if __name__ == "__main__":
    unittest.main()
