"""25-11 11:43, ALAN ("option A, change them"; DECISIONS item 61): two asserts of test_closed_4_5 changed (49 and 99), the alarm words 'Released in the Ledger but open on GitHub' (M20759). Lang's Red02, plan of the ledger rewrite 23-11 line 32 ('8 rows at stage 8 with the
issue open ... a mismatch is an alarm'; old 8 is Released): a Released row whose issue is open on GitHub is an alarm to the Head; nothing is closed, and a row that is not Released says nothing."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, readapi  # noqa: E402
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import XE  # noqa: E402

WORDS = "Released in the Ledger but open on GitHub"


class Released(unittest.TestCase):
    def test_a_released_row_whose_issue_is_open(self):
        t = L(8)
        self.assertIsNone(t.do("CI", OBS(t, "open")))
        a = t.s["gh_alarm"]
        self.assertEqual((a["text"], a["to"], t.s["closed"], t.s["stage"]), (WORDS, "Head", None, 7))
        self.assertEqual([r["ticket"] for r in readapi.alarms(t.con)], ["T"])
        since = a["since"]
        t.do("FDE", {"kind": "HEADER_EDITED"})
        t.do("CI", OBS(t, "open"))
        self.assertEqual(t.s["gh_alarm"]["since"], since)                                              # one alarm, one since
        self.assertTrue(t.rebuilt_equal())

    def test_an_imported_released_row(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [{"row": 7, "stage": 8, "title": "t", "owner": "cap", "release": "1.3.3", "src": "release.json", "pr": 5, "tagged": True}], "f.json", 1_700_000_000, XE)
        ledger.submit(con, {"ticket": "7", "event": {"kind": "ISSUE_OBSERVED", "state": "open", "seen_ts": 1_700_000_050}, "signed_by": "CI", "order_ref": "o", "ts": 1_700_000_100}, XE)
        self.assertEqual([r["ticket"] for r in readapi.alarms(con)], ["7"])

    def test_it_ends_with_the_close_and_one_not_released_has_none(self):
        t = L(8)
        t.do("CI", OBS(t, "open"))
        t.do("CI", OBS(t, "closed"))
        self.assertEqual((t.s["gh_alarm"], t.s["closed"]["kind"]), (None, "shipped"))
        for step in (0, 2, 4, 6, 7):
            t = L(step)
            t.do("CI", OBS(t, "open"))
            self.assertIsNone(t.s["gh_alarm"], step)

    def test_closed_by_the_head_it_says_that(self):
        t = L(8)
        t.do("CI", OBS(t, "open"))
        t.do("Head", dict(CLOSE))
        self.assertIn("closed in the Ledger", t.s["gh_alarm"]["text"])

    def test_no_look_no_alarm(self):
        self.assertIsNone(L(8).s["gh_alarm"])


if __name__ == "__main__":
    unittest.main()
