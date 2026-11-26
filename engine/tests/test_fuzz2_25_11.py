"""25-11 05:46, from the second fuzz: what the store cannot hold in a column is rejected and written, never raised (1.6); a builder of the change does not read it, also after another builder took over (READ.json:132,
ledger-rewrite-plan:119 'someone who did not write the code'); an id with a space or a letter outside ASCII is found by the read API. LIMIT: 'the builders of the change' are those assigned while its PR was open and the one it was opened by."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402

BAD = {"toString": 1}


def stored(t):
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


def evidence(t, reader):
    for by, e in [("CI", {"kind": "CI_SCAN_GREEN", "head": H1})] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": H1}) for n in (*REQ, "Scan")] + [
            ("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": reader, "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.refused(by, e)


class Columns(unittest.TestCase):
    def test_a_value_no_column_can_hold_is_rejected_and_written(self):
        for e in ({"kind": "HOLD", "reason": []}, {"kind": "HOLD", "reason": {}}, {"kind": "HOLD", "reason": 5}, {"kind": "PARTS_SET", "x": [1], "y": [2], "follow_up_id": "1"}, {"kind": "PARTS_SET", "x": 1, "y": "2", "follow_up_id": "1"},
                  {"kind": "PARTS_SET", "x": 1, "y": 1.5, "follow_up_id": "1"}, {"kind": "PARTS_SET", "x": True, "y": 2, "follow_up_id": "1"}, {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": ["a"]},
                  {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": {"a": 1}}, {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": True}):
            t = XT(6)
            con = stored(t)
            was = [tuple(r) for r in con.execute("SELECT * FROM tickets")]
            r = ledger.submit(con, {"ticket": "T", "event": e, "signed_by": "Head", "order_ref": "x", "ts": t.ts + 60}, XE)
            self.assertEqual((r["status"], con.execute("SELECT count(*) FROM rejected").fetchone()[0], [tuple(x) for x in con.execute("SELECT * FROM tickets")] == was), ("rejected", 1, True), e)
            self.assertFalse(con.in_transaction, e)

    def test_whatever_the_machine_lets_through_is_rejected_by_the_row(self):
        class E:
            versions = XE.versions

            def decide(self, *a, **k):
                st = XE.decide(*a, **k)
                st["context"]["held"] = {"reason": ["x"], "since": 1}
                return st
        t = XT(4)
        con = stored(t)
        r = ledger.submit(con, {"ticket": "T", "event": {"kind": "BY_EYE_NOTE", "point": "AP1"}, "signed_by": "Head", "order_ref": "x", "ts": t.ts + 60}, E())
        self.assertEqual((r["status"], con.execute("SELECT count(*) FROM rejected").fetchone()[0], con.in_transaction), ("rejected", 1, False))

    def test_good_values_are_taken_and_old_logs_fold(self):
        for e in ({"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "9"}, {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": 9}, {"kind": "HOLD", "reason": "r"}, {"kind": "HOLD"}):
            self.assertIsNone(XT(6).refused("Head", e), e)
        t = XT(6)
        self.assertEqual(view(XE.decide(t._st, "Head", {"kind": "HOLD", "reason": 5}, t.ts + 60, fold=True))["held"]["reason"], 5)


class Builders(unittest.TestCase):
    def test_a_builder_of_the_change_does_not_read_it_after_another_took_over(self):
        for who in ("fde-9", "FDE-9 "):
            t = XT(4)
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "other", "points_hash": t.s["body_hash"]})
            evidence(t, who)
            self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), who)
            evidence(t, "r9")
            self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}), who)

    def test_the_builder_who_took_over_does_not_read_either_and_an_earlier_one_of_another_pr_may(self):
        t = XT(4)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "other", "points_hash": t.s["body_hash"]})
        self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "other", "points": list(POINTS)}))
        t = XT(2)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "other", "points_hash": t.s["body_hash"]})
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        evidence(t, "fde-9")
        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))

    def test_the_one_in_the_middle_of_three_does_not_read_either(self):
        t = XT(4)
        for b in ("other", "third"):
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": b, "points_hash": t.s["body_hash"]})
        self.assertEqual(t.s["pr"]["builders"], ["fde-9", "other", "third"])
        for who in ("fde-9", "other", "third"):
            self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": who, "points": list(POINTS)}), who)

    def test_a_builder_released_and_the_pr_closed_is_free_for_the_next_pr(self):
        t = XT(4)
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "other", "points_hash": t.s["body_hash"]})
        t.do("CI", {"kind": "PR_OPENED", "pr": 6, "head": H2, "size": 9})
        self.assertEqual(t.s["pr"]["builders"], ["other"])

    def test_the_read_of_a_builder_that_was_accepted_before_folds(self):
        t = XT(4)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "other", "points_hash": t.s["body_hash"]})
        st = XE.decide(t._st, "FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "fde-9", "points": list(POINTS)}, t.ts + 60, fold=True)
        self.assertEqual(view(st)["read"]["actor"], "fde-9")


class Api(unittest.TestCase):
    def test_an_id_is_found_by_its_quoted_path(self):
        con = db.migrate(db.connect())
        for n, t in enumerate(("T 1", "8²", "T x/é%", "٥")):
            assert ledger.submit(con, {"ticket": t, "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": f"a{n}", "ts": 5}, XE)["status"] == "accepted"
            from urllib.parse import quote
            for path in (f"/api/ticket/{quote(t, safe='')}", f"/api/history/{quote(t, safe='')}"):
                self.assertEqual(readapi.route(con, path)[0], 200, path)
        self.assertEqual(readapi.route(con, "/api/ticket/nope")[0], 404)
        for bad in ("http://[x", "//[x"):
            self.assertIn(readapi.route(con, bad)[0], (400, 404), bad)


if __name__ == "__main__":
    unittest.main()
