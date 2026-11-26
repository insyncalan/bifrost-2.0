"""25-11 09:17, ruling a (M20417, PROVISIONAL; Alan's lines 22 and 28: a NEW tag was 'not seen on it before'); released by ALAN 10:28. Every tag the row ever held is seen on it: the imported one of a release fact, one a later tag replaced, one that went
with a second import or with a merge taken back; an imported row's withdrawal does not end with any of them. A tag told only after the latest withdrawal, by CI, exact, ends it as before."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

T = 1_700_000_000
W = ("Product Manager", {"kind": "DONE_APPROVAL_WITHDRAWN"})


class Row:
    def __init__(self, stage=8, **over):
        self.con, self.n = db.migrate(db.connect()), 0
        self.imp(stage, first=True, **over)

    def imp(self, stage, first=False, **over):
        self.n += 1
        row = {"row": 9, "stage": stage, "title": f"t{self.n}", "owner": "cap", "release": "1.3.6", "src": "x", "pr": 5, **({"tagged": True} if stage == 8 else {}), **over}
        importer.import_rows(self.con, [row], "f.json", T + 60 * self.n, XE, append=not first)

    def do(self, by, ev):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": "9", "event": dict(ev), "signed_by": by, "order_ref": f"r{self.n}", "ts": T + 100 + 60 * self.n}, XE)
        return r["status"] if r["status"] == "accepted" else r["reason"]

    def tag(self, name, check=True, by="CI"):
        self.do(by, {"kind": "TAG_OBSERVED", "name": name})
        if check:
            self.do("Head", {"kind": "TAG_CHECK", "passed": True})
        return self.s["stage"]

    @property
    def s(self):
        return view(ledger.load_state(self.con, "9"))

    def same(self):
        was = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
        ledger.rebuild(self.con, XE)
        return [tuple(r) for r in self.con.execute("SELECT * FROM tickets")] == was


class Seen(unittest.TestCase):
    def test_the_imported_tag_that_an_unchecked_one_replaced(self):
        for check in (True, False):
            for other in ("v1.3.9", "v1.4.0-rc1"):
                r = Row()
                self.assertEqual((r.s["tag"]["name"], r.s["tag"].get("imported")), ("v1.3.6", True))
                r.tag(other, check=check)
                self.assertEqual(r.do(*W), "accepted")
                self.assertEqual(r.tag("v1.3.6"), 6, (check, other))                                    # the imported one is no new tag
                self.assertEqual(r.tag("v1.5.0"), 7, (check, other))
                self.assertTrue(r.same())

    def test_the_imported_tag_that_is_still_held(self):
        r = Row()
        r.do(*W)
        self.assertEqual(r.tag("v1.3.6"), 6)
        self.assertEqual(r.tag("v1.4.0"), 7)

    def test_one_that_went_with_a_second_import(self):
        r = Row()
        r.imp(8, release="1.3.7")
        r.do(*W)
        for name in ("v1.3.6", "v1.3.7"):
            self.assertEqual(r.tag(name), 6, name)
        self.assertEqual(r.tag("v1.4.0"), 7)
        self.assertTrue(r.same())

    def test_a_chain_of_tags_before_and_between_two_withdrawals(self):
        r = Row()
        for name in ("v1.3.7", "v1.3.8"):
            r.tag(name, check=False)
        r.do(*W)
        r.tag("v1.3.9", check=False)
        r.do(*W)
        for name in ("v1.3.6", "v1.3.7", "v1.3.8", "v1.3.9"):
            self.assertEqual(r.tag(name), 6, name)
        self.assertEqual(r.tag("v1.4.0"), 7)

    def test_a_row_stored_before_the_names_were_kept(self):
        r = Row()
        st = json.loads(r.con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        st["context"].pop("tags_seen", None)
        r.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        r.tag("v1.3.9", check=False)
        r.do(*W)
        self.assertEqual(r.tag("v1.3.6"), 6)
        self.assertEqual(r.tag("v1.4.0"), 7)

    def test_a_new_one_told_after_the_withdrawal_ends_it(self):
        for stage in (7, 8):
            r = Row(stage)
            if stage == 7:
                r.tag("v1.3.6")
            r.do(*W)
            self.assertEqual(r.tag("v1.4.0"), 7, stage)

    def test_a_native_row_is_as_before(self):
        t = XT(8)
        t.do(*W)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": "a" * 8, "acceptance_verified_sha": "m" * 40})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(t.stage, 7)


if __name__ == "__main__":
    unittest.main()
