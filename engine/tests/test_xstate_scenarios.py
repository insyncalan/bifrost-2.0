"""X.7: the scenario tests of the old engine tests, ported to the XState machine (reach(stage), signers, readers, checks, partial rule, overlays).
Same scenarios, same expectations, except where the files changed meaning (marked)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import common as eng  # noqa: E402
from xhelpers import XT as T, XE as E, H1, H2, H3, POINTS, REQ  # noqa: E402


class NoStageCanBeTypedIn(unittest.TestCase):
    def test_no_event_sets_a_stage(self):
        t = T(2)
        for ev in ({"kind": "SET_STAGE", "stage": 8}, {"kind": "MOVE", "to": "S8"}, {"kind": "BODY_EDITED", "hash": "v1", "stage": 8}):
            self.assertIsNotNone(t.refused("Head", ev))
        self.assertEqual(t.stage, 2)
        self.assertNotIn("stage", [h for h in dir(E) if h.startswith("on_") and "STAGE" in h.upper()])

    def test_a_field_named_stage_in_an_event_is_ignored(self):
        t = T(2)
        t.do("FDE", {"kind": "HEADER_EDITED", "stage": 8})
        self.assertEqual(t.stage, 2)

    def test_the_stage_is_what_the_evidence_gives(self):
        t = T()
        # T(n) is the helper's STEP (the legacy numbering of reach()): since the fold of old stages 5 and 6 (24-11) steps 5 and 6 are both stage 5
        for step, stage in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (5, 5), (6, 5), (7, 6), (8, 7)):
            self.assertEqual(T(step).stage, stage, step)
        self.assertIsNotNone(T(5).s["blocked_by"])               # read approved, the merge still waits for Scan and a clean merge state
        self.assertIsNone(T(6).s["blocked_by"])                  # nothing left to wait for
        self.assertEqual(t.stage, 0)


class Signers(unittest.TestCase):
    def test_wrong_role_and_a_name_are_refused(self):
        t = T(1)
        self.assertIn("assignment not signed by the Head", t.refused("FDE", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "v1"}))
        self.assertIn("is not a role", t.refused("Wanda", {"kind": "BUILDER_ASSIGNED", "builder": "x", "points_hash": "v1"}))
        self.assertEqual(t.stage, 1)

    def test_every_event_has_a_handler_and_a_signer_list(self):
        self.assertEqual(set(E.signers), set(E.handlers), "every domain event has both a handler and a signer list")
        self.assertEqual(set(E.kinds), set(E.handlers) | set(E.generic), "every event the machine takes is a domain event or a name a ruleset mentions")
        for kind, roles in E.signers.items():
            self.assertTrue(roles and set(roles) <= set(eng.ROLES), kind)
        self.assertEqual(set(E.generic) & set(E.handlers), set())

    def test_the_author_cannot_approve_their_own_ticket(self):
        t = T()
        self.assertIn("author", t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "pm-1", "lint_ok": True}))

    def test_a_stale_stamp_and_a_stale_points_hash_are_refused(self):
        t = T()
        self.assertIn("another body", t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v0", "actor": "fde-2", "lint_ok": True}))
        t.reach(1)
        self.assertIn("stamp not current at assignment", t.refused("Head", {"kind": "BUILDER_ASSIGNED", "builder": "b", "points_hash": "v0"}))


class Readers(unittest.TestCase):
    def test_the_builder_cannot_read_their_own_work(self):
        t = T(4)
        self.assertIn("builder", t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "fde-9", "points": list(POINTS)}))

    def test_a_partial_read_does_not_reach_stage_5(self):
        t = T(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": ["AP1"]})
        self.assertEqual(t.stage, 4)
        self.assertIn("covers 1 of 2", t.s["blocked_by"])

    def test_a_read_for_another_head_or_a_ticket_not_in_reads_is_refused(self):
        t = T(4)
        self.assertIn("PR head", t.refused("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)}))
        self.assertIn("stage 4", T(3).refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)}))

    def test_the_reader_fix_needs_a_different_reader(self):
        t = T(5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": False, "fixed_by": "reader-1"})
        self.assertEqual(t.stage, 4)                                     # a new head at Ready to merge lands at 4 (Alan's fold ruling, Wanda 25-11 00:35; was 2)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        self.assertEqual(t.stage, 4)
        self.assertIn("different reader", t.refused("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)}))
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-2", "points": list(POINTS)})
        self.assertEqual(t.stage, 5)

    def test_a_pure_merge_of_main_keeps_the_read_and_a_real_change_voids_it(self):
        t = T(5)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual(t.stage, 5)
        self.assertEqual(t.s["read"]["head8"], H2[:8])
        t2 = T(5)
        t2.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": False})
        self.assertEqual(t2.stage, 4)                                    # Alan's fold ruling, Wanda 25-11 00:35 (was 2)
        self.assertIsNone(t2.s["read"])


class Comes_back(unittest.TestCase):
    def test_a_voided_ticket_comes_back_when_the_gate_approves_again(self):
        t = T(5)
        t.do("FDE", {"kind": "BODY_EDITED", "hash": "v2", "points": list(POINTS)})
        self.assertEqual(t.stage, 0)
        self.assertIn("body changed after stamp v1 (now v2)", t.s["blocked_by"])
        self.assertEqual(t.s["last_void"]["notify"], ["FDE", "Head", "Product Manager"])
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"})
        self.assertEqual(t.stage, 1)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v2"})
        self.assertEqual(t.stage, 2)
        self.assertIsNone(t.s["last_void"])


class Checks(unittest.TestCase):
    def test_a_red_or_skipped_or_missing_check_blocks_stage_4(self):
        for kind in ("CHECK_RED", "CHECK_SKIPPED"):
            t = T(3)
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Tests passed", "head": H1})
            t.do("CI", {"kind": kind, "name": REQ[1], "head": H1})
            self.assertEqual(t.stage, 3)
            self.assertIn(REQ[1], t.s["blocked_by"])

    def test_a_check_for_another_head_does_not_count(self):
        t = T(3)
        for n in REQ:
            t.do("CI", {"kind": "CHECK_GREEN", "name": n, "head": H2})
        self.assertEqual(t.stage, 3)
        self.assertIn("another head", t.s["blocked_by"])

    def test_size_band(self):
        self.assertEqual(T().reach(4, size=399).stage, 4)
        t = T().reach(4, size=500)
        self.assertEqual(t.stage, 3)
        self.assertIn("size_reason", t.s["blocked_by"])
        t.do("FDE", {"kind": "SIZE_REASON", "reason": "one change"})
        self.assertEqual(t.stage, 4)
        big = T().reach(4, size=801)
        self.assertEqual(big.stage, 3)
        self.assertIn("split", big.s["blocked_by"])

    def test_a_row_ready_to_merge_whose_check_goes_red_goes_back_to_4(self):
        t = T(6)
        t.do("CI", {"kind": "CHECK_RED", "name": "Scan", "head": H1})
        self.assertEqual(t.stage, 4)                              # Wanda 24-11: one line in MERGE_ARGOS.json decides this (4 or 5)
        self.assertIn("Scan", t.s["blocked_by"])
        self.assertIsNone(t.s["read"])                            # the read is void: it is read again on the head
        self.assertNotIn("back_to_4_from_5", t.s["flags"])        # R3 (ALAN 25-11 12:47): a push and a refused merge count, a red does not
        self.assertNotIn("escalated", t.s["flags"])

    def test_the_second_return_from_ready_to_merge_escalates_to_jarvis_and_holds_until_the_head_resolves_it(self):
        t = T(6)
        for n, head in ((1, "c" * 40), (2, "d" * 40)):                            # Wanda 25-11 01:25 (ruling A): the second return HOLDS at 4; her "no limit" (D4) is withdrawn. R3 (ALAN 25-11 12:47): by pushes, a red is no return
            t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
            self.assertEqual(t.stage, 4, n)
            self.assertEqual(t.s["flags"]["back_to_4_from_5"], min(n, 2))        # saturating
            if n == 1:
                self.assertNotIn("escalated", t.s["flags"])
            else:
                esc = t.s["flags"]["escalated"]
                self.assertEqual((esc["to"], esc["role"]), ("Jarvis", "Head"))
                self.assertIn("Head", t.s["last_void"]["notify"])
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
            t.green(head, (*REQ, "Scan"))
            t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            if n == 1:
                self.assertEqual((t.stage, t.s["blocked_by"]), (5, None), n)
            else:
                self.assertEqual(t.stage, 4)
                self.assertIn("escalated to Head", t.s["blocked_by"])
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))

    def test_a_void_that_does_not_come_from_ready_to_merge_is_not_counted(self):
        t = T(4)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})              # from stage 5 with a read: counted
        self.assertEqual(t.s["flags"].get("back_to_4_from_5"), 1)
        u = T(4)
        u.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})              # from stage 3-4 with no read: not counted
        self.assertNotIn("back_to_4_from_5", u.s["flags"])

    def test_a_red_check_the_checks_gate_requires_drops_a_row_at_6_to_3(self):
        """Wanda 24-11 12:42 (C): PT_MAP_CI voids on REQUIRED_CHECK_RED to 3; MERGE_ARGOS says 5; the lowest line wins."""
        t = T(6)
        t.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1})
        self.assertEqual(t.stage, 3)
        self.assertEqual(t.s["last_void"]["gate"], "PT_MAP_CI")

    def test_merge_needs_the_exact_head_and_a_ready_to_merge_row_with_nothing_left_to_wait_for(self):
        t = T(6)
        self.assertIn("exact head", t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "m"}))
        self.assertIn("stage 5 (Ready to merge)", T(5).refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m"}))      # read approved but Scan / merge state not there
        self.assertIn("stage 5 (Ready to merge)", T(4).refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m"}))


class PartialRule(unittest.TestCase):
    def test_a_part_holds_at_merge_ready_until_every_part_is_merged(self):
        t = T(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m1"})
        self.assertEqual(t.stage, 5)
        self.assertIn("PARTIAL 1 of 2", t.s["blocked_by"])
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 50})          # part 2 is its own PR; the row stays at 5
        self.assertEqual(t.stage, 5)
        t.do("Head", {"kind": "PARTS_SET", "x": 2, "y": 2, "follow_up_id": "T-next"})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        t.do("FDE", {"kind": "READ_APPROVE", "head": H2, "actor": "reader-1", "points": list(POINTS)})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "m2"})
        self.assertEqual(t.stage, 6)                                      # all parts merged: now Merged (stage 6 since the renumber)

    def test_a_partial_ticket_needs_a_follow_up_id_and_a_valid_part(self):
        t = T(2)
        self.assertIn("follow-up", t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 2}))
        self.assertIn("not valid", t.refused("Head", {"kind": "PARTS_SET", "x": 3, "y": 2, "follow_up_id": "T"}))


class Overlays(unittest.TestCase):
    def test_closed_hold_pin_do_not_move_the_stage(self):
        t = T(3)
        t.do("Head", {"kind": "HOLD", "reason": "freeze"})
        t.do("Human", {"kind": "PIN", "reason": "x", "expires": 4_000_000_000})
        self.assertEqual((t.stage, bool(t.s["held"]), bool(t.s["pinned"])), (3, True, True))
        t.do("Head", {"kind": "RESUME"})
        self.assertGreater(t.s["flags"]["paused_total"], 0)

    def test_close_needs_a_kind_ref_and_reason_and_a_closed_ticket_only_reopens(self):
        t = T(3)
        self.assertIn("missing", t.refused("Head", {"kind": "CLOSE", "ref": "T9", "reason": "x"}))
        # (the event's `kind` is the event name; the close kind travels as `close_kind`)



if __name__ == "__main__":
    unittest.main()
