"""Row 2059 (Bifrost 2.0, G11): docs/owner-switch-table.md has one row per job that docs/bifrost-go-live.md still lists as 'owner to confirm'; the switch cell equals the go-live cell; owner before equals the go-live owner cell; owner after is a roster role or the words 'owner to confirm'; a go cell is a quote form or those words; every row has an evidence cell naming its tool."""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
CONFIRM = "owner to confirm"
ROSTER = ("release lead", "board lead", "pickup lead")
GO_FORM = re.compile(r'^Project owner \d\d-\d\d \d\d:\d\d ".+"$')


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
        if c[5] == CONFIRM:
            out[c[0]] = (c[4], c[1])
    return out


def want_tool(job):
    return golive_unowned()[job][1]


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
            self.assertEqual(r[2], CONFIRM, r)
            self.assertTrue(r[3] in ROSTER or r[3] == CONFIRM, r)

    def test_every_row_carries_the_owners_go(self):
        for r in self.rows:
            self.assertTrue(GO_FORM.match(r[4]) or r[4] == CONFIRM, r)
            if r[4] != CONFIRM:
                self.assertIn(r[3], ROSTER, r)

    def test_the_switch_cell_matches_the_go_live_doc(self):
        want = golive_unowned()
        for r in self.rows:
            self.assertEqual(r[1], want[r[0]][0], r)

    def test_every_row_has_evidence_naming_its_tool(self):
        for r in self.rows:
            self.assertIn(want_tool(r[0]), r[5], r)

    def test_the_doc_says_the_owner_flips_the_switch(self):
        self.assertIn("the switch is set by the named owner, never by the builder", self.text.replace("The switch", "the switch"))
        self.assertIn("go record", self.text)


if __name__ == "__main__":
    unittest.main()
