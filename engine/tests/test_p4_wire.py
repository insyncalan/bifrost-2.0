"""P4 done list: every row of the P4 section of docs/implementation-plan.md has exactly one done item (docs/p4-lint/done.json and docs/plan-boxes-p4/done.json),
no id is in two items, and every command names a test module that exists or says "none: <reason>". Files only: no network, no ledger."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "docs" / "implementation-plan.md"
FILES = ("docs/p4-lint/done.json", "docs/plan-boxes-p4/done.json")
OWN = "docs/plan-boxes-p4/done.json"
DONE_BOX = {"D1": "P4-07", "D2": "P4-08", "D3": "P4-09"}      # a Done box keeps its done.json id (plan legend)


def rows():
    text = PLAN.read_text(encoding="utf-8")
    section = re.search(r"^## P4 .*?(?=^## )", text, re.S | re.M).group(0)
    return re.findall(r"^- \[[ x]\] (P4-\d+)", section, re.M)


def items(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))["items"]


def all_items(extra=None):
    got = [(f, i) for f in FILES for i in items(f)]
    return got + (extra or [])


class P4Done(unittest.TestCase):
    def test_the_plan_has_nine_p4_rows(self):
        self.assertEqual(rows(), ["P4-%02d" % n for n in range(1, 10)])

    def test_every_row_has_exactly_one_item_and_no_id_is_twice(self):
        ids = [DONE_BOX.get(i["id"], i["id"]) for _, i in all_items()]
        self.assertEqual(sorted(ids), sorted(rows()))
        self.assertEqual(len(set(i["id"] for _, i in all_items())), len(all_items()))

    def test_every_item_has_the_shape(self):
        for f, i in all_items():
            self.assertTrue({"id", "what", "command", "expected", "passes", "checked"} <= set(i), i["id"])
            self.assertIsInstance(i["passes"], bool, i["id"])
            self.assertEqual(i["passes"], i["checked"] is not None, i["id"])

    def test_the_new_file_ticks_nothing(self):
        for i in items(OWN):
            self.assertEqual((i["passes"], i["checked"]), (False, None), i["id"])

    def test_every_command_names_a_test_module_that_exists_or_says_none(self):
        for f, i in all_items():
            cmd = i["command"]
            if cmd.startswith("none: "):
                self.assertEqual(i["expected"], "not built or not reachable: no command yet", i["id"])
                continue
            mods = re.findall(r"tests\.(\w+)", cmd)
            self.assertTrue(mods, i["id"])
            for m in mods:
                self.assertTrue((ROOT / "engine" / "tests" / (m + ".py")).is_file(), (i["id"], m))

    def test_the_named_tests_exist_in_their_module(self):
        for f, i in all_items():
            mod = re.search(r"tests\.(\w+)", i["command"])
            if not mod:
                continue
            src = (ROOT / "engine" / "tests" / (mod.group(1) + ".py")).read_text(encoding="utf-8")
            for k in re.findall(r"-k (\w+)", i["command"]):
                self.assertIn(k, src, (i["id"], k))


if __name__ == "__main__":
    unittest.main()
