"""Found by a reader 25-11 (reproduced at 6766271 and 983e54a): on a PARTIAL row, once part 1 is merged, part 2's MERGED was accepted with no map, scan, checks or read. The gates guard every
part: the row shows 5 (PARTIAL), the open part stands where its own evidence puts it, and the same evidence is needed to read and to merge it as for any PR (READ.json, MERGE_ARGOS.json).
LIMIT: one open part at a time (the machine holds one open PR)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

MERGE2 = {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}
READ2 = {"kind": "READ_APPROVE", "head": H2, "actor": "reader-2", "points": list(POINTS)}


def part2(y=2):
    t = XT().reach(6, parts=(1, y))
    t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
    t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
    return t


STEPS = [("map", lambda t: t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})),
         ("scan", lambda t: t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})),
         ("checks", lambda t: t.green(H2)),
         ("read", lambda t: t.do("FDE", dict(READ2))),
         ("Scan", lambda t: t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})),
         ("clean", lambda t: t.do("CI", {"kind": "MERGE_STATE", "state": "clean"}))]


class PartTwo(unittest.TestCase):
    def test_it_merges_only_after_every_step_and_the_row_stays_at_5_meanwhile(self):
        t = part2()
        for name, step in STEPS:
            self.assertIn("merge needs", t.refused("Head", dict(MERGE2)) or "ACCEPTED", "before " + name)
            self.assertEqual(t.stage, 5)
            step(t)
        self.assertIsNone(t.refused("Head", dict(MERGE2)))
        self.assertEqual((t.stage, len(t.s["parts"]["merged"])), (6, 2))

    def test_leaving_out_any_one_step_refuses_the_merge(self):
        for missing, _ in STEPS:
            t = part2()
            for name, step in STEPS:
                if name != missing:
                    if name == "read" and missing in ("map", "scan", "checks"):
                        self.assertIsNotNone(t.refused("FDE", dict(READ2)), f"a read without {missing}")
                        continue
                    step(t)
            self.assertIn("merge needs", t.refused("Head", dict(MERGE2)) or "ACCEPTED", missing)
            self.assertEqual((t.stage, len(t.s["parts"]["merged"])), (5, 1), missing)

    def test_one_missing_or_red_required_check_is_enough_to_refuse_a_read_and_a_merge(self):
        for n in REQ:
            t = part2()
            STEPS[0][1](t); STEPS[1][1](t)
            t.green(H2, [x for x in REQ if x != n])
            self.assertIn("a read needs", t.refused("FDE", dict(READ2)) or "ACCEPTED", n)
            t.do("CI", {"kind": "CHECK_RED", "name": n, "head": H2})
            self.assertIn("a read needs", t.refused("FDE", dict(READ2)) or "ACCEPTED", n)

    def test_a_new_head_of_the_part_needs_everything_again(self):
        t = part2()
        for _, step in STEPS:
            step(t)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 50})
        self.assertEqual(t.stage, 5)                                                          # the row (NEW_HEAD_OTHER_PART keeps it)
        self.assertIn("merge needs", t.refused("Head", dict(MERGE2, head=H3)) or "ACCEPTED")
        self.assertIn("a read needs", t.refused("FDE", dict(READ2, head=H3)) or "ACCEPTED")
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H3})
        t.green(H3)
        t.do("FDE", dict(READ2, head=H3))
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H3})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNone(t.refused("Head", dict(MERGE2, head=H3)))

    def test_the_first_parts_evidence_is_not_the_second_parts(self):
        t = part2()
        self.assertEqual((t.s["map"], t.s["ci_scan"], t.s["checks"], t.s["read"], t.s["merge_state"]), (None, None, {}, None, None))
        self.assertIsNotNone(t.refused("FDE", dict(READ2, head=H1)))

    def test_a_part_whose_size_needs_a_split_or_a_reason_is_not_read_or_merged(self):
        for size in (500, 900):
            t = XT().reach(6, parts=(1, 2))
            t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
            why = t.refused("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": size})
            if why is None:
                for _, step in STEPS[:3]:
                    step(t)
                self.assertIn("a read needs", t.refused("FDE", dict(READ2)) or "ACCEPTED", size)
                self.assertIn("merge needs", t.refused("Head", dict(MERGE2)) or "ACCEPTED", size)

    def test_three_parts_each_need_their_own(self):
        t = part2(3)
        for _, step in STEPS:
            step(t)
        t.do("Head", dict(MERGE2))
        self.assertEqual((t.stage, len(t.s["parts"]["merged"])), (5, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2102, "head": H3, "size": 40})
        self.assertIn("merge needs", t.refused("Head", {"kind": "MERGED", "head": H3, "merge_sha": "o" * 40}) or "ACCEPTED")

    def test_the_same_through_the_ledger(self):
        con = db.migrate(db.connect())
        t = part2()
        for n, (by, ev, ts) in enumerate(t.log):
            self.assertEqual(ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"], "accepted")
        r = ledger.submit(con, {"ticket": "T", "event": MERGE2, "signed_by": "Head", "order_ref": "m2", "ts": t.ts + 60}, XE)
        self.assertEqual((r["status"], con.execute("SELECT stage FROM tickets").fetchone()[0]), ("rejected", 5))


class ANewHeadNeedsItsOwnEvidence(unittest.TestCase):
    """Lang 25-11 01:28 (M18922), reproduced: at 2, checks green BEFORE the scan, then a real new head: every green was carried to the new head and the row could be merged with no check run on it."""

    def greens_at_2(self, scan=False):
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 50})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.green(H1)
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        if scan:
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        return t

    def test_no_check_of_the_old_head_counts_for_a_real_new_head_from_any_stage(self):
        for make in (lambda: self.greens_at_2(), lambda: self.greens_at_2(True), lambda: XT(3), lambda: XT(4), lambda: XT(5), lambda: XT(6)):
            t = make()
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
            self.assertEqual([n for n, c in t.s["checks"].items() if c["head"] == H2], [], t.stage)
            self.assertTrue(t.s["ci_scan"] is None or t.s["ci_scan"]["head"] != H2)
            self.assertTrue(t.s["read"] is None or t.s["read"]["head8"] != H2[:8])
            self.assertTrue(t.s["pt_ok"] is None or t.s["pt_ok"]["head"] != H2)
            self.assertIsNone(t.s["merge_state"])
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
            self.assertIsNotNone(t.refused("FDE", dict(READ2)), "no read without the checks")
            self.assertIsNotNone(t.refused("Head", dict(MERGE2)), "no merge without the checks")

    def test_an_old_read_never_passes_a_new_head_even_when_the_row_was_below_in_reads(self):
        # the read outlives a drop below 4 (its gate is voided only from stage 4 up): the guard on its head is then all that stands between an old read and a merge
        for drop in (("Head", {"kind": "BUILDER_RELEASED"}), ("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})):
            t = XT(6)
            t.do(*drop)
            self.assertLess(t.stage, 4)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
            if t.s["builder"] is None:
                t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": t.s["body_hash"]})
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
            t.green(H2)
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertEqual(t.stage, 4, drop[1]["kind"])
            self.assertIsNotNone(t.refused("Head", dict(MERGE2)), drop[1]["kind"])
            t.do("FDE", dict(READ2))
            self.assertEqual(t.stage, 5, drop[1]["kind"])

    def test_a_pure_merge_of_main_or_an_identical_patch_still_carries_them_at_every_stage(self):
        for f in ("pure_merge_of_main", "identical_patch"):
            for make, stage in ((lambda: self.greens_at_2(), 2), (lambda: XT(4), 4), (lambda: XT(6), 5)):
                t = make()
                t.do("CI", {"kind": "NEW_COMMIT", "head": H2, f: True})
                self.assertEqual(t.stage, stage, f)
                self.assertTrue(t.s["checks"] and all(c["head"] == H2 and c["carried_from"] == H1 for c in t.s["checks"].values()), (f, stage))


class HoldAt4(unittest.TestCase):
    def test_a_pure_merge_of_main_or_an_identical_patch_during_the_hold_keeps_the_hold(self):
        for f in ("pure_merge_of_main", "identical_patch"):
            t = XT(6)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
            t.do("CI", {"kind": "NEW_COMMIT", "head": H3, f: True})
            self.assertEqual((t.stage, t.s["blocked_by"]), (4, "scan and checks missing on the new head: ci_scan, Tests passed, bifrost-point-map, bifrost-closes-guard, bifrost-test-exists, nocards"), f)      # moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was "scan and checks missing on the new head"
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H3})
            t.green(H3)
            self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"), f)


if __name__ == "__main__":
    unittest.main()
