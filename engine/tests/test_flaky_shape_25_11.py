"""25-11 08:24, Lang's list 16 (a regression of e07008c; the Head 08:28, M20245): a NAMED_TEST_FLAKY whose test is no text (a list, an object) held the merge for good, nothing took it away. At the door a test is text or not given; a mark stored before goes by a
TEST_RENAMED_OR_REMOVED with the same value. An unnamed mark goes by an unnamed one. An old log folds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, POINTS, REQ, XT  # noqa: E402

ODD = (["a"], {"a": 1}, [], {}, 5, 0, True, False, [["a"]], {"b": {"c": [1]}, "a": 2})


def up(t):
    t.refused("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
    t.refused("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
    for n in (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1})
    t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})


def merge(t):
    return t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})


class Shape(unittest.TestCase):
    def test_what_is_no_text_is_refused_and_holds_nothing(self):
        for x in ODD:
            t = XT(6)
            self.assertIn("test", t.refused("CI", {"kind": "NAMED_TEST_FLAKY", "test": x}) or "", x)
            self.assertIsNone(merge(t), x)

    def test_text_none_and_not_given_are_taken_and_can_be_cleared(self):
        for ev, clear in (({"test": "a"}, {"test": "a"}), ({}, {}), ({"test": None}, {}), ({"test": "?"}, {}), ({"test": ""}, {"test": ""})):
            t = XT(6)
            self.assertIsNone(t.refused("CI", {"kind": "NAMED_TEST_FLAKY", **ev}), ev)
            self.assertIsNotNone(merge(t), ev)
            self.assertIsNone(t.refused("CI", {"kind": "TEST_RENAMED_OR_REMOVED", **clear}), ev)
            up(t)
            self.assertIsNone(merge(t), ev)

    def test_a_mark_stored_before_goes_by_the_same_value_and_by_no_other(self):
        for x in ODD:
            t = XT(6)
            t._st = t.E.decide(t._st, "CI", {"kind": "NAMED_TEST_FLAKY", "test": x}, t.ts + 1, fold=True)
            t.ts += 60
            for other in (None, "a", ["zz"], {"zz": 1}):
                t.refused("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": other})
            up(t)
            self.assertIn("flaky", merge(t) or "", x)
            self.assertIsNone(t.refused("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": x}), x)
            up(t)
            self.assertIsNone(merge(t), x)

    def test_the_order_of_the_keys_does_not_matter(self):
        t = XT(6)
        t._st = t.E.decide(t._st, "CI", {"kind": "NAMED_TEST_FLAKY", "test": {"b": {"y": 1, "x": 2}, "a": 2}}, t.ts + 1, fold=True)
        t.ts += 60
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": {"a": 2, "b": {"x": 2, "y": 1}}})
        up(t)
        self.assertIsNone(merge(t))

    def test_refused_through_the_ledger_and_kept_in_rejected(self):
        t = L(6)
        self.assertIsNotNone(t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": ["a"]}))
        self.assertEqual(t.con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 1)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
