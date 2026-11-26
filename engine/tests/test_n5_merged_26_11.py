"""Lang item 2 (N5-merged-oldlog, +B2), 26-11. ALAN 14:31 item 4 (Cap's notes, comms/cap-bifrost2-read-1692807-findings-25-11.md:181): "N5: R11 covers brackets and Unicode forms
at the three doors AND the MERGED door (new)". R11 (CHECKLIST:759): at the door only, never in a replay; old logs fold.
Class MergedDoor is COPIED unchanged from agents-25-11/s72/build/tests/test_alan_1431_25_11.py:18-57 (Hawkeye's s72 tests). Class LangProbe is Lang's probe (W1 skeptic item 2)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_repairs_r_25_11 import merge  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

OWN = "the read is by one who built, fixed or wrote this change"
FORMS = ("(fde-9)", "ｆｄｅ-9", "fde​-9", "<fde-9>", "((FDE-9))")


class MergedDoor(unittest.TestCase):
    def with_read(self, actor):
        t = XT(6)
        t._st["context"]["read"]["actor"] = actor                                                      # (a read stored by older code, or whose reader built it later)
        return t

    def test_the_forms_are_refused_at_merged_and_the_row_says_so(self):
        for actor in FORMS:
            t = self.with_read(actor)
            self.assertIn(OWN, merge(t, H1) or "", actor)
            t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIn(OWN, t.s["blocked_by"] or "", actor)

    def test_the_author_the_fixer_and_a_builder_put_in_place_after_the_read(self):
        for said in ("pm-1",):
            t = self.with_read(f"({said})")
            self.assertIn(OWN, merge(t, H1) or "", said)
        t = XT(6)
        t._st["context"]["read"]["actor"] = "(fx-1)"
        t._st["context"]["fixers"] = ["fx-1"]
        self.assertIn(OWN, merge(t, H1) or "")
        t = XT(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "(bob)", "points": list(POINTS)})
        t.do("FDE", {"kind": "ACTIVITY", "what": "a push", "actor": "bob"})
        up_but_the_read(t)
        self.assertIn(OWN, merge(t, H1) or "")

    def test_another_reader_merges(self):
        for actor in ("r9", "(r9)", "r9 (for fde-9)", "ｒ９"):
            self.assertIsNone(merge(self.with_read(actor), H1), actor)

    def test_an_old_merge_folds(self):
        t = self.with_read("(fde-9)")
        self.assertEqual(XE.decide(t._st, "Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}, t.ts + 60, fold=True)["context"]["stage"], 6)


def up_but_the_read(t):
    t.refused("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})


class LangProbe(unittest.TestCase):
    """Read by a form of bob through the READ_APPROVE door (accepted: bob is nobody on the row yet), then bob is put in place as builder or fixer: MERGED refuses, as '[bob]' does."""
    def read_by(self, actor):
        t = XT(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": actor, "points": list(POINTS)})
        return t

    def test_bob_assigned_builder_after_the_read(self):
        for actor in ("ｂｏｂ", "b​ob", "<bob>", "[bob]"):
            with self.subTest(actor=actor):
                t = self.read_by(actor)
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "bob", "points_hash": t.s["body_hash"]})
                up_but_the_read(t)
                self.assertIn(OWN, merge(t, H1) or "got accepted")

    def test_bob_a_fixer_after_the_read(self):
        for actor in ("ｂｏｂ", "b​ob", "<bob>", "[bob]"):
            with self.subTest(actor=actor):
                t = self.read_by(actor)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 100, "fixed_by": "bob"})
                up_but_the_read(t)
                self.assertIn(OWN, merge(t, H1) or "got accepted")

    def test_the_same_in_a_replay_folds(self):
        for actor in ("ｂｏｂ", "b​ob", "<bob>"):
            with self.subTest(actor=actor):
                t = self.read_by(actor)
                t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 100, "fixed_by": "bob"})
                up_but_the_read(t)
                self.assertEqual(XE.decide(t._st, "Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}, t.ts + 60, fold=True)["context"]["stage"], 6)


if __name__ == "__main__":
    unittest.main()
