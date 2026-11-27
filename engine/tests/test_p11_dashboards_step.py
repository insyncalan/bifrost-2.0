"""P11 cutover steps (order of 27-11-2026 15:2x): the steps name the update of the tower dashboards and of the Bifrost pipeline view, on the day and as a check.
Text checks on docs/p11-cutover/steps.md and steps-done.json; nothing is read from a box. Run: cd engine && python3 -m unittest tests.test_p11_dashboards_step"""
import json
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parents[2] / "docs" / "p11-cutover"


def day_rows():
    text = (DOCS / "steps.md").read_text(encoding="utf-8")
    part = text.split("## B. The day", 1)[1].split("\n## ", 1)[0]
    return [r for r in part.splitlines() if re.match(r"\| B\d+ \|", r)]


class DashboardsStep(unittest.TestCase):
    def test_the_day_names_the_tower_dashboards_and_the_pipeline_view_after_the_import_and_before_the_signature(self):
        rows = day_rows()
        ids = [re.match(r"\| (B\d+) \|", r).group(1) for r in rows]
        hit = [r for r in rows if "dashboard" in r.lower() and "pipeline view" in r.lower()]
        self.assertEqual(len(hit), 1, rows)
        row = hit[0]
        self.assertTrue(ids.index(re.match(r"\| (B\d+) \|", row).group(1)) > ids.index("B5"))     # after the checks of the import
        sign = [i for i, r in enumerate(rows) if "Alan signs" in r]
        self.assertEqual(len(sign), 1, rows)
        self.assertLess(rows.index(row), sign[0])                                                   # before Alan signs
        self.assertIn("Alan's tower dashboards", row)
        self.assertIn("Bifrost pipeline view", row)
        self.assertTrue(row.endswith("| Jarvis names the runner, Wanda verifies |"), row)             # who runs it and who verifies (Wanda 27-11 15:31)
        self.assertIn("checked against the ledger's own count", row)
        self.assertIn("which page and which count", row)

    def test_the_step_is_live_and_run_by_none_of_this_repos_scripts(self):
        text = (DOCS / "steps.md").read_text(encoding="utf-8")
        self.assertIn("The tower dashboards and the pipeline view are LIVE changes", text.split("## LIMIT", 1)[1])
        self.assertIn("## C. Rollback (before B7;", text)
        self.assertIn("After B7 there is no rollback", text)
        self.assertIn("by eye against `dume` counts: NOT CHECKED by any script here", text.split("## LIMIT", 1)[1])
        self.assertIn("Jarvis names the runner, Wanda verifies", text.split("## LIMIT", 1)[1])                                          # the rollback ends where the signature now is

    def test_the_done_list_has_the_dashboards_item_once_and_ticked_only_with_a_checker_note(self):
        items = json.loads((DOCS / "steps-done.json").read_text(encoding="utf-8"))["items"]
        new = [i for i in items if "dashboard" in i["what"].lower()]
        self.assertEqual([i["id"] for i in new], ["S7"])
        s7 = new[0]
        if s7["passes"]:                                    # a tick needs a note saying a checker ran it and what it does not prove
            self.assertIsInstance(s7["checked"], str)
            self.assertIn("a checker, not the builder, ran this command", s7["checked"])
            self.assertIn("not run and not ticked here", s7["checked"])
        else:
            self.assertIsNone(s7["checked"])
        self.assertEqual([i["id"] for i in items][:6], ["S1", "S2", "S3", "S4", "S5", "S6"])


if __name__ == "__main__":
    unittest.main()
