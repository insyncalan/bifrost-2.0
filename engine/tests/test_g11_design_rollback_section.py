"""Row 2057 (G11): docs/design-v2.0.md names KV as the launch design and carries the owner-switch criteria and the rollback steps. Checks the headings only; the words are read by eye (AP5)."""
import re
import unittest
from pathlib import Path

DOC = Path(__file__).resolve().parents[2] / "docs" / "design-v2.0.md"
KV = "KV is the launch design"
SWITCH = "Owner switch: criteria"
BACK = "Rollback: how to go back"


def headings():
    """-> [(line number, heading text)] for every markdown heading outside a code fence."""
    out, fence = [], False
    for n, line in enumerate(DOC.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("```"):
            fence = not fence
        elif not fence:
            m = re.match(r"#{1,6}\s+(.*\S)\s*$", line)
            if m:
                out.append((n, m.group(1)))
    return out


def find(start):
    return [(n, h) for n, h in headings() if h.startswith(start)]


class Sections(unittest.TestCase):
    def test_kv_is_the_launch_design_heading(self):
        self.assertEqual(len(find(KV)), 1)
        text = DOC.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"SQLite is the store|store is Python \+ SQLite", text), [])

    def test_switch_criteria_heading_names_its_gates(self):
        h = find(SWITCH)
        self.assertEqual(len(h), 1)
        for gate in ("compare file cut_ready", "0 diffs", "2 days of dual run"):
            self.assertIn(gate, h[0][1])

    def test_rollback_heading_names_the_four_ways_back(self):
        h = find(BACK)
        self.assertEqual(len(h), 1)
        for way in ("backups", "stage_renumber --back", "stage_events.mode", "old state files kept 14 days"):
            self.assertIn(way, h[0][1])

    def test_the_three_headings_are_in_order(self):
        lines = [find(x)[0][0] for x in (KV, SWITCH, BACK)]
        self.assertEqual(lines, sorted(lines))
        self.assertEqual(len(set(lines)), 3)


if __name__ == "__main__":
    unittest.main()
