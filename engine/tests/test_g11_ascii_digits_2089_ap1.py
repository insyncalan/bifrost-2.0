"""Row 2089 AP1: the Depends on parse of engine/bifrost/entry_facts.py (gather, the digits of the Depends on line) is run for real; a full-width or other non-ASCII digit names no ticket."""
import unittest

from tests.test_entry_facts import Facts as _Facts

BODY = "Fix the thing in `engine/bifrost/a.py`.\nDepends on: #７, ٩ and 7\n\n## Five items\nSize S\nSplit none\n"


class Ap1(unittest.TestCase):
    setUp = _Facts.setUp
    run_ = _Facts.run_
    facts = _Facts.facts

    def test_entry_facts_depends_on_line_takes_ascii_digits_only(self):
        import json
        bodies = {"1233": BODY, "7": "no files", "9": "touches `engine/bifrost/a.py`"}
        json.dump(bodies, open(self.bodies, "w"))
        self.run_("1233", "--bodies", self.bodies)
        self.assertEqual(self.facts()["depends_on"], [{"ticket": "7", "merged": False}])


if __name__ == "__main__":
    unittest.main()
