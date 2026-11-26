"""25-11 09:17 and 10:29, ruling c (M20417, M20571, PROVISIONAL; ruling C, Wanda 01:25: an alarm to the Head, the Head decides); released by ALAN 10:28: a revert or a wrong tag told on a closed row lands only at the Head's REOPEN. A row that a GitHub look opens
keeps the alarm and stands as it stood; the Head closes and reopens it, or tells the fact again: then the alarm is settled. What was REFUSED while it was closed lands at a look as before (F18)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1, POINTS  # noqa: E402

REVERT, WRONG = {"kind": "PR_REVERTED"}, {"kind": "WRONG_TAG"}


def looked(*late):
    t = L(8)
    t.do("CI", OBS(t, "closed"))
    for ev in late:
        assert t.do("CI", dict(ev)) is None
    assert t.do("CI", OBS(t, "open")) is None and t.s["closed"] is None
    return t


class Look(unittest.TestCase):
    def test_a_look_lands_no_alarm_and_the_head_stays_told(self):
        for late, word in (((REVERT,), "PR_REVERTED"), ((WRONG,), "WRONG_TAG"), ((REVERT, WRONG), "PR_REVERTED")):
            t = looked(*late)
            self.assertEqual((t.s["stage"], bool(t.s["merged"]), bool(t.s["tag"].get("wrong"))), (7, True, False), word)
            self.assertIn(word, t.s["late_alarm"]["text"])
            self.assertEqual((t.s["late_alarm"]["to"], len(t.s["late_alarm"]["events"])), ("Head", len(late)))
            self.assertTrue(t.rebuilt_equal())

    def test_it_lands_once_when_the_head_closes_and_reopens_the_row(self):
        for late in ((REVERT,), (WRONG,), (WRONG, REVERT)):
            t = looked(*late)
            t.do("Head", dict(CLOSE))
            self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
            self.assertIsNone(t.s["late_alarm"])
            self.assertEqual((t.s["merged"] is None) if REVERT in late else t.s["tag"]["wrong"], True)
            self.assertTrue(t.rebuilt_equal())

    def test_told_again_on_the_open_row_it_is_settled_and_lands_no_second_time(self):
        t = looked(REVERT)
        self.assertIsNone(t.do("CI", dict(REVERT)))
        self.assertEqual((t.s["merged"], t.s["late_alarm"]), (None, None))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40}))
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertIsNotNone(t.s["merged"])
        self.assertTrue(t.rebuilt_equal())
        u = looked(WRONG)
        u.do("CI", dict(WRONG))
        self.assertEqual((u.s["tag"]["wrong"], u.s["late_alarm"]), (True, None))
        v = looked(WRONG, REVERT)                                                                      # one of two is told again: the other's alarm stays
        v.do("CI", dict(WRONG))
        self.assertEqual([e["kind"] for e in v.s["late_alarm"]["events"]], ["PR_REVERTED"])
        self.assertNotIn("WRONG_TAG", v.s["late_alarm"]["text"])

    def test_a_late_fact_of_the_next_close_is_told_apart_from_one_told_on_the_open_row(self):
        t = looked(WRONG)
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.4.0"})                                          # a new tag: the old one's alarm is about a tag the row no longer holds
        self.assertIsNone(t.s["late_alarm"])
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertFalse(t.s["tag"].get("wrong"))
        u = looked(REVERT)
        u.do("CI", dict(REVERT, pr=9))                                                                 # about another PR: the alarm stays
        self.assertIsNotNone(u.s["late_alarm"])
        u.do("Head", dict(CLOSE))
        u.do("CI", dict(REVERT))
        self.assertEqual(len(u.s["late_alarm"]["events"]), 2)
        u.do("Head", {"kind": "REOPEN"})
        self.assertEqual((u.s["merged"], u.s["late_alarm"]), (None, None))
        self.assertTrue(u.rebuilt_equal())

    def test_what_was_refused_lands_at_a_look_as_before(self):
        t = L(8)
        t.do("CI", OBS(t, "closed"))
        t.do("CI", dict(REVERT))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2"})
        t.do("CI", OBS(t, "open"))
        self.assertEqual((t.s["body_hash"], bool(t.s["merged"]), bool(t.s["late_alarm"])), ("v2", True, True))
        self.assertTrue(t.rebuilt_equal())

    def test_a_log_that_landed_it_at_a_look_folds_as_it_did(self):
        from bifrost import ledger
        t = L(8)
        t.do("CI", OBS(t, "closed"))
        t.do("CI", dict(REVERT))
        t.ts += 60
        st = ledger.load_state(t.con, "T")
        from xhelpers import XE
        opened = XE.decide(st, "CI", {**OBS(t, "open"), "lands": "ledger"}, t.ts, fold=True)                  # as 05f621a to 4a2ae7b wrote it, the revert as its own event after it
        self.assertIsNone(opened["context"]["late_alarm"])
        self.assertIsNone(XE.decide(opened, "CI", dict(REVERT), t.ts, fold=True)["context"]["merged"])

    def test_reopen_lands_as_before(self):
        t = L(8)
        t.do("CI", OBS(t, "closed"))
        t.do("CI", dict(REVERT))
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["merged"], t.s["late_alarm"]), (None, None))


if __name__ == "__main__":
    unittest.main()
