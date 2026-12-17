"""Row 2372: the acceptance-run doc docs/bifrost-acceptance-run-5.md exists, line 1 is the heading, and it holds a table with the columns Run, Date, Ticket, Stage reached and at least one data row. A docs-only row: no code path changes."""
import os
import unittest

DOC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "bifrost-acceptance-run-5.md")


def lines():
    with open(DOC, encoding="utf-8") as f:
        return f.read().splitlines()


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


class AcceptanceDoc5(unittest.TestCase):
    def test_the_acceptance_doc_exists(self):      # AP1
        self.assertTrue(os.path.isfile(DOC), DOC)

    def test_line_one_is_the_heading(self):      # AP2
        self.assertEqual(lines()[0], "# Bifrost acceptance run 5")

    def test_the_table_has_the_four_columns_and_a_row(self):      # AP3: header, separator, 1 or more data rows
        rows = [ln for ln in lines() if ln.strip().startswith("|")]
        self.assertGreaterEqual(len(rows), 3, rows)
        self.assertEqual(cells(rows[0]), ["Run", "Date", "Ticket", "Stage reached"])
        sep = cells(rows[1])
        self.assertTrue(len(sep) == 4 and all(c.strip(":-") == "" and "-" in c for c in sep), rows[1])
        for r in rows[2:]:
            self.assertEqual(len(cells(r)), 4, r)
            self.assertTrue(all(cells(r)), r)


if __name__ == "__main__":
    unittest.main()
