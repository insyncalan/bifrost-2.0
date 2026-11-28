"""P8-01 inventory: the reused files exist on main at their paths, the four WIP branches are labelled untested."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REUSED = (
    "engine/release/check_release_assets.py",
    "engine/tower/daily_cut.py",
    "engine/tower/done_check.py",
)
WIP = ("n-q77", "n-h3", "y-rt14", "m-ir4")
PLAN_ROW = (
    "P8-01 Reused: CLARK check_release_assets.py (as is; 52 tests ran OK at origin/main 31104fa5c), "
    "TOWER daily_cut.py, done_check.py (`--ref`); WIP n-q77, n-h3, y-rt14, m-ir4 (untested)."
)
# the exact reuse-map lines (docs/reuse-map.md) that carry the four branches
_SHARED = (
    "| wip/n-q77 53dcccb, wip/n-h3 50685e6, wip/y-rt14 dd9d716 | "
    "Released only after the tag check; pull-back; p_tags.py | CHANGES (untested) | P8 |"
)
MAP_LINES = {
    "m-ir4": "| wip/m-ir4 3575272 | IR-4 revert clears checks | CHANGES (untested) | P8 |",
    "n-q77": _SHARED,
    "n-h3": _SHARED,
    "y-rt14": _SHARED,
}


def _read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def _lines_with(text, branch):
    pat = re.compile(r"(?<![\w-])" + re.escape(branch) + r"(?![\w-])")
    return [ln for ln in text.splitlines() if pat.search(ln)]


class P8ReusedInventory(unittest.TestCase):
    def test_reused_files_exist_and_are_not_empty(self):
        self.assertEqual(len(REUSED), 3)
        for rel in REUSED:
            path = os.path.join(ROOT, *rel.split("/"))
            self.assertTrue(os.path.isfile(path), rel)
            self.assertGreater(os.path.getsize(path), 0, rel)

    def test_each_wip_branch_is_on_exactly_one_reuse_map_line_labelled_untested(self):
        text = _read("docs/reuse-map.md")
        for b in WIP:
            lines = _lines_with(text, b)
            self.assertEqual(lines, [MAP_LINES[b]], b)
            cells = [c.strip() for c in lines[0].strip("|").split("|")]
            self.assertEqual(cells[2], "CHANGES (untested)", b)
            self.assertEqual(cells[3], "P8", b)
            self.assertEqual(lines[0].count("CHANGES (untested)"), 1, b)

    def test_no_wip_branch_line_claims_it_is_on_main(self):
        text = _read("docs/reuse-map.md")
        claim = re.compile(r"\bon main\b|\bmerged\b|\bmain\b|\bmaster\b|already in", re.I)
        for b in WIP:
            lines = _lines_with(text, b)
            self.assertTrue(lines, b)
            for ln in lines:
                self.assertIsNone(claim.search(ln), (b, ln))

    def test_plan_row_still_names_exactly_these_files_and_branches(self):
        plan = _read("docs/implementation-plan.md").splitlines()
        rows = [ln for ln in plan if re.match(r"- \[.\] P8-01 ", ln)]
        self.assertEqual(len(rows), 1)
        self.assertEqual(re.sub(r"^- \[.\] ", "", rows[0]), PLAN_ROW)


if __name__ == "__main__":
    unittest.main()
