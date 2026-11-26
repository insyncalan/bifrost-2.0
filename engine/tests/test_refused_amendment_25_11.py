"""25-11 08:30, the Head (M20257; M20044 (4) and M19847, FINAL; the added line FINAL since M20359, ALAN 37): an AMENDMENT_APPROVED refused while the row was closed does not land and stamps nothing; the REOPEN leaves the row with the line 'an amendment was refused while
closed', and MERGED is refused until it is asked again (an accepted AMENDMENT_APPROVED) or said not wanted. READING of 'said not wanted', there is no event of that name: a REVIEW_APPROVE after the reopening stamps the text that stands (then the Ready
check again). Only an amendment that the open row would have taken counts. A door check: an old log folds; only the ledger says it on the REOPEN."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1, POINTS, XE  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
AMEND = {"kind": "AMENDMENT_APPROVED", "hash": "v2", "actor": "fde-5"}
SAYS = "an amendment came while the row was closed and did not land: ask for it again, or approve the text that stands again"      # (the words: N9, the Head 25-11 13:49, M21120)


def read(t):
    t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})


class Refused(unittest.TestCase):
    def row(self, step=6, ev=AMEND, by="FDE", opened="REOPEN"):
        t = L(step)
        t.do("Head", dict(CLOSE)) if opened == "REOPEN" else t.do("CI", OBS(t, "closed"))
        self.assertIsNotNone(t.do(by, dict(ev)))
        self.assertIsNone(t.do("Head", {"kind": "REOPEN"}) if opened == "REOPEN" else t.do("CI", OBS(t, "open")))
        return t

    def test_it_lands_nothing_and_the_merge_waits(self):
        t = self.row()
        self.assertEqual((t.s["body_hash"], t.s["lint"]["hash"], t.s["stage"]), ("v1", "v1", 5))
        self.assertIn(SAYS, t.s["blocked_by"])
        for _ in (1, 2):
            self.assertIn(SAYS, t.do("Head", dict(MERGE)) or "")
        read(t)
        self.assertIn(SAYS, t.do("Head", dict(MERGE)) or "")                                            # a new read of the old text is not it
        self.assertTrue(t.rebuilt_equal())

    def test_asked_again(self):
        t = self.row()
        self.assertIsNone(t.do("FDE", dict(AMEND)))
        self.assertEqual((t.s["body_hash"], t.s["stage"]), ("v2", 4))
        read(t)
        self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_the_same_order_again(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        env = {"ticket": "T", "event": dict(AMEND), "signed_by": "FDE", "order_ref": "A1", "ts": t.ts + 60}
        self.assertEqual(ledger.submit(t.con, env, XE)["status"], "rejected")
        t.ts += 60
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual(ledger.submit(t.con, dict(env, ts=t.ts + 60), XE)["status"], "accepted")
        t.ts += 60
        self.assertEqual(t.s["body_hash"], "v2")
        read(t)
        self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_said_not_wanted(self):
        t = self.row()
        self.assertIsNone(t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}))
        self.assertNotIn("disagree", t.s["blocked_by"] or "")
        self.assertIsNone(t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}))
        if t.s["stage"] < 5:
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"})
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
            read(t)
        self.assertIsNone(t.do("Head", dict(MERGE)))

    def test_what_the_open_row_would_not_take_does_not_count(self):
        for by, ev in (("FDE", {"kind": "AMENDMENT_APPROVED"}), ("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v2"}), ("CI", dict(AMEND)), ("FDE", dict(AMEND, hash=5))):
            t = self.row(ev=ev, by=by)
            self.assertIsNone(t.s["blocked_by"], ev)
            self.assertIsNone(t.do("Head", dict(MERGE)), ev)

    def test_on_a_merged_row_it_counts_when_the_merge_is_taken_back(self):
        for step, opened in ((7, "REOPEN"), (8, "REOPEN"), (8, "look")):
            t = self.row(step, opened=opened)
            t.do("CI", {"kind": "PR_REVERTED"})
            read(t)
            self.assertIn(SAYS, t.do("Head", dict(MERGE)) or "", (step, opened))

    def test_an_edit_of_the_text_beside_it(self):
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("FDE", dict(AMEND))
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v3"})
        t.do("Head", {"kind": "REOPEN"})
        self.assertEqual((t.s["stage"], t.s["body_hash"]), (0, "v3"))
        self.assertTrue(t.rebuilt_equal())

    def test_one_that_names_points_too(self):
        for points in (["AP1"], ["AP1", "AP2", "AP3"], []):
            t = self.row(ev=dict(AMEND, points=points))
            self.assertEqual((t.s["body_hash"], t.s["points"]), ("v1", list(POINTS)), points)
            for _ in (1, 2):
                read(t)
                self.assertIn(SAYS, t.do("Head", dict(MERGE)) or "", points)
            self.assertTrue(t.rebuilt_equal())

    def test_looks_under_the_head_s_close_forget_nothing(self):
        for looks in (("open",), ("open", "closed"), ("closed", "open", "closed"), ("closed",)):
            for step in (6, 8):
                t = L(step)
                t.do("Head", dict(CLOSE))
                self.assertIsNotNone(t.do("FDE", dict(AMEND)))
                for state in looks:
                    t.do("CI", OBS(t, state))
                self.assertIsNone(t.do("Head", {"kind": "REOPEN"}))
                self.assertEqual((t.s["flags"].get("amendment_refused"), t.s["body_hash"]), (["v2"], "v1"), (looks, step))
                if step == 8:
                    t.do("CI", {"kind": "PR_REVERTED"})
                read(t)
                self.assertIn(SAYS, t.do("Head", dict(MERGE)) or "", (looks, step))
                self.assertTrue(t.rebuilt_equal())

    def test_not_of_an_earlier_close_and_not_typed(self):
        t = self.row()
        t.do("FDE", dict(AMEND))
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN", "refused_amendments": ["v9"]})
        read(t)
        self.assertIsNone(t.do("Head", dict(MERGE)))
        self.assertNotIn("v9", "".join(r[0] for r in t.con.execute("SELECT event FROM events")))

    def test_the_note_is_on_the_reopening_only_when_there_is_one(self):
        t = self.row()
        ev = [json.loads(r[0]) for r in t.con.execute("SELECT event FROM events ORDER BY seq")]
        self.assertEqual([e.get("refused_amendments") for e in ev if "refused_amendments" in e], [["v2"]])
        t = L(6)
        t.do("Head", dict(CLOSE))
        t.do("Head", {"kind": "REOPEN"})
        self.assertNotIn("refused_amendments", "".join(r[0] for r in t.con.execute("SELECT event FROM events")))
        t = L(6)                                                                                        # a look that does not open the row says nothing
        t.do("Head", dict(CLOSE))
        t.do("FDE", dict(AMEND))
        t.do("CI", OBS(t, "open"))
        self.assertNotIn("refused_amendments", "".join(r[0] for r in t.con.execute("SELECT event FROM events")))

    def test_an_old_log_folds(self):
        t = self.row()
        st = ledger.load_state(t.con, "T")
        self.assertEqual(XE.decide(st, "Head", dict(MERGE), t.ts + 1, fold=True)["context"]["stage"], 6)


if __name__ == "__main__":
    unittest.main()
