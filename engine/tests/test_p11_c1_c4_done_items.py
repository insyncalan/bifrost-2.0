"""docs/p11-live-steps/done.json names the c1-check and c4-check tests (items S46 and S47): the ids exist once, each command runs the real test classes of
test_p11_c1_c4_checks.py, the Ran count in `expected` is the real count, and an item is ticked only with a checker note. Run: cd engine && python3 -m unittest tests.test_p11_c1_c4_done_items"""
import json
import re
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
DONE = ENGINE.parent / "docs" / "p11-live-steps" / "done.json"
WANT = {"S46": ("c1-check", ["C1"]), "S47": ("c4-check", ["C4", "C4ReadOnly"])}
LIMIT = "crontab text and a scratch ledger only; the live C1 and C4 steps are not run on a real box"


class Items(unittest.TestCase):
    def setUp(self):
        self.items = json.loads(DONE.read_text(encoding="utf-8"))["items"]

    def get(self, i):
        got = [x for x in self.items if x["id"] == i]
        self.assertEqual(len(got), 1, i)
        return got[0]

    def count(self, classes):
        import test_p11_c1_c4_checks as m
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(getattr(m, c)) for c in classes)
        return suite.countTestCases()

    def test_both_ids_exist_once_and_name_the_check(self):
        for i, (name, _) in WANT.items():
            self.assertIn(name, self.get(i)["what"])
            self.assertIn(LIMIT, self.get(i)["what"])

    def test_the_command_names_the_real_classes_and_the_ran_count_is_the_real_count(self):
        for i, (_, classes) in WANT.items():
            item = self.get(i)
            self.assertEqual(re.findall(r"tests\.test_p11_c1_c4_checks\.(\w+)", item["command"]), classes)
            self.assertTrue(item["command"].startswith("cd engine && python3 -m unittest "))
            self.assertIn("Ran %d tests" % self.count(classes), item["expected"])
            self.assertIn("OK", item["expected"])

    def test_passes_false_with_no_note_or_ticked_with_a_checker_note(self):
        for i in WANT:
            item = self.get(i)
            if item["passes"]:
                self.assertIsInstance(item["checked"], dict)
                self.assertIn("limit", item["checked"])
            else:
                self.assertIsNone(item["checked"])


if __name__ == "__main__":
    unittest.main()
