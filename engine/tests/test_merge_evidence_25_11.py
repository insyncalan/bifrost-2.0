"""25-11 04:1x: event lists by which a row was MERGED on evidence that was not given on that exact head, text, map or points (found by the triage of Lang's hostile pack A and the plan audit; R1 is the pack's).
Documents: CI_SCAN.json NEW_COMMIT, INV s3 and s5, READ.json SCOPE_CHANGE, rulings Q19 and DR9 (firm: an amendment voids the read, a scope change everything).
LIMIT: each list ends in a merge on the old code; a red check that arrives before its own new head, a closed row's lost facts and a hold (DR16) are other items."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, H3, POINTS, REQ, XT  # noqa: E402

MAP = {p: "Covered" for p in POINTS}


def merged(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40}) is None


def greens(t, head, names=None):
    for n in names or (*REQ, "Scan"):
        t.refused("CI", {"kind": "CHECK_GREEN", "name": n, "head": head})


def finish(t, head, points=POINTS):
    """All but the scan: what a careless row gets before its merge."""
    greens(t, head)
    t.refused("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(points)})
    t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})


def stamp(t, builder=True):
    h = t.s["body_hash"]
    t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True})
    t.refused("Product Manager", {"kind": "READY_SIGNED", "hash": h})
    if builder:
        t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": h})


def at2(head=H1):
    t = XT(2)
    t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": head, "size": 9})
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
    return t


class TheHead(unittest.TestCase):
    def test_r1_a_scan_of_another_head_is_not_carried_by_a_pure_merge(self):
        t = at2()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "pure_merge_of_main": True})
        finish(t, H3)
        self.assertFalse(merged(t, H3))
        t = at2()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "pure_merge_of_main": True})
        finish(t, H3)
        self.assertFalse(merged(t, H3))

    def test_r1_control_a_scan_and_the_gate_of_this_head_are_carried(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["ci_scan"], t.s["pt_ok"]["head"], t.s["read"]["head8"]), (5, {"head": H2, "carried_from": H1}, H2, H2[:8]))
        self.assertTrue(merged(t, H2))

    def test_the_checks_gate_of_another_head_is_not_carried(self):
        t = XT(6)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "pure_merge_of_main": True})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H3})
        self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H3, "actor": "r9", "points": list(POINTS)}))

    def test_h3_the_two_flags_are_true_or_they_are_refused(self):
        for flag in ("pure_merge_of_main", "identical_patch"):
            for v in ("false", "not checked", [], {}, 1, 0):
                t = XT(6)
                self.assertIsNotNone(t.refused("CI", {"kind": "NEW_COMMIT", "head": H2, flag: v}), (flag, v))
            t = XT(6)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, flag: False, "size": 9})
            self.assertEqual(t.stage, 4)

    def test_an_event_about_another_head_or_pr_moves_nothing(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty", "head": H2})
        self.assertEqual((t.stage, t.s["merge_state"]), (5, "clean"))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED", "pr": 999})
        self.assertEqual((t.stage, t.s["pr"]["state"]), (5, "open"))
        t = XT(7)
        t.do("CI", {"kind": "PR_REVERTED", "pr": 999})
        self.assertEqual((t.stage, bool(t.s["merged"])), (6, True))
        for ev, stage in (({"kind": "MERGE_STATE", "state": "dirty", "head": H1}, 4), ({"kind": "MERGE_STATE", "state": "dirty"}, 4), ({"kind": "PR_CLOSED_UNMERGED", "pr": XT(6).s["pr"]["number"]}, 2), ({"kind": "PR_CLOSED_UNMERGED"}, 2)):
            t = XT(6)
            t.do("CI", ev)
            self.assertEqual(t.stage, stage, ev)

    def test_p5_a_pr_is_a_whole_number(self):
        for v in ("101", 1.5, True, 0, -1, [1], {}):
            t = XT(2)
            self.assertIsNotNone(t.refused("CI", {"kind": "PR_OPENED", "pr": v, "head": H1, "size": 9}), v)


class EarlyRedsAndParts(unittest.TestCase):
    """The red half of question 4 (INV:55, no ruling needed: Lang 04:27, the Head 04:27) and question 5 for stages 0 to 5 (Q18). Question 3, the rest of 4, and 5 at 6 and 7 are ALAN's: not built."""
    def test_a_red_that_comes_before_its_head_counts_when_the_head_comes(self):
        for kind, flag in (("CHECK_RED", True), ("CHECK_SKIPPED", True), ("CHECK_RED", False)):
            t = XT(6)
            t.do("CI", {"kind": kind, "name": REQ[0], "head": H2})
            self.assertEqual(t.stage, 5)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": flag, "size": 9})
            self.assertLess(t.stage, 5, (kind, flag))
            self.assertIn(REQ[0], t.s["blocked_by"])
            self.assertFalse(merged(t, H2))

    def test_a_red_taken_back_or_for_a_head_that_never_comes_does_not_count(self):
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2})
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H2})
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[1], "head": H3})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["early_checks"]), (5, {REQ[0]: {}, REQ[1]: {H3: {"head": H3, "result": "red", "cause": None}}}))
        self.assertTrue(merged(t, H2))

    def test_parts_set_keeps_an_imported_state(self):
        from bifrost import db, importer, ledger
        from xhelpers import XE
        con = db.migrate(db.connect())
        for n, stage in enumerate((0, 2, 3, 4)):
            importer.import_rows(con, [{"row": n, "stage": stage, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}], "f.json", 1_700_000_000, XE, append=True)
            r = ledger.submit(con, {"ticket": str(n), "event": {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "10"}, "signed_by": "Head", "order_ref": f"p{n}", "ts": 1_700_000_100}, XE)
            self.assertEqual((r["status"], con.execute("SELECT stage FROM tickets WHERE ticket=?", (str(n),)).fetchone()[0]), ("accepted", stage))


