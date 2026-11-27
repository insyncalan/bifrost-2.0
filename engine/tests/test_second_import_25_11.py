"""25-11: a second import. C1: what an earlier import said of the merge and the tag goes with it. C2: what only the import set goes when the copy no longer has it; what a signed event of our own set stays.
C3: an import that stopped, of words seen before, is completed (D6). C5: the reason of an old 7 or 8 without a PR. 7.2: verify lists pin, hold, disposition, verdict and the rows never imported, field by field.
Q20 (ruled): an imported Merged row is released by the tag check. LIMIT: a row that was imported by the code before this day has no record of what the import set: nothing of it is taken away until a rebuild."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from xhelpers import H1, XE, XT  # noqa: E402

TS = 1_700_000_000
BASE = {"row": 9, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}
R8 = dict(BASE, stage=8, pr=5, tagged=True)
R7 = dict(BASE, stage=7, pr=5)
R2 = dict(BASE, stage=2)
PIN = {"by": "w", "reason": "k", "stage": 2, "ts": 1_600_000_000}
DISP = {"kind": "duplicate", "ref": "12", "reason": "same", "by": "w", "ts": 1_600_000_000}
VERD = {"value": "PARTIAL", "by": "w", "ref": "f.md", "ts": 1_600_000_000}


class Case(unittest.TestCase):
    def setUp(self):
        self.con, self.n = db.migrate(db.connect()), 0

    def imp(self, *rows, engine=XE):
        out = None
        for row in rows:
            self.n += 1
            out = importer.import_rows(self.con, [row], "c.json", TS + self.n, engine, append=True)
            self.assertEqual(out["rejected"], [])
        return out

    def send(self, by, kind, **data):
        self.n += 1
        return ledger.submit(self.con, {"ticket": "9", "event": dict(data, kind=kind), "signed_by": by, "order_ref": f"n{self.n}", "ts": TS + self.n}, XE)

    def ok(self, by, kind, **data):
        r = self.send(by, kind, **data)
        self.assertEqual(r["status"], "accepted", r)

    @property
    def s(self):
        return json.loads(self.con.execute("SELECT snapshot FROM tickets WHERE ticket='9'").fetchone()[0])["context"]

    def kinds(self):
        return [json.loads(r[0])["kind"] for r in self.con.execute("SELECT event FROM events ORDER BY seq")]

    def same_after_rebuild(self, *rows):
        v = importer.verify(self.con, list(rows), XE)
        self.assertTrue(v["rebuilt_equal"])
        return v["mismatches"]


class OnlyTheImportSetIt(Case):                                                              # C2
    FULL = dict(R2, pin=PIN, hold="waits", disposition=DISP, verdict=VERD, size_reason="one change", pr=77)
    FIELDS = ("pinned", "held", "disposition", "verdict", "size_reason", "ledger_pr", "owner")


    NATIVE = {"owner": [("OWNER_SET", {"owner": "wanda"})], "ledger_pr": [("UNPIN", {}), ("PR_SET", {"pr": 88})], "size_reason": [("SIZE_REASON", {"reason": "ours"})],
              "disposition": [("DISPOSED", {"disposition": "shipped", "ref": "f", "reason": "r"})], "verdict": [("VERDICT", {"value": "DONE", "ref": "f"})],
              "pinned": [("UNPIN", {}), ("PIN", {"reason": "ours", "expires": 4_000_000_000})], "held": [("CLEAR_HOLD", {"reason": "over"}), ("SET_HOLD", {"why": "ours", "release_condition": "c"})]}


    def test_a_state_stored_before_this_day_loses_nothing(self):
        t = XT.__new__(XT)
        t.E, t._st, t.ts, t.log = XE, None, TS, []
        t.do("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None})
        t.do("Head", {"kind": "MIGRATED", "row": 9, "legacy": {"stage": 2, "owner": "cap", "hold": "h"}, "source": "s"})
        del t._st["context"]["imported"]["set"]
        t.do("Head", {"kind": "MIGRATED", "row": 9, "legacy": {"stage": 3, "size_reason": "z"}, "source": "s"})
        self.assertEqual((t.s["owner"], t.s["held"]["reason"], t.s["size_reason"], t.stage), ("cap", "h", "z", 3))


class Stopped(Case):                                                                        # C3
    class Dies:
        versions = XE.versions

        def __init__(self, kind):
            self.kind = kind

        def decide(self, s, by, ev, ts, **k):
            if ev["kind"] == self.kind:
                raise RuntimeError("the box went down")
            return XE.decide(s, by, ev, ts, **k)


class Verify(Case):                                                                         # 7.2
    FULL = dict(OnlyTheImportSetIt.FULL)

    def listed(self, row):
        return self.same_after_rebuild(row)


class ReleasedByTheTagCheck(Case):                                                           # Q20
    def merged(self):
        self.setUp()
        self.imp(R7)


    def test_a_row_of_our_own_is_not_released_by_the_tag_check_alone(self):
        t = XT(7)
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.stage, t.s["done"]), (6, None))
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1})
        self.assertEqual((t.stage, t.s["done"]["head8"]), (7, H1[:8]))


if __name__ == "__main__":
    unittest.main()
