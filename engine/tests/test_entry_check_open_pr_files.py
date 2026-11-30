"""entry_check file_clash against the files of open pull requests of other rows (facts key open_pr_files). Plain dicts only."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost.entry_check import entry_check  # noqa: E402


def facts(**kw):
    f = {"ticket": "1582", "files": ["a.py", "b.py"], "busy": []}
    f.update(kw)
    return f


def clash(f):
    r = entry_check(f)
    return [x for x in r["failing"] if x["check"] == "file_clash"], r


class OpenPrFiles(unittest.TestCase):
    def test_open_pr_of_another_row_with_a_shared_file_fails_and_names_row_pr_file(self):
        bad, r = clash(facts(open_pr_files={"1189": {"pr": 2679, "files": ["b.py", "c.py"]}}))
        self.assertEqual(len(bad), 1)
        for s in ("1189", "#2679", "b.py"):
            self.assertIn(s, bad[0]["why"])
        self.assertNotIn("a.py", bad[0]["why"])
        self.assertEqual(r["reason"], "clash")

    def test_only_the_first_three_shared_files_are_named(self):
        fs = ["f%d.py" % i for i in range(5)]
        bad, _ = clash(facts(files=fs, open_pr_files={"7": {"pr": 9, "files": fs}}))
        self.assertIn("f2.py", bad[0]["why"])
        self.assertNotIn("f3.py", bad[0]["why"])

    def test_own_open_pr_does_not_clash_with_itself(self):
        bad, _ = clash(facts(open_pr_files={"1582": {"pr": 5, "files": ["a.py"]}}))
        self.assertEqual(bad, [])

    def test_disjoint_open_pr_passes(self):
        bad, _ = clash(facts(open_pr_files={"1189": {"pr": 2679, "files": ["c.py"]}}))
        self.assertEqual(bad, [])

    def test_busy_clash_still_fails(self):
        bad, _ = clash(facts(busy=[{"ticket": "9", "stage": 3, "files": ["a.py"]}], open_pr_files={}))
        self.assertEqual(len(bad), 1)
        self.assertIn("9", bad[0]["why"])

    def test_busy_and_open_pr_both_named(self):
        bad, _ = clash(facts(busy=[{"ticket": "9", "stage": 3, "files": ["a.py"]}], open_pr_files={"1189": {"pr": 2679, "files": ["b.py"]}}))
        self.assertIn("9", bad[0]["why"])
        self.assertIn("#2679", bad[0]["why"])

    def test_unknown_files_not_checked_as_before(self):
        bad, _ = clash(facts(files=None, open_pr_files={"1189": {"pr": 2679, "files": ["b.py"]}}))
        self.assertEqual(len(bad), 1)
        self.assertTrue(bad[0]["why"].startswith("not checked: "))

    def test_absent_open_pr_files_is_as_before(self):
        bad, _ = clash(facts())
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
