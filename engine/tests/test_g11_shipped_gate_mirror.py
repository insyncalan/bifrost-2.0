"""Row 2024: the repo copy of the stage-7 gate mirrors the tower's `shipped` disposition (Alan 03-12). Reads the source text; nothing runs the tower file."""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
from bifrost import gh_state_writer  # noqa: E402

GUARD = os.path.join(ROOT, "tower-ref", "ledger_guard.py")
OLD4 = ("not-planned", "not_planned", "duplicate", "superseded")
TEXT = "no PR on the row and no disposition (not-planned|duplicate|superseded|shipped with a stated reason): a row with no PR cannot be 'merged'"


def guard_src():
    with open(GUARD, encoding="utf-8") as f:
        return f.read()


def noplan():
    m = re.search(r"^NOPLAN = (\(.*\))$", guard_src(), re.M)
    return ast.literal_eval(m.group(1))


class Mirror(unittest.TestCase):
    def test_noplan_tuple_has_shipped_and_matches_the_live_file(self):
        self.assertEqual(noplan(), ("not-planned", "not_planned", "duplicate", "superseded", "shipped"))

    def test_stage7_refusal_names_shipped(self):
        src = guard_src()
        self.assertIn(TEXT, src)
        self.assertNotIn("(not-planned|duplicate|superseded with a stated reason)", src)

    def test_missing_for_stage7_names_shipped(self):
        got = gh_state_writer.missing_for_stage7({})
        self.assertEqual(got, [TEXT])

    def test_shipped_disposition_passes_the_no_pr_check(self):
        ok = gh_state_writer.missing_for_stage7({"disposition": {"kind": "shipped", "reason": "released in v1.1"}})
        self.assertNotIn(TEXT, ok)
        self.assertEqual(ok, [])
        self.assertEqual(gh_state_writer.missing_for_stage7({}), [TEXT])
        self.assertEqual(gh_state_writer.missing_for_stage7({"disposition": {"kind": "shipped", "reason": "  "}}), [TEXT])
        self.assertEqual(gh_state_writer.missing_for_stage7({"disposition": {"kind": "shipped"}}), [TEXT])

    def test_the_four_old_dispositions_still_pass(self):
        for k in OLD4:
            self.assertEqual(gh_state_writer.missing_for_stage7({"disposition": {"kind": k, "reason": "r"}}), [], k)
        self.assertEqual(gh_state_writer.missing_for_stage7({"disposition": {"kind": "other", "reason": "r"}}), [TEXT])
        self.assertEqual(noplan()[:4], OLD4)


if __name__ == "__main__":
    unittest.main()
