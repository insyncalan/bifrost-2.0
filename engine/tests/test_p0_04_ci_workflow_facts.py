"""P0-04: pin the file and workflow facts of the row "the builder runs the full engine suite once before the PR; Bifrost CI runs it otherwise; no other hand-runs".

Pinned: the rule text in README.md and the framework design, the plan row text (box state ignored), and what .github/workflows/bifrost-ci.yml runs and when.
Not pinnable by a test: that the builder runs the suite once, that agents run only named modules, that nobody else hand-runs the suite (process, nothing enforces it).
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "bifrost-ci.yml"
README = ROOT / "README.md"
DESIGN = ROOT / "docs" / "Bifrost 2.0 Framework Design.md"
PLAN = ROOT / "docs" / "implementation-plan.md"

README_RULE = ("The builder runs the full engine suite once before the PR; otherwise it runs in Bifrost CI. "
               "Agents run only named modules via loadgate -p 70; no other hand-runs of the full suite.")
DESIGN_RULE = ("the builder runs the full engine suite once before the PR and CI runs it otherwise; "
               "no other hand-runs of the engine suite.")
PLAN_ROW = ("P0-04 the builder runs the full engine suite once before the PR; Bifrost CI runs it otherwise; no other hand-runs "
            "(agents run only named modules via loadgate -p 70). Ruling: the Specialist 28-11 07:05, on the reader's read: "
            "plan line 44 wins over the design text.")
RUN_LINES = ["node --version", "npm ci --ignore-scripts --no-audit --no-fund", "bash engine/smoke.sh"]
HEAD = ["name: Bifrost CI", "on:", "  pull_request:", "  push:", "    branches: [main]"]


def text(p):
    return Path(p).read_text(encoding="utf-8")


def run_lines(src):
    return [m.group(1).strip() for m in re.finditer(r"^\s*(?:-\s+)?run:\s*(.+)$", src, re.M)]


def smoke_count(src):
    return len(re.findall(r"^\s*(?:-\s+)?run: bash engine/smoke\.sh$", src, re.M))


class P004WorkflowFacts(unittest.TestCase):
    def test_workflow_triggers_are_exactly_pull_request_and_push_to_main(self):
        self.assertEqual(text(WORKFLOW).splitlines()[:5], HEAD)

    def test_workflow_runs_exactly_these_commands_in_order(self):
        self.assertEqual(run_lines(text(WORKFLOW)), RUN_LINES)

    def test_workflow_runs_the_suite_once_and_only_through_smoke_sh(self):
        src = text(WORKFLOW)
        self.assertEqual(smoke_count(src), 1)
        self.assertNotIn("run_tests", src)
        self.assertNotIn("unittest", src)

    def test_workflow_has_one_job_engine_on_ubuntu_latest(self):
        src = text(WORKFLOW)
        self.assertEqual(re.findall(r"^  (\w[\w-]*):\s*$", src.split("jobs:", 1)[1], re.M), ["engine"])
        self.assertEqual(re.findall(r"^\s*runs-on:\s*(.+)$", src, re.M), ["ubuntu-latest"])

    def test_workflow_takes_node_from_nvmrc_and_nvmrc_exists(self):
        self.assertEqual(re.findall(r"^\s*node-version-file:\s*(.+)$", text(WORKFLOW), re.M), [".nvmrc"])
        self.assertRegex(text(ROOT / ".nvmrc").strip(), r"^\d+\.\d+\.\d+$")

    def test_workflow_installs_xstate_in_engine_xstate(self):
        src = text(WORKFLOW)
        self.assertEqual(re.findall(r"^\s*working-directory:\s*(.+)$", src, re.M), ["engine/xstate"])
        self.assertTrue((ROOT / "engine" / "xstate" / "package-lock.json").is_file())

    def test_smoke_sh_exists_at_the_path_the_workflow_runs(self):
        self.assertTrue((ROOT / "engine" / "smoke.sh").is_file())


class P004ListFormSteps(unittest.TestCase):
    def test_an_extra_list_form_run_step_changes_the_run_lines(self):
        extra = text(WORKFLOW).rstrip("\n") + "\n      - run: echo hi\n"
        self.assertNotEqual(run_lines(extra), RUN_LINES)
        self.assertEqual(run_lines(extra), RUN_LINES + ["echo hi"])

    def test_a_doubled_list_form_smoke_step_counts_twice(self):
        doubled = text(WORKFLOW).rstrip("\n") + "\n      - run: bash engine/smoke.sh\n"
        self.assertEqual(smoke_count(doubled), 2)


class P004RuleText(unittest.TestCase):
    def test_readme_has_the_rule_as_one_whole_line(self):
        self.assertEqual([ln for ln in text(README).splitlines() if "full engine suite" in ln], [README_RULE])

    def test_design_has_the_rule_once(self):
        self.assertEqual(text(DESIGN).count(DESIGN_RULE), 1)

    def test_plan_row_text_is_unchanged_whatever_the_box_state(self):
        rows = [re.sub(r"^- \[[ x]\] ", "", ln) for ln in text(PLAN).splitlines() if re.match(r"^- \[[ x]\] P0-04 ", ln)]
        self.assertEqual(rows, [PLAN_ROW])


if __name__ == "__main__":
    unittest.main()
