"""25-11 10:45, ALAN (the other product faults of Lang's read of 4a2ae7b): finding 18 (LOW, a regression of 3518dd6 against 7f932ab; M20062, FINAL): a row of 8465178 and older may hold its own PR as text that is no number ('#41'). A clean merge state told
of a PR with a number is then no proof for it, as on 7f932ab: nobody can say that it is this one. Not clean it counts (the safe side, Lang 08:48); with no PR named it is about this row."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}


def row(own="#41", state=False):
    """The log of a row at 5 (its merge state is told last), its PR written as older code took it."""
    t, st = XT(6), None
    for by, ev, ts in t.log:
        if ev["kind"] == "MERGE_STATE" and not state:
            continue
        st = XE.decide(st, by, dict(ev, pr=own) if ev["kind"] == "PR_OPENED" else ev, ts, fold=True)
    t._st = st
    assert view(st)["pr"]["number"] == own
    return t


class Own(unittest.TestCase):
    def test_a_clean_one_of_a_number_is_no_proof(self):
        for own in ("#41", "PR 41", "", 41.5):
            for pr in (99, "99", 41, "041"):
                t = row(own)
                t.refused("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr})
                self.assertEqual((t.s["merge_state"], t.s["flags"].get("unread")), (None, None), (own, pr))
                self.assertIsNotNone(t.refused("Head", dict(MERGE)), (own, pr))
                self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"}))
                self.assertIsNone(t.refused("Head", dict(MERGE)), (own, pr))

    def test_an_old_log_folds_and_the_merge_of_today_asks_again(self):
        for pr in (99, "41"):
            t = row()
            st = XE.decide(t._st, "CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr}, t.ts + 60, fold=True)
            self.assertEqual(view(XE.decide(st, "Head", dict(MERGE), t.ts + 120, fold=True))["stage"], 6, pr)
            t._st = st
            self.assertIn("merge state", t.refused("Head", dict(MERGE)) or "", pr)
            self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"}))
            self.assertIsNone(t.refused("Head", dict(MERGE)))

    def test_not_clean_counts(self):
        for pr in (99, 41, "41", "#41", "x"):
            t = row(state=True)
            self.assertEqual(t.stage, 5)
            self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": pr}))
            self.assertIsNotNone(t.refused("Head", dict(MERGE)), pr)

    def test_a_row_with_a_number_is_as_before(self):
        for pr, ok in ((2100, True), ("2100", True), (99, False)):
            t = XT(5)
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
            self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "clean", "pr": pr}))
            self.assertEqual(t.refused("Head", dict(MERGE)) is None, ok, pr)
        t = XT(6)
        self.assertIsNone(t.refused("CI", {"kind": "MERGE_STATE", "state": "dirty", "pr": 99}))
        self.assertIsNone(t.refused("Head", dict(MERGE)))


if __name__ == "__main__":
    unittest.main()
