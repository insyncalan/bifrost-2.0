"""Row 2059 (Bifrost 2.0, G11): docs/owner-switch-table.md has one row per job that docs/bifrost-go-live.md still lists as 'owner to confirm'; the switch cell equals the go-live cell; an owner cell is a roster name or the pending words; a go cell is a quote form or the pending words."""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
PENDING = "owner to confirm"
ROSTER = ("Jarvis", "Wanda", "Parker")
GO_FORM = re.compile(r'^Alan \d\d-\d\d \d\d:\d\d ".+"$')


def cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read(name):
    with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as f:
        return f.read()


def table_rows(text):
    return [cells(l) for l in text.splitlines() if l.startswith("| `")]


def golive_unowned():
    out = {}
    for c in table_rows(read("bifrost-go-live.md")):
        if c[5] == PENDING:
            out[c[0]] = c[4]
    return out


class Table(unittest.TestCase):
    def setUp(self):
        self.text = read("owner-switch-table.md")
        self.rows = table_rows(self.text)

    def test_one_row_per_unowned_job(self):
        names = [r[0] for r in self.rows]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(set(names), set(golive_unowned()))
        self.assertGreater(len(names), 0)

    def test_every_row_has_one_named_owner(self):
        for r in self.rows:
            self.assertTrue(r[2] in ROSTER or r[2] == PENDING, r)

    def test_every_row_carries_alans_go(self):
        for r in self.rows:
            self.assertTrue(GO_FORM.match(r[3]) or r[3] == PENDING, r)
            if r[3] != PENDING:
                self.assertIn(r[2], ROSTER, r)

    def test_the_switch_cell_matches_the_go_live_doc(self):
        want = golive_unowned()
        for r in self.rows:
            self.assertEqual(r[1], want[r[0]], r)

    def test_the_doc_says_the_owner_flips_the_switch(self):
        self.assertIn("the switch is set by the named owner, never by the builder", self.text.replace("The switch", "the switch"))
        self.assertIn("go record", self.text)


if __name__ == "__main__":
    unittest.main()
