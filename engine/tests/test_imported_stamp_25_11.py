"""25-11 05:59 and 06:02, the Head (M19838 no. 2 = M19848 F5b, PROVISIONAL, IMP is the Human's): an imported row takes no AMENDMENT_APPROVED and no builder before it has a REVIEW APPROVE and a Ready check of its own, and so no merge.
LIMIT: the stamp may be given on the import's placeholder text (no ruling)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, POINTS, REQ, XE, XT  # noqa: E402


class R:
    def __init__(self, stage, **over):
        self.con, self.n = db.migrate(db.connect()), 0
        importer.import_rows(self.con, [dict({"row": 9, "stage": stage, "title": "t", "owner": "cap", "release": "1.3.3", "src": "x"}, **over)], "f.json", 1_700_000_000, XE)

    def do(self, by, ev):
        self.n += 1
        r = ledger.submit(self.con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": f"r{self.n}", "ts": 1_700_000_100 + 60 * self.n}, XE)
        return None if r["status"] == "accepted" else r["reason"]

    @property
    def s(self):
        return view(ledger.load_state(self.con, "9"))


AMEND = {"kind": "AMENDMENT_APPROVED", "hash": "v9", "actor": "x", "points": list(POINTS)}


class Stamp(unittest.TestCase):
    def test_no_amendment_and_no_builder_before_the_row_s_own_stamp(self):
        for stage in (1, 2, 3, 4, 5):
            for by, ev in (("FDE", dict(AMEND)), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "legacy"})):
                r = R(stage)
                at = r.s["stage"]
                self.assertIn("imported", r.do(by, ev) or "", (stage, ev["kind"]))
                self.assertEqual((r.s["stage"], bool(r.s["legacy"]), r.s["builder"], r.s["lint"]), (at, True, None, None))

    def test_one_signature_is_not_the_stamp(self):
        r = R(2)
        r.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        r.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True})
        self.assertIsNotNone(r.do("FDE", dict(AMEND)))
        self.assertIsNotNone(r.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v2"}))

    def test_with_its_own_stamp_it_goes_the_ordinary_way_to_the_merge(self):
        r = R(4)
        for by, ev in (("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"}),
                       ("FDE", dict(AMEND)), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v9"}), ("CI", {"kind": "PR_OPENED", "pr": 7, "head": H1, "size": 9}), ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}),
                       ("CI", {"kind": "CI_SCAN_GREEN", "head": H1}), *(("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1}) for n in (*REQ, "Scan")), ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}),
                       ("CI", {"kind": "MERGE_STATE", "state": "clean"}), ("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})):
            self.assertIsNone(r.do(by, ev), ev["kind"])
        self.assertEqual(r.s["stage"], 6)

    def test_a_native_row_is_not_asked_and_an_old_log_folds(self):
        self.assertIsNone(XT(1).refused("FDE", dict(AMEND)))
        r = R(3)
        st = ledger.load_state(r.con, "9")
        self.assertEqual(view(XE.decide(st, "FDE", dict(AMEND), 1_700_000_900, fold=True))["lint"]["hash"], "v9")


if __name__ == "__main__":
    unittest.main()
