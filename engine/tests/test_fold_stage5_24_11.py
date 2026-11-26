"""24-11 fold (Alan, Wanda M17922/M17933): old stages 5 (Reads passed) and 6 (Merge ready) are ONE stage, id 5 "Ready to merge"; id 6 is retired;
7 and 8 keep their ids. Stage 5 is computed from the read on the exact head. A head that changes after the read sends the row back to 4 at once (no counter);
the same row sent back twice escalates to Jarvis (a saturating per-row flag, D4). Importer rule D6. Offline scratch: own state, no live ledger."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import common, db, importer, ledger, readapi, rulesets  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402


class TheStageIds(unittest.TestCase):
    def test_the_names_are_the_eight_ruled_stages_with_no_hole(self):          # the fold (5 and 6 into 5), then the renumber ruled by the Human 24-11 (Wanda M18014)
        self.assertEqual(common.STAGE_NAMES, {0: "Backlog", 1: "Ready to build", 2: "Building", 3: "PR open", 4: "In reads", 5: "Ready to merge", 6: "Merged", 7: "Released"})
        self.assertEqual(common.RETIRED_STAGES, ())
        self.assertEqual((common.OLD_STAGE_NAMES[5], common.OLD_STAGE_NAMES[6], common.OLD_STAGE_NAMES[7], common.OLD_STAGE_NAMES[8]), ("Reads passed", "Merge ready", "Merged", "Released"))

    def test_no_event_can_reach_a_stage_above_7_and_the_steps_cover_all_eight(self):
        seen = {XT(step).stage for step in range(0, 9)}                        # reach() steps are the legacy numbering 0 to 8
        self.assertEqual(seen, set(range(8)))
        self.assertNotIn(8, seen)

    def test_every_ruleset_stage_number_is_a_live_id(self):
        for g, rs in rulesets.load_all().items():
            for k in ("stage_from", "stage_to"):
                self.assertIn(rs[k], common.STAGE_NAMES, f"{g}.{k}")
            for v in rs["voided_by"]:
                self.assertTrue(v["to_stage"] == "stays" or v["to_stage"] in common.STAGE_NAMES, f"{g}/{v['event']}")

    def test_derived_5_is_retired_and_archived_not_deleted(self):
        self.assertNotIn("DERIVED_5", rulesets.load_all())
        self.assertTrue((ROOT / "archive" / "rulesets-24-11" / "DERIVED_5.json").exists())


class ComputedNotTyped(unittest.TestCase):
    def test_stage_5_is_entered_by_the_read_on_the_exact_head_and_the_reason_is_what_the_merge_waits_for(self):
        t = XT(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
        self.assertEqual(t.stage, 5)
        self.assertIn("Scan", t.s["blocked_by"])                       # still stage 5: the reason, not another stage
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, "merge state is unknown, not clean"))
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))

    def test_there_is_no_event_that_sets_the_stage_by_hand(self):
        t = XT(4)
        self.assertIsNotNone(t.refused("Head", {"kind": "SET_STAGE", "stage": 5}))      # no such event: the stage is derived from the evidence only
        self.assertEqual(t.stage, 4)

    def test_a_read_for_another_head_does_not_enter_stage_5(self):
        t = XT(4)
        self.assertIn("read for", t.refused("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)}))
        self.assertEqual(t.stage, 4)


class BackToFour(unittest.TestCase):
    MISSING = "scan and checks missing on the new head"

    def test_a_new_head_after_the_read_goes_to_4_at_once_and_counts_once(self):
        # Alan's fold ruling, Wanda 25-11 00:35: 4 at once with that reason. (My first version of this test was moved to what the code gave, 3 then 2: that was wrong.)
        for step in (5, 6):
            t = XT(step)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
            self.assertEqual((t.stage, t.s["blocked_by"]), (4, self.MISSING + ": ci_scan, " + ", ".join(REQ)))      # moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was (4, self.MISSING)
            self.assertEqual((t.s["read"], t.s["ci_scan"], t.s["checks"], t.s["pt_ok"], t.s["merge_state"]), (None, None, {}, None, None))      # the evidence of the old head is gone
            self.assertEqual(t.s["flags"]["back_to_4_from_5"], 1)
            self.assertEqual((t.s["last_void"]["event"], t.s["last_void"]["to_stage"]), ("NEW_COMMIT", 4))
            self.assertTrue(t.s["last_void"]["notify"])

    def test_the_way_back_to_5_needs_the_scan_the_checks_and_a_read_on_the_new_head(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        read = {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)}
        self.assertIn(self.MISSING, t.refused("FDE", dict(read)))                # no read before the scan and the checks, as at any other time
        self.assertIn(self.MISSING, t.refused("FDE", dict(read, kind="READ_CHANGES")))
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, self.MISSING + ": " + ", ".join(REQ)))         # the checks are still missing (moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was (4, self.MISSING))
        self.assertIn(self.MISSING, t.refused("FDE", dict(read)))
        t.green(H2)
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))
        t.do("FDE", dict(read))
        self.assertEqual(t.stage, 5)
        self.assertNotIn("new_head_from_5", t.s["flags"])

    def test_the_scan_alone_the_checks_alone_or_evidence_for_the_old_head_do_not_release_it(self):
        a = XT(6)
        a.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        a.green(H2)
        self.assertEqual((a.stage, a.s["blocked_by"]), (4, self.MISSING + ": ci_scan"))          # every check, no scan (moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was (4, self.MISSING))
        a.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})                          # a late scan of the OLD head
        self.assertEqual((a.stage, a.s["blocked_by"]), (4, self.MISSING + ": ci_scan"))      # moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was (4, self.MISSING)
        a.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual((a.stage, a.s["blocked_by"]), (4, "no read yet"))

    def test_a_pure_merge_of_main_and_a_partial_row_are_never_held(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["new_head_at_5"]), (5, None))
        p = XT().reach(6, parts=(1, 2))
        p.do("Head", {"kind": "MERGED", "head": p.s["pr"]["head"], "merge_sha": "m" * 40})
        p.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
        p.do("CI", {"kind": "NEW_COMMIT", "head": "d" * 40})
        self.assertEqual((p.stage, p.s["new_head_at_5"]), (5, None))

    def test_a_skipped_required_check_ends_the_hold(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": REQ[0], "head": H2})
        self.assertEqual((t.stage, t.s["new_head_at_5"]), (3, None))

    def test_a_red_check_a_too_large_head_or_a_second_new_head_is_not_held_at_4(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H2})
        self.assertEqual(t.stage, 3)                                              # red is not missing
        b = XT(6)
        b.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 900})
        self.assertLess(b.stage, 4)                                               # over the split line
        self.assertEqual((b.s["new_head_at_5"], b.s["last_void"]["to_stage"]), (None, 2))
        self.assertEqual(b.s["flags"]["back_to_4_from_5"], 1)                     # N52 (the Head 25-11 06:46, PROVISIONAL): a real push that lands lower is a return too
        m = XT(6)
        m.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 500})                 # the band that needs a size_reason, none given
        self.assertEqual((m.stage, m.s["new_head_at_5"]), (2, None))
        c = XT(6)
        c.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        c.do("CI", {"kind": "NEW_COMMIT", "head": "c" * 40, "size": 50})
        self.assertEqual((c.stage, c.s["flags"]["back_to_4_from_5"], c.s["new_head_at_5"]), (4, 1, "c" * 40))      # R5a (ALAN 25-11 12:47): at In reads as at Ready to merge; it is no second return

    def test_a_new_head_at_4_or_3_stays_at_4_and_at_3(self):                        # R5a (ALAN 25-11 12:47): "same at 4 as at 5; 3 stays 3"
        for step in (3, 4):
            t = XT(step)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
            self.assertEqual((t.stage, t.s["ci_scan"]), (step, None), step)

    def test_a_row_that_drops_below_4_is_not_counted_as_a_return_to_in_reads(self):
        for role, ev in (("CI", {"kind": "PR_CLOSED_UNMERGED"}), ("FDE", {"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]})):
            t = XT(6)
            t.do(role, ev)
            self.assertLess(t.stage, 4)
            self.assertNotIn("back_to_4_from_5", t.s["flags"], ev["kind"])

    def test_a_partial_row_that_stays_at_5_is_not_counted(self):
        t = XT().reach(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": t.s["pr"]["head"], "merge_sha": "m" * 40})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
        t.do("CI", {"kind": "NEW_COMMIT", "head": "d" * 40})
        self.assertEqual(t.stage, 5)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_a_pure_merge_of_main_keeps_the_row_at_5(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual(t.stage, 5)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_mergeable_not_clean_goes_to_4(self):
        t = XT(6)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        self.assertEqual((t.stage, t.s["read"]), (4, None))
        self.assertNotIn("back_to_4_from_5", t.s["flags"])                        # R3 (ALAN 25-11 12:47): a push and a refused merge count, a dirty state does not

    def test_a_skipped_required_check_at_the_merge_goes_to_4(self):
        t = XT(6)
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": "Scan", "head": H1})
        self.assertEqual(t.stage, 4)

    def test_a_reverted_merge_is_not_counted_as_a_return_from_5(self):
        t = XT(7)                                                              # step 7 = Merged (stage 6)
        self.assertEqual(t.stage, 6)
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertEqual(t.stage, 4)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_the_escalation_is_in_the_notify_list_of_the_void_and_names_jarvis(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})                # (R3, ALAN 25-11 12:47: two pushes; a dirty state is no return any more)
        self.assertNotIn("escalated", t.s["flags"])
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2, (*REQ, "Scan"))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual(t.stage, 5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": "c" * 40, "size": 50})
        self.assertEqual(t.s["flags"]["back_to_4_from_5"], 2)
        self.assertEqual(t.s["flags"]["escalated"]["to"], "Jarvis")
        self.assertIn("Head", t.s["last_void"]["notify"])
        self.assertIn("twice", t.s["flags"]["escalated"]["reason"])


class OneLineToChange(unittest.TestCase):
    def test_the_red_check_target_is_one_value_in_the_file(self):
        v = rulesets.void_for(rulesets.load_all()["MERGE_ARGOS"], "REQUIRED_CHECK_RED")
        self.assertEqual(v["to_stage"], 4)
        import copy
        with tempfile.TemporaryDirectory() as tmp:
            for g, rs in rulesets.load_all().items():
                rs = copy.deepcopy(rs)
                if g == "MERGE_ARGOS":
                    for x in rs["voided_by"]:
                        if x["event"] == "REQUIRED_CHECK_RED":
                            x["to_stage"] = 5                           # the one line
                (Path(tmp) / f"{g}.json").write_text(json.dumps(rs))
            from xhelpers import XEngine
            x = XEngine(rulesets_dir=Path(tmp))
            self.addCleanup(x.close)
            t = XT(6, engine=x)
            t.do("CI", {"kind": "CHECK_RED", "name": "Scan", "head": H1})
            self.assertEqual(t.stage, 5)                                # with the line at 5 the row stays at Ready to merge, blocked by the red check
            self.assertIn("Scan", t.s["blocked_by"])


class TheImport(unittest.TestCase):
    def import_rows(self, rows):
        con = db.migrate(db.connect())
        importer.import_rows(con, rows, "fictional.json", 1700000000)
        return {r["ticket"]: r["stage"] for r in con.execute("SELECT ticket, stage FROM tickets")}

    def row(self, n, stage, **kw):
        return dict({"row": n, "stage": stage, "title": f"Row {n}: fictional", "owner": "cap", "release": "1.3.9", "src": "open issue"}, **kw)

    def test_old_5_and_6_import_at_4_without_a_green_read_and_at_5_with_one(self):
        got = self.import_rows([self.row(2001, 5), self.row(2002, 6), self.row(2003, 5, read_green_head=True), self.row(2004, 6, read_green_head=True), self.row(2005, 4)])
        self.assertEqual(got, {"2001": 4, "2002": 4, "2003": 5, "2004": 5, "2005": 4})
        self.assertNotIn(6, got.values())

    def test_the_old_stage_is_kept_as_a_fact_and_said_in_the_reason(self):
        con = db.migrate(db.connect())
        importer.import_rows(con, [self.row(2002, 6)], "fictional.json", 1700000000)
        r = con.execute("SELECT snapshot, blocked_by FROM tickets WHERE ticket='2002'").fetchone()
        s = json.loads(r["snapshot"])
        self.assertEqual(s["context"]["imported"]["old_stage"], 6)
        self.assertIn("old stage 6", r["blocked_by"])


class TheReadSide(unittest.TestCase):
    def test_per_stage_counts_have_no_6(self):
        con = db.migrate(db.connect())
        g = readapi.gates(con)
        self.assertEqual(sorted(g["per_stage"]), ["0", "1", "2", "3", "4", "5", "6", "7"])
        self.assertNotIn("DERIVED_5", g["per_gate"])


if __name__ == "__main__":
    unittest.main()