class TheText(unittest.TestCase):
    def test_m1_a_map_of_other_points_never_reaches_ready_to_merge(self):
        for points in (["AP8", "AP9"], ["AP1", "AP2", "AP3"], ["AP1"]):
            t = at2()
            t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": points})
            stamp(t)
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
            finish(t, H1)
            self.assertFalse(merged(t, H1), points)
            self.assertIn("map", t.s["blocked_by"])
            t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in points}})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
            finish(t, H1, points)
            self.assertTrue(merged(t, H1), (points, t.stage, t.s["blocked_by"]))

    def test_m2_an_amendment_ends_the_read_and_nothing_else(self):
        for points in (None, ["AP1", "AP2", "AP3"]):
            t = XT(6)
            before = (t.s["builder"]["actor"], t.s["ci_scan"], t.s["checks"])
            t.do("FDE", dict({"kind": "AMENDMENT_APPROVED", "hash": "v1a", "actor": "fde-5"}, **({"points": points} if points else {})))
            self.assertEqual((t.stage, t.s["read"], (t.s["builder"]["actor"], t.s["ci_scan"], t.s["checks"])), (4, None, before))
            self.assertFalse(merged(t, H1))
        t = XT(8)
        t.do("FDE", {"kind": "AMENDMENT_APPROVED", "hash": "v1a", "actor": "fde-5"})
        self.assertEqual((t.stage, bool(t.s["read"])), (7, True))                          # a merged row keeps what it was merged on

    def test_m5_the_same_point_twice_is_one_point(self):
        for pts in (["AP1", "AP1"], ["AP2", "AP2", "AP2"]):
            t = XT(4)
            t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": pts})
            t.refused("CI", {"kind": "MERGE_STATE", "state": "clean"})
            greens(t, H1)
            self.assertFalse(merged(t, H1), pts)
        t = XT(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": ["AP2", "AP1", "AP1"]})
        self.assertEqual(t.stage, 5)

    def test_v1_a_scope_change_takes_everything(self):
        t = XT(6)
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        self.assertEqual((t.s["lint"], t.s["builder"], t.s["map"], t.s["ci_scan"], t.s["checks"], t.s["pt_ok"], t.s["read"], t.s["merge_state"]), (None, None, None, None, {}, None, None, None))
        self.assertEqual((t.s["pr"]["state"], t.s["pr"]["head"]), ("open", H1))              # the PR is a fact
        t = XT(8)
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        self.assertEqual(t.stage, 7)                                                        # delivered: an alarm (edit_alarm), as before
        self.assertEqual((bool(t.s["edit_alarm"]), t.s["builder"]["actor"]), (True, "fde-9"))

    def test_v3_a_new_points_version_ends_the_read(self):
        t = XT(6)
        t.do("FDE", {"kind": "POINTS_VERSION_CHANGED"})
        self.assertIsNone(t.s["read"])

    def test_r2_a_void_taken_below_its_gate_is_not_lost(self):
        back = {"kind": "BUILDER_RELEASED"}
        for by, ev, gone in (("Head", {"kind": "SCOPE_CHANGE"}, "read"), ("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"}, "ci_scan"), ("CI", {"kind": "READER_FIX_PUSHED"}, "read"),
                             ("FDE", {"kind": "POINTS_VERSION_CHANGED"}, "read")):
            t = XT(6)
            t.do("Head", back)
            self.assertEqual(t.stage, 1)
            self.assertIsNone(t.refused(by, ev), ev)
            self.assertFalse(t.s[gone], ev)
            stamp(t)
            t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
            self.assertFalse(merged(t, H1), ev)
            self.assertIsNotNone(t.s["pr"])

    def test_r2_control_a_fact_about_a_head_that_comes_early_is_kept(self):
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        greens(t, H1)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})
        self.assertEqual((t.stage, len([c for c in t.s["checks"].values() if c["result"] == "green"])), (2, len(REQ)))
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        self.assertEqual(len(t.s["checks"]), len(REQ) + 1)


if __name__ == "__main__":
    unittest.main()
