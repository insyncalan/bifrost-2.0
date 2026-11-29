"""W10-4b: the three skills added from the repeated jobs (build a row to a draft PR, read a guarded PR, work while GraphQL is limited) pass the same front-matter check as the first four, and each holds the steps that make it safe (functional, regression)."""
import tempfile
import unittest
from pathlib import Path

from test_w10_4_skills import ROOT, problems, text

NEW = ["build-a-row-to-draft-pr", "read-a-guarded-pr", "work-while-graphql-is-limited"]


class MoreSkills(unittest.TestCase):
    def test_the_three_pass_the_same_check_as_the_first_four(self):
        self.assertEqual(problems(ROOT, NEW), [])

    def test_a_missing_one_is_a_failure(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(len(problems(d, NEW)), 3)

    def test_the_build_skill_scans_before_the_push_and_opens_a_draft(self):
        t = text(NEW[0])
        self.assertLess(t.index("ci_scan.py --base origin/main --head HEAD"), t.index("push the branch"))
        self.assertIn("DRAFT", t)
        self.assertIn("core_select.py --write", t)

    def test_the_guarded_read_runs_the_manifest_check_and_sends_a_read_line_on_the_head(self):
        t = text(NEW[1])
        self.assertIn("core_select.py --check", t)
        self.assertIn("READ <PR> <sha8> APPROVE|CHANGES", t)
        self.assertIn("NOT CHECKED", t)

    def test_the_graphql_skill_uses_rest_and_plain_git_and_never_retries(self):
        t = text(NEW[2])
        self.assertIn("gh api repos/", t)
        self.assertIn("git clone https://github.com/", t)
        self.assertIn("do not retry in a loop", t)


if __name__ == "__main__":
    unittest.main()
