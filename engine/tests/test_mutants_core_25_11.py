"""Mutation-testing gap closers for xstate/core.mjs and xstate/machine.mjs (25-11). Each test kills the surviving single-point mutant named in its comment
(file:line is the original code). Offline scratch only: the XState engine on its own state."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

MAP = {p: "Covered" for p in POINTS}


def read_ok(t, actor="reader-1", points=None, head=H1):
    t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": actor, "points": list(POINTS if points is None else points)})


class TheDerivedChain(unittest.TestCase):
    def test_a_builder_whose_points_hash_is_old_holds_the_row_at_1(self):              # core.mjs:64 `b.points_hash !== s.body_hash` dropped
        t = XT(2)                                                                        # no event leads here any more (DR9, 25-11: a scope change takes the builder too): the guard is asked on a stored row
        st = json.loads(json.dumps(t._st))
        st["context"]["builder"]["points_hash"] = "v0"
        self.assertEqual(tuple(XE.derive(st)), (1, "points changed after the builder was assigned"))

    def test_no_point_map_holds_the_row_at_2_even_with_a_scan(self):                   # core.mjs:67 the map guard
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual((t.stage, t.s["blocked_by"]), (2, "no point map drafted"))

    def test_a_scan_on_another_head_is_not_a_scan(self):                               # core.mjs:69 `s.ci_scan.head !== pr.head` dropped
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual((t.stage, t.s["blocked_by"]), (2, "ci_scan not recorded on head aaaaaaaa"))

    def test_a_latched_pt_ok_survives_a_check_on_another_head(self):                   # core.mjs:72 `bad && !latched` -> `bad`
        t = XT(4)
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H2})
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))

    def test_size_800_is_not_over_the_split_and_801_is(self):                          # core.mjs:74 `>` -> `>=`
        t = XT(4, size=800)
        self.assertEqual((t.stage, t.s["blocked_by"]), (3, "PR is 800 lines: needs a size_reason"))
        t.do("FDE", {"kind": "SIZE_REASON", "reason": "one file"})
        self.assertEqual(t.stage, 4)
        t = XT(4, size=801)
        t.do("FDE", {"kind": "SIZE_REASON", "reason": "one file"})
        self.assertEqual(t.stage, 3)

    def test_size_400_needs_a_reason_and_399_does_not(self):                           # core.mjs:75 `>=` -> `>`
        self.assertEqual((XT(4, size=400).stage, XT(4, size=399).stage), (3, 4))

    def test_a_read_must_name_exactly_the_mapped_points(self):                         # core.mjs:81 sameSet -> length test
        t = XT(4)
        read_ok(t, points=["AP1", "ZZ"])
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "read covers 1 of 2 points"))
        read_ok(t, points=["AP1", "AP2", "ZZ"])
        self.assertEqual((t.stage, t.s["blocked_by"]), (4, "read covers 2 of 2 points"))

    def test_a_skipped_scan_at_merge_time_is_not_green(self):                          # core.mjs:95 `c.result !== "green"` -> `=== "red"`
        t = XT(6)
        t.do("CI", {"kind": "CHECK_SKIPPED", "name": "Scan", "head": H1})              # voids back to 4, the skipped Scan stays recorded
        read_ok(t)
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, "Scan is skipped"))
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}))

    def test_an_unverified_tag_withholds_the_label(self):                              # core.mjs:112 `verified === true` -> `!== false`
        t = XT(7)
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": H1})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.2.3"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (7, "label withheld: the tag check has not passed"))

    def test_an_imported_merge_needs_the_imported_done_fact(self):                     # core.mjs:105 `!done.imported` dropped
        t = XT.__new__(XT)                                                                # a row as the importer creates it: a row of our own is never imported over (25-11)
        t.E, t._st, t.ts, t.log = XE, None, 1_700_000_000, []
        t.do("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None})
        t.do("Head", {"kind": "MIGRATED", "row": "R1", "legacy": {"stage": 7}, "source": "s"})
        t.do("Head", {"kind": "MERGE_FACT_IMPORTED", "source": "s", "pr": 5})
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": "", "acceptance_verified_sha": "m" * 40})                  # a done-check of the empty head of an imported merge is not the imported fact
        self.assertEqual((t.stage, t.s["blocked_by"]), (6, "merged (imported from the old ledger): waiting for the done-check on the merged head"))

    def test_a_partial_row_with_nothing_merged_is_derived_by_its_gates(self):         # core.mjs:119 `>= 1` -> `>= 0`
        t = XT(3, parts=(1, 2))
        self.assertEqual((t.stage, t.s["blocked_by"]), (3, "Tests passed is missing"))

    def test_a_zero_point_ticket_is_not_passed_by_a_changes_read(self):                # core.mjs:78 verdict guard (reachable only with no points)
        t = XT()
        t.do("Head", {"kind": "BODY_EDITED", "hash": "v2", "points": []})
        t.do("FDE", {"kind": "REVIEW_APPROVE", "hash": "v2", "actor": "fde-2", "lint_ok": True})
        t.do("Product Manager", {"kind": "READY_SIGNED", "hash": "v2"})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": "v2"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 10})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {}})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        t.green(H1)
        self.assertEqual(t.stage, 4)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-1", "points": []})
        self.assertEqual(t.stage, 4)
        self.assertEqual(t.s["read"]["verdict"], "CHANGES")


class TheVoids(unittest.TestCase):
    def test_a_void_line_below_its_stage_from_does_nothing(self):                      # core.mjs:231 `stage < r.stage_from` dropped
        t = XT(4)
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        self.assertEqual((t.stage, t.s["last_void"], t.s["flags"].get("voids")), (4, None, None))

    def test_the_void_counter_counts_every_hit(self):                                  # core.mjs:245 `hits.length` -> 1
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2})
        self.assertEqual(t.s["flags"]["voids"], 5)

    def test_a_closed_part_pr_counts_both_lines(self):                                 # core.mjs:355 PART_PR_CLOSED_UNMERGED line dropped
        t = XT(6, parts=(1, 2))
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        self.assertEqual((t.s["last_void"]["event"], t.s["flags"]["voids"]), ("PR_CLOSED_UNMERGED", 5))

    def test_a_changed_part_count_is_a_void_and_does_not_count_as_a_return_to_reads(self):   # core.mjs:375 void dropped; core.mjs:206 `lv.ts === ts` dropped
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 3, "follow_up_id": "T-n"})
        self.assertEqual((t.stage, t.s["last_void"]["event"], t.s["flags"]["voids"]), (5, "PART_COUNT_CHANGED", 1))
        read_ok(t, actor="reader-2", points=["AP1"])                                   # 5 -> 4 by a read that covers less, with an OLD void on record
        self.assertEqual(t.stage, 4)
        self.assertNotIn("back_to_4_from_5", t.s["flags"])

    def test_a_read_void_clears_the_merge_state(self):                                 # core.mjs:15 READ: ["read", "merge_state"]
        t = XT(6)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2", "points": ["AP1"]})
        self.assertIsNone(t.s["merge_state"])

    def test_a_changed_point_map_voids_the_scan(self):                                 # core.mjs:315 POINT_MAP_CHANGED void dropped
        t = XT(4)
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": {p: "different" for p in POINTS}})
        self.assertEqual((t.stage, t.s["blocked_by"]), (2, "point map changed after the ci_scan"))

    def test_changes_leaves_a_changes_read_on_record(self):                            # core.mjs:369 READ_CHANGES fallback dropped
        t = XT(4)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-1", "points": ["AP1"]})
        self.assertEqual(t.s["read"]["verdict"], "CHANGES")


class TheHandlers(unittest.TestCase):
    def test_lint_ok_must_be_exactly_true(self):                                       # core.mjs:285 `!== true` -> falsy test
        t = XT()
        for v in ("yes", 1):
            self.assertEqual(t.refused("FDE", {"kind": "REVIEW_APPROVE", "hash": "v1", "actor": "fde-2", "lint_ok": v}), "the lint is not READY-FOR-REVIEW")

    def test_a_map_needs_a_builder(self):                                              # core.mjs:311 `stage < 2` -> `< 1`
        t = XT(1)
        self.assertEqual(t.refused("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)}), "a point map needs a builder first")

    def test_a_second_pr_is_refused_while_one_is_open(self):                           # core.mjs:323 still-open guard
        t = XT(3)
        self.assertEqual(t.refused("CI", {"kind": "PR_OPENED", "pr": 9, "head": H2}), "PR 2100 is still open")

    def test_a_new_pr_forgets_the_fixers_of_the_old_one(self):                         # core.mjs:326 `fixers: []` dropped
        t = XT(4)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "fixed_by": "fixer-1"})
        self.assertEqual(t.s["fixers"], ["fixer-1"])
        t.do("CI", {"kind": "PR_CLOSED_UNMERGED"})
        t.do("CI", {"kind": "PR_OPENED", "pr": 9, "head": H3})
        self.assertEqual(t.s["fixers"], [])

    def test_a_size_reason_is_cut_at_500(self):                                        # core.mjs:330 `.slice(0, 500)`
        t = XT(3)
        t.do("FDE", {"kind": "SIZE_REASON", "reason": "x" * 600})
        self.assertEqual(len(t.s["size_reason"]), 500)

    def test_a_pure_merge_of_main_keeps_the_merge_state_and_the_stage(self):           # core.mjs:339 `if (!pure)`
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["merge_state"]), (5, None, "clean"))


class TheMergedEvidence(unittest.TestCase):
    def test_the_same_pr_merged_twice_is_one_part(self):                               # core.mjs:384 `!s.parts.merged.some(...)` dropped
        t = XT(7, parts=(1, 2))
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H2, "size": 10})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        read_ok(t, actor="reader-3", head=H2)
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H2})
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})
        self.assertEqual(len(t.s["parts"]["merged"]), 1)
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, "PARTIAL 1 of 2: waiting for the other parts (the open part is at stage 5)"))

    def test_drift_closes_the_pr(self):                                                # core.mjs:403 `state: "closed"` dropped
        t = XT(7)
        t.do("CI", {"kind": "DRIFT_DETECTED"})
        self.assertEqual((t.stage, t.s["pr"]["state"], t.s["merged"]), (2, "closed", None))


class TheWorkStateAndFlags(unittest.TestCase):
    def test_work_state_since_moves_with_the_work_state(self):                         # core.mjs:174 `work_state_since = ts` dropped
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1})
        self.assertEqual((t.s["work_state"], t.s["work_state_since"]), ("active", t.ts))

    def test_a_stage_change_ends_a_stall_even_without_evidence(self):                  # core.mjs:217 `s.stalled = false` dropped
        t = XT(2)                                                                      # RR:133: only a stage with hours stalls, and not before them (it was sent at stage 1)
        t.ts += 2 * 3600
        t.do("Scheduler", {"kind": "STALLED"})
        self.assertEqual(t.s["work_state"], "stalled")
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        self.assertEqual((t.stage, t.s["stalled"], t.s["work_state"]), (1, False, "queued"))

    def test_leaving_a_stage_clears_its_stuck_level_and_hour_step(self):               # core.mjs:215 stuck_level / sched_step deletes
        t = XT(2)
        t.do("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "step": 1})
        self.assertEqual((t.s["flags"]["stuck_level"], t.s["flags"]["sched_step"]), ("alert", 1))
        t.do("CI", {"kind": "PR_OPENED", "pr": 1, "head": H1})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual(t.stage, 3)
        self.assertNotIn("stuck_level", t.s["flags"])
        self.assertNotIn("sched_step", t.s["flags"])

    def test_leaving_a_stage_clears_paused_since_evidence(self):                       # core.mjs:215 paused_since_evidence delete
        t = XT(1)
        t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "r"})
        t.do("Head", {"kind": "CLEAR_HOLD", "reason": "r"})
        self.assertIn("paused_since_evidence", t.s["flags"])
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "b", "points_hash": t.s["body_hash"]})
        self.assertEqual(t.stage, 2)
        self.assertNotIn("paused_since_evidence", t.s["flags"])


if __name__ == "__main__":
    unittest.main()
