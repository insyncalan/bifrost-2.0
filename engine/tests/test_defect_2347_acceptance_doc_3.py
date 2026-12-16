"""Row 2347: the acceptance-run doc docs/bifrost-acceptance-run-3.md exists and has exactly 3 lines: a heading, a `Stages passed:` line, a `NOT CHECKED:` line. A docs-only row: no code path changes."""
import os
import unittest

DOC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "bifrost-acceptance-run-3.md")


def lines():
    with open(DOC, encoding="utf-8") as f:
        return f.read().splitlines()


class AcceptanceDoc3(unittest.TestCase):
    def test_the_acceptance_doc_exists(self):      # AP1
        self.assertTrue(os.path.isfile(DOC), DOC)

    def test_the_doc_has_three_lines(self):      # AP2: exactly 3 lines
        self.assertEqual(len(lines()), 3)

    def test_line_one_is_the_heading(self):      # AP2
        self.assertTrue(lines()[0].startswith("# Bifrost acceptance run (row 2347)"), lines()[0])

    def test_line_two_starts_with_stages_passed(self):      # AP3
        self.assertTrue(lines()[1].startswith("Stages passed:"), lines()[1])

    def test_line_three_starts_with_not_checked(self):      # AP2
        self.assertTrue(lines()[2].startswith("NOT CHECKED:"), lines()[2])


if __name__ == "__main__":
    unittest.main()
