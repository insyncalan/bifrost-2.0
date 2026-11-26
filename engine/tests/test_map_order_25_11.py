"""Lang's list 7 (25-11): X1 a ticket with 10 or more points dropped from 5 to 2 when the SAME point map was sent again (keys compared in order; a stored map comes back sorted), and the live row differed
from the rebuilt one. X2 one row the machine cannot restore killed the worker for every other ticket. LIMIT: such a row itself still raises out of submit (it is not turned into a refusal)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import H1, XE, REQ  # noqa: E402


class Map(unittest.TestCase):
    def row(self, n):
        self.con = db.migrate(db.connect())
        self.k = 0
        pts = [f"AP{i}" for i in range(1, n + 1)]
        for by, ev in [("Head", {"kind": "CREATED", "hash": "v1", "points": pts, "author_actor": "pm-1"}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": True}),
                       ("Product Manager", {"kind": "READY_SIGNED", "hash": "v1"}), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v1"}),
                       ("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1, "size": 10}), ("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in pts}}), ("CI", {"kind": "CI_SCAN_GREEN", "head": H1}),
                       *[("CI", {"kind": "CHECK_GREEN", "name": c, "head": H1}) for c in REQ], ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": pts})]:
            self.send(by, ev)
        return pts

    def send(self, by, ev):
        self.k += 1
        r = ledger.submit(self.con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{self.k}", "ts": 1_700_000_000 + self.k}, XE)
        assert r["status"] == "accepted", r
        return self.con.execute("SELECT stage FROM tickets").fetchone()[0]

    def test_the_same_map_again_in_any_order_changes_nothing(self):
        for n in (2, 9, 10, 11, 25):
            pts = self.row(n)
            self.assertEqual(self.con.execute("SELECT stage FROM tickets").fetchone()[0], 5, n)
            for order in (pts, pts[::-1], sorted(pts)):
                self.assertEqual(self.send("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in order}}), 5, n)
            before = [tuple(r) for r in self.con.execute("SELECT * FROM tickets")]
            ledger.rebuild(self.con, XE)
            self.assertEqual([tuple(r) for r in self.con.execute("SELECT * FROM tickets")], before, n)

    def test_a_real_change_of_one_point_still_counts_at_any_size(self):
        for n in (2, 10, 25):
            pts = self.row(n)
            self.assertEqual(self.send("FDE", {"kind": "MAP_DRAFTED", "points": {p: ("By eye" if p == pts[-1] else "Covered") for p in pts}}), 2, n)


class TypedStage(unittest.TestCase):
    """X3: the stage in the stored text was trusted by the guards (a read was accepted on a row really at 3)."""

    def test_a_stage_typed_into_the_store_opens_no_guard(self):
        import copy
        from xhelpers import XT, POINTS
        for real, typed, by, ev in ((3, 4, "FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}), (4, 5, "Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}),
                                    (2, 3, "FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}), (0, 2, "CI", {"kind": "PR_OPENED", "pr": 1, "head": H1, "size": 1}),
                                    (0, 1, "Head", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "v1"})):
            t = XT(real)
            self.assertIsNotNone(t.refused(by, dict(ev)), (real, ev["kind"]))
            bad = copy.deepcopy(t._st)
            bad["context"]["stage"] = typed
            t._st = bad
            self.assertIsNotNone(t.refused(by, dict(ev)), (real, typed, ev["kind"]))
            t.do("FDE", {"kind": "HEADER_EDITED"})
            self.assertEqual(t.stage, real)


class Worker(unittest.TestCase):
    def test_a_row_that_cannot_be_restored_hurts_no_other_ticket(self):
        e = XEngine()
        self.addCleanup(e.close)
        for bad in ({"status": "active", "context": {"exists": True}, "value": {"NO_SUCH_REGION": "x"}}, {"status": "active", "context": None, "value": None}, {"nonsense": 1}):
            with self.assertRaises(Exception):
                e.decide(bad, "FDE", {"kind": "BODY_EDITED", "hash": "v2"}, 100)
            for _ in range(2):
                self.assertEqual(view(e.decide(None, "Head", {"kind": "CREATED", "hash": "v7", "points": ["AP1"]}, 100))["body_hash"], "v7", bad)


if __name__ == "__main__":
    unittest.main()
