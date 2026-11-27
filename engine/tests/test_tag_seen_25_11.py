"""25-11 09:17, ruling a (M20417, PROVISIONAL; Alan's lines 22 and 28: a NEW tag was 'not seen on it before'); released by ALAN 10:28. Every tag the row ever held is seen on it: the imported one of a release fact, one a later tag replaced, one that went
with a second import or with a merge taken back; an imported row's withdrawal does not end with any of them. A tag told only after the latest withdrawal, by CI, exact, ends it as before."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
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


    def test_a_native_row_is_as_before(self):
        t = XT(8)
        t.do(*W)
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": "a" * 8, "acceptance_verified_sha": "m" * 40})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual(t.stage, 7)


if __name__ == "__main__":
    unittest.main()
