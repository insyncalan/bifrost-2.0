"""Forward-moves: bifrost/back_move.py --to 2|3|4|5 with --done-check. Only rows of rules/transitions.json that need nothing but the event type are emitted (source forward-move);
a path that needs a result, a head, a pr or a QA verdict is refused with the guard named (file:line) and nothing is written."""
import json
import os
import unittest

from bifrost import back_move as bm
from bifrost import db
from tests.test_back_move import TS, BackMove, count, state_of

DC = "done-check comment 4711 at 29-11 09:10"


class Plan(BackMove):
    def test_plan_to_5_is_one_merged_row_from_1_2_3(self):
        for frm in ("1", "2", "3"):
            with self.subTest(frm=frm):
                got = bm.plan(bm.load_rules(), frm, "5")
                self.assertEqual([(a, e, b) for a, e, b in got], [(frm, "MERGED", "5")])

    def test_plan_to_2_from_3_and_5_uses_the_back_rows(self):
        self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), "3", "2")], ["QA_FAILED"])
        self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), "5", "2")], ["PR_REVERTED"])

    def test_no_emittable_path_from_1_to_2_3_4(self):
        for to in ("2", "3", "4"):
            self.assertIsNone(bm.plan(bm.load_rules(), "1", to), to)
        self.assertIsNone(bm.plan(bm.load_rules(), "3", "4"))     # QA_PASSED is a QA verdict: never emitted

    def test_backward_plans_are_unchanged(self):
        self.assertEqual([e for _, e, _ in bm.plan(bm.load_rules(), "3", "0")], ["QA_FAILED", "BUILD_STOPPED", "BODY_CHANGED"])
        self.assertIsNone(bm.plan(bm.load_rules(), "0", "1"))

    def test_blockers_name_the_guard_with_file_and_line(self):
        got = bm.blockers(bm.load_rules(), "1", "3")
        text = "\n".join(got)
        self.assertIn("T07 BUILD_ENTRY_CHECKED", text)
        self.assertIn("T13 BUILD_EXIT_CHECKED", text)
        self.assertIn("'result': ['pass']", text)
        self.assertRegex(text, r"rules/transitions\.json:\d+")
        self.assertIn("transitions.mjs:19", text)
        line = int(text.split("rules/transitions.json:")[1].split(")")[0].split(";")[0])
        src = open(bm.RULES, encoding="utf-8").read().split("\n")
        self.assertIn('"when"', src[line - 1])
        self.assertIn("QA verdict", "\n".join(bm.blockers(bm.load_rules(), "3", "4")))


if __name__ == "__main__":
    unittest.main()
