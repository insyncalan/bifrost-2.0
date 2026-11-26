"""25-11, Lang's list 4 (N1, N2) and lists 2, 3, all reproduced on 113066d first; Wanda's rulings A and C (01:25, provisional until the Human confirms).
 1 a stage is never typed onto a row of our own: MIGRATED is for a row the importer created, with nothing of its own on it.
 2 an event about another head is kept as a fact and moves nothing.
 3 after the last part is merged there is no new PR and no new part count.
 4 a chase or an activity note is not evidence: an imported row keeps its stage.
 5 (A) the second return from Ready to merge is an escalation to the Head that HOLDS the row at 4 until the Head resolves it.
 6 (C) a revert or a wrong tag on a closed row is an alarm to the Head, never lost and never an automatic reopen.
LIMIT: an alarm of 6 ends with the Head's REOPEN only; a row made by hand with the importer's own CREATED words can still be imported (the Head signs both)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, importer, ledger, readapi  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

MIG = {"kind": "MIGRATED", "row": 77, "legacy": {"stage": 7, "src": "x"}, "source": {"file": "f", "row_sha": "s"}}


def imported(stage=2, **over):
    con = db.migrate(db.connect())
    importer.import_rows(con, [dict({"row": 9, "stage": stage, "title": "t", "owner": "cap", "release": "1.3", "src": "x"}, **over)], "f.json", 1_700_000_000, XE)
    return con


def send(con, by, ev, ref, ts=1_700_000_100):
    return ledger.submit(con, {"ticket": "9", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)


def stage(con):
    return con.execute("SELECT stage FROM tickets").fetchone()[0]


class NoStageIsTyped(unittest.TestCase):
    def test_a_row_of_our_own_is_never_imported_over_at_any_step(self):
        for step in (None, 1, 2, 3, 4, 5, 6, 7, 8):
            t = XT(step)
            self.assertIn("importer", t.refused("Head", dict(MIG)) or "ACCEPTED", step)

    def test_nor_after_its_body_changed_with_a_pr_open(self):
        for ev in ({"kind": "BODY_EDITED", "hash": "v9", "points": ["AP1"]},):
            t = XT(6)
            t.do("FDE", ev)
            self.assertIn("importer", t.refused("Head", dict(MIG)) or "ACCEPTED")
            self.assertEqual((t.s["pr"]["number"], t.s["pr"]["state"]), (2100, "open"))

    def test_neither_a_row_of_our_own_without_points_nor_one_that_already_has_an_event(self):
        con = db.migrate(db.connect())
        self.assertEqual(send(con, "Head", {"kind": "CREATED", "hash": "v1", "points": [], "author_actor": None}, "c")["status"], "accepted")
        self.assertEqual(send(con, "Head", dict(MIG, row=9), "m")["status"], "rejected")
        con = db.migrate(db.connect())
        send(con, "Head", {"kind": "CREATED", "hash": "legacy", "points": ["AP1"], "author_actor": None}, "c")
        self.assertEqual(send(con, "Head", dict(MIG, row=9), "m")["status"], "rejected")
        con = db.migrate(db.connect())
        send(con, "Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None}, "c")
        self.assertEqual(send(con, "Head", {"kind": "OWNER_SET", "owner": "cap"}, "o")["status"], "accepted")
        self.assertEqual(send(con, "Head", dict(MIG, row=9), "m")["status"], "rejected")

    def test_an_imported_row_whose_pr_or_builder_came_in_natively_is_not_imported_over(self):
        for by, ev in (("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 10}), ("FDE", {"kind": "REVIEW_APPROVE", "hash": "legacy", "actor": "fde-2", "lint_ok": True})):
            con = imported(4)
            if send(con, by, ev, "e")["status"] != "accepted":
                continue
            self.assertEqual(send(con, "Head", dict(MIG, row=9), "m")["status"], "rejected", ev["kind"])

    def test_the_merge_and_release_facts_need_the_import(self):
        for step in (None, 4, 6, 7):
            t = XT(step)
            self.assertIsNotNone(t.refused("Head", {"kind": "MERGE_FACT_IMPORTED", "pr": 999, "source": "x"}), step)
            self.assertIsNotNone(t.refused("Head", {"kind": "RELEASE_FACT_IMPORTED", "tag": "v1.3.9", "source": "x"}), step)

    def test_an_imported_row_that_changed_is_imported_again_until_its_own_evidence_took_over(self):
        con = imported(2)
        self.assertEqual(send(con, "Head", dict(MIG, row=9, legacy={"stage": 3, "src": "x"}), "again")["status"], "accepted")
        self.assertEqual(stage(con), 3)
        send(con, "FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": ["AP1"]}, "body")
        self.assertEqual(send(con, "Head", dict(MIG, row=9), "third")["status"], "rejected")


class AnotherHead(unittest.TestCase):
    def test_a_late_result_of_an_old_head_moves_nothing_at_any_stage(self):
        for make in (lambda: XT(4), lambda: XT(5), lambda: XT(6)):
            for kind in ("CHECK_RED", "CHECK_SKIPPED", "CHECK_GREEN"):
                t = make()
                before = (t.stage, t.s["blocked_by"], json.dumps(t.s["checks"], sort_keys=True), json.dumps(t.s["loops"]), t.s["last_void"])
                t.do("CI", {"kind": kind, "name": REQ[0], "head": H3})
                self.assertEqual((t.stage, t.s["blocked_by"], json.dumps(t.s["checks"], sort_keys=True), json.dumps(t.s["loops"]), t.s["last_void"]), before, kind)

    def test_during_the_hold_at_4_a_late_red_of_the_old_head_does_not_end_it(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "scan and checks missing on the new head: ci_scan, Tests passed, bifrost-point-map, bifrost-closes-guard, bifrost-test-exists, nocards"))      # moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was "scan and checks missing on the new head"

    def test_a_late_red_is_not_counted_as_a_red_run(self):
        t = XT(3)
        for _ in range(4):
            t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H3, "cause": "c"})
        self.assertNotIn("3", t.s["loops"])
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1, "cause": "c"})
        self.assertEqual(t.s["loops"]["3"]["attempts"], {"c": 1})

    def test_a_late_scan_of_an_old_head_does_not_replace_the_scan_of_this_one(self):
        t = XT(4)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H3})
        self.assertEqual((t.stage, t.s["ci_scan"]["head"]), (4, H1))

    def test_a_red_of_this_head_still_counts_and_moves(self):
        t = XT(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})
        self.assertEqual((t.stage, t.s["loops"]["3"]["attempts"]), (3, {REQ[0]: 1}))      # ruling B: it counts as the first red run at 3 (no cause given: the failing check is the cause, updated plan item 4; was "unknown")

    def test_a_result_that_arrives_before_its_head_is_kept_for_it(self):
        t = XT(3)
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H2})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})
        self.assertEqual(t.s["checks"].get(REQ[0], {}).get("head"), None if REQ[0] not in t.s["checks"] else H2)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        self.assertEqual(t.stage, 4)


class AfterTheMerge(unittest.TestCase):
    def test_no_new_pr_and_no_new_part_count(self):
        for make in (lambda: XT(7), lambda: XT(8), lambda: self.one_of_one()):
            t = make()
            s = t.stage
            self.assertIsNotNone(t.refused("FDE", {"kind": "PR_OPENED", "pr": 2200, "head": H2, "size": 10}), s)
            for x, y in ((1, 1), (1, 0)):                                          # a RAISED count is allowed since the ruling of 03:34 (M19454): test_old_evidence_25_11
                self.assertIsNotNone(t.refused("Head", {"kind": "PARTS_SET", "x": x, "y": y, "follow_up_id": "T"}), (s, x, y))
            self.assertEqual(t.stage, s)

    def one_of_one(self):
        t = XT().reach(6, parts=(1, 1))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        return t

    def test_the_count_never_goes_below_what_is_merged(self):
        t = XT().reach(6, parts=(1, 4))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 40})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-2", "points": list(POINTS)})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})
        self.assertIn("merged already", t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}) or "ACCEPTED")
        self.assertEqual(t.stage, 5)

    def test_between_parts_the_count_can_still_be_corrected_but_not_below_what_is_merged(self):
        t = XT().reach(6, parts=(1, 3))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        self.assertIsNone(t.refused("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T"}))
        self.assertEqual(t.stage, 5)
        self.assertIsNotNone(t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 0, "follow_up_id": "T"}))


class Imported(unittest.TestCase):
    def test_a_note_or_a_chase_is_not_evidence(self):
        for s, by, ev in ((2, "FDE", {"kind": "ACTIVITY", "what": "a push"}), (4, "CI", {"kind": "ACTIVITY", "what": "a push"}), (2, "Scheduler", {"kind": "CHASE"}),
                          (0, "FDE", {"kind": "REVIEW_CHANGES"}), (7, "CI", {"kind": "SHARD_FAILED"})):
            con = imported(s, **({"pr": 5} if s == 7 else {}))                        # a Merged row of the old ledger keeps its stage by its merged PR
            at = stage(con)
            self.assertEqual(send(con, by, ev, "e", 1_700_010_000)["status"], "accepted", ev["kind"])      # past the 2 h of Building (RR:133)
            self.assertEqual(stage(con), at, (s, ev["kind"]))


class SecondReturn(unittest.TestCase):
    def back(self, t, head):
        t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        t.green(head)
        t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-2", "points": list(POINTS)})

    def twice(self):
        t = XT(6)
        self.back(t, H2)
        self.assertEqual(t.stage, 5)                                             # the first return is free
        self.back(t, H3)
        return t

    def test_it_holds_the_row_at_4_with_all_its_evidence_until_the_head_resolves_it(self):
        t = self.twice()
        self.assertEqual(t.stage, 4)
        self.assertIn("escalated to Head", t.s["blocked_by"])
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H3})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H3, "merge_sha": "m" * 40}))
        for by in ("wanda", "Product Manager", "FDE", "Human"):
            self.assertIsNotNone(t.refused(by, {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"}), by)
        self.assertIsNotNone(t.refused("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "  "}))
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "looked at"})
        self.assertEqual(t.stage, 5)
        self.assertNotIn("escalated", t.s["flags"])
        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H3, "merge_sha": "m" * 40}))

    def test_the_list_shows_it_and_drops_it_when_resolved_and_a_merged_row_is_never_on_it(self):
        t = self.twice()
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "R", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        self.assertEqual([(r["kind"], r["to"], r["visible_to"]) for r in readapi.escalations(con)], [("back_to_4_from_5", "Head", ["wanda"])])
        ledger.submit(con, {"ticket": "R", "event": {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"}, "signed_by": "Head", "order_ref": "res", "ts": t.ts + 60}, XE)
        self.assertEqual(readapi.escalations(con), [])

    def test_after_the_resolution_two_more_returns_escalate_again(self):
        t = self.twice()
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
        self.back(t, "d" * 40)
        self.assertEqual(t.stage, 5)
        self.back(t, "e" * 40)
        self.assertEqual(t.stage, 4)

    def test_with_the_changes_cap_hit_too_each_role_resolves_its_own_and_both_are_needed(self):
        t = XT(6)
        self.back(t, H2)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H3, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H3})
        t.green(H3)
        for n in (5, 6):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H3, "actor": f"reader-{n}", "points": ["AP1"]})
        t.do("FDE", {"kind": "READ_APPROVE", "head": H3, "actor": "reader-7", "points": list(POINTS)})
        self.assertEqual(t.stage, 4)
        t.do("wanda", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
        self.assertEqual(t.stage, 4)
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
        self.assertEqual(t.stage, 5)


class ClosedRow(unittest.TestCase):
    def shipped(self):
        t = XT(8)
        t.do("CI", {"kind": "ISSUE_OBSERVED", "state": "closed", "reason": "completed", "seen_ts": t.ts})
        return t

    def test_a_revert_or_a_wrong_tag_on_a_closed_row_is_an_alarm_and_the_row_stays_closed(self):
        for by, ev, word in (("CI", {"kind": "PR_REVERTED"}, "PR_REVERTED"), ("Head", {"kind": "WRONG_TAG", "name": "v1.3.8"}, "WRONG_TAG")):
            t = self.shipped()
            self.assertIsNone(t.refused(by, dict(ev)), word)
            self.assertEqual((t.s["closed"]["kind"], t.stage), ("shipped", 7))
            a = t.s["late_alarm"]
            self.assertIn(word, a["text"])
            self.assertEqual(a["to"], "Head")
            t.do("Head", {"kind": "REOPEN"})
            self.assertIsNone(t.s["late_alarm"])
            self.assertEqual(t.s["merged"] is None, word == "PR_REVERTED")                     # open again: it has done its own work (07:10, FINAL; the wrong tag 07:17, PROVISIONAL)  [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R8: 'it lands at REOPEN'; Alan 14:31 item 1: 'C7: yes, widen ruling C as Lang's draft sheet says.' (lang-alan-questions-25-11-v2.md:12 (R8 = ruling C: a revert or wrong tag told on a closed row)); Lang stale-labels-6a3ee89]
            self.assertEqual(bool(t.s["tag"] and t.s["tag"].get("wrong")), word == "WRONG_TAG")

    def test_who_may_say_so_is_unchanged_and_nothing_else_is_taken(self):
        t = self.shipped()
        self.assertIn("may be signed", t.refused("Scheduler", {"kind": "PR_REVERTED"}))
        for by, ev in (("CI", {"kind": "NEW_COMMIT", "head": H2}), ("FDE", {"kind": "HEADER_EDITED"}), ("Head", {"kind": "TAG_CHECK", "passed": False})):
            self.assertIn("only REOPEN", t.refused(by, ev))

    def test_it_is_on_the_alarm_list(self):
        t = self.shipped()
        t.do("CI", {"kind": "PR_REVERTED"})
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            ledger.submit(con, {"ticket": "R", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
        self.assertEqual([r["ticket"] for r in readapi.alarms(con)], ["R"])
        before = [tuple(r) for r in con.execute("SELECT stage, flags, snapshot FROM tickets")]
        ledger.rebuild(con, XE)
        self.assertEqual([tuple(r) for r in con.execute("SELECT stage, flags, snapshot FROM tickets")], before)


if __name__ == "__main__":
    unittest.main()
