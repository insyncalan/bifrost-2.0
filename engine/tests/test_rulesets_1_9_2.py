"""Items 1.9 and 2.1 to 2.9: nine gate files, a validator, and a test for EVERY voided_by line and every not_voided_by line.
EXPECTED is written out here by hand from the design documents (.doc/bifrost-invalidation-rule-example-23-11.md), separate from the JSON,
so a line dropped from a ruleset file fails a test."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import rulesets  # noqa: E402

# gate: (stage_from, stage_to, signers, {voiding event: to_stage}, [not-voiding events])
EXPECTED = {
    "LINT": (0, 1, {"FDE", "Product Manager"}, {"BODY_EDITED": 0, "SCOPE_CHANGE": 0, "POINT_MARKED_PROPOSAL": 0, "NEWER_STAMP_OTHER_HASH": 0, "READY_CHECK_WITHDRAWN": 0}, ["HEADER_EDITED"]),
    "BUILDER": (1, 2, {"Head"}, {"POINTS_EDITED": 0, "BODY_EDITED": 0, "BUILDER_RELEASED": 1}, ["AMENDMENT_APPROVED"]),
    "CI_SCAN": (2, 3, {"FDE", "CI"}, {"PR_CLOSED_UNMERGED": 2, "POINTS_VERSION_CHANGED": 0, "BODY_EDITED": 0, "NEW_COMMIT": 2, "POINT_MAP_CHANGED": 2, "TEST_RENAMED_OR_REMOVED": 2}, ["NEW_HEAD_SCAN_GREEN_MAP_SAME", "MERGE_OF_MAIN_PURE", "NAMED_TEST_FLAKY"]),      # moved with A19 (Wanda 26-11 06:22): was "NAMED_TEST_FLAKY": 2 in the voids
    "PT_MAP_CI": (3, 4, {"CI", "FDE"}, {"PR_CLOSED_UNMERGED": 2, "NEW_COMMIT": 3, "REQUIRED_CHECK_SKIPPED": 3, "BODY_EDITED": 0, "POINTS_VERSION_CHANGED": 0, "REQUIRED_CHECK_RED": 3}, ["MERGE_OF_MAIN_PURE", "IDENTICAL_PATCH"]),
    "READ": (4, 5, {"FDE", "Product Manager"}, {"BODY_EDITED": 0, "NEW_COMMIT": 4, "PR_CLOSED_UNMERGED": 2, "READ_CHANGES": 4, "READER_FIX_PUSHED": 4, "POINT_MAP_CHANGED": 2, "SCOPE_CHANGE": 0, "HEAD_MOVED": 4}, ["IDENTICAL_PATCH", "MERGE_OF_MAIN_WITH_DELTA_READ", "BY_EYE_POINT_PENDING", "MERGE_OF_MAIN_PURE"]),
    # DERIVED_5 is retired (24-11 fold of old stages 5 and 6): READ is the one computed gate 4 -> 5; its file is in archive/rulesets-24-11/
    "MERGE_ARGOS": (5, 6, {"Head"}, {"NEW_COMMIT": 4, "REQUIRED_CHECK_RED": 4, "PART_PR_CLOSED_UNMERGED": 5, "PART_COUNT_CHANGED": 5, "REQUIRED_CHECK_SKIPPED": 4, "MERGEABLE_NOT_CLEAN": 4, "PART_FOLLOWUP_MISSING": 5, "PR_CLOSED_UNMERGED": 2}, ["PART_MERGED_OTHERS_PENDING", "ARGOS_ADVISORY_RED", "MERGE_OF_MAIN_PURE", "NEW_HEAD_OTHER_PART", "MACOS_SHARD_FAILED_OR_NOT_RUN"]),
    "DONE": (6, 7, {"Product Manager"}, {"PR_REVERTED": 4, "DRIFT_DETECTED": 2, "DONE_APPROVAL_WITHDRAWN": 6, "BODY_EDITED": "stays", "SCOPE_CHANGE": "stays"}, []),      # moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): +BODY_EDITED, +SCOPE_CHANGE "stays"
    "TAG": (7, 7, {"Head", "Product Manager"}, {"TAG_CHECK_MISS": 7, "WRONG_TAG": 7, "ISSUE_REOPENED": 7, "RELEASE_PULLED_BACK_TO_PRERELEASE": 7, "BODY_EDITED": "stays", "SCOPE_CHANGE": "stays"}, ["BY_EYE_POINT_UNCHECKED", "RELEASE_RETARGETED"]),      # moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): +BODY_EDITED, +SCOPE_CHANGE "stays"
}
# refusals at the entry: nothing was approved, so they void nothing (Romanoff review 24-11, B6 and C9)
ENTRY_REFUSALS = {"BUILDER": ["SIGNER_NOT_HEAD", "STAMP_NOT_CURRENT"], "PT_MAP_CI": ["SIZE_BAND_EXCEEDED"], "READ": ["READER_IS_AUTHOR"], "DONE": ["DONE_CHECK_NAMES_OTHER_HEAD", "PARTIAL_ROW_RAISED"]}
ALL = rulesets.load_all()


class Files(unittest.TestCase):
    def test_exactly_the_eight_gates_after_the_fold(self):
        self.assertEqual(set(ALL), set(rulesets.GATES))
        self.assertEqual(set(ALL), set(EXPECTED))

    def test_every_file_validates(self):
        for g, rs in ALL.items():
            self.assertEqual(rulesets.validate(rs), [], g)

    def test_file_name_matches_gate_and_hash_is_stable(self):
        for g in ALL:
            self.assertTrue((rulesets.RULESETS / f"{g}.json").exists())
            self.assertEqual(rulesets.hash_of(ALL[g]), rulesets.hash_of(copy.deepcopy(ALL[g])))
        self.assertEqual(len({rulesets.hash_of(r) for r in ALL.values()}), 8)

    def test_stage_and_signers(self):
        for g, (a, b, signers, _, _) in EXPECTED.items():
            self.assertEqual((ALL[g]["stage_from"], ALL[g]["stage_to"]), (a, b), g)
            self.assertEqual(set(ALL[g]["signed_by_roles"]), signers, g)
        self.assertNotIn("DERIVED_5", ALL)                                  # retired: stage 5 is computed by the READ gate
        self.assertTrue((rulesets.RULESETS.parent / "archive" / "rulesets-24-11" / "DERIVED_5.json").exists())      # archived, not deleted


class VoidedByEveryLine(unittest.TestCase):
    def test_every_voided_by_line_voids_and_goes_where_the_design_says(self):
        n = 0
        for g, (_, _, _, voids, _) in EXPECTED.items():
            self.assertEqual({v["event"] for v in ALL[g]["voided_by"]}, set(voids), f"{g}: voided_by list differs from the design")
            for event, to in voids.items():
                hit = rulesets.void_for(ALL[g], event)
                self.assertIsNotNone(hit, f"{g}/{event}")
                self.assertEqual(hit["to_stage"], to, f"{g}/{event}")
                self.assertTrue(hit["notify"] and hit["blocked_by"].strip(), f"{g}/{event}: who is told and blocked_by must be filled")
                n += 1
        self.assertEqual(n, 47)                                           # moved with A19 (Wanda 26-11 06:22): 44 -> 43 (NAMED_TEST_FLAKY of CI_SCAN went to not_voided_by); moved with 2.10 (Jarvis 26-11 08:38, WO-M22793): 43 -> 47 (+4: DONE, TAG x BODY_EDITED, SCOPE_CHANGE, to_stage "stays"); 47 before the fold: DERIVED_5 had 4 voids, HEAD_MOVED moved to READ (so 8 gates, 44 lines)

    def test_every_not_voided_by_line_does_not_void(self):
        n = 0
        for g, (_, _, _, _, keep) in EXPECTED.items():
            self.assertEqual([x["event"] for x in ALL[g]["not_voided_by"]], keep, g)
            for event in keep:
                self.assertIsNone(rulesets.void_for(ALL[g], event), f"{g}/{event} must not void")
                n += 1
        self.assertEqual(n, 18)                                           # moved with A19 (Wanda 26-11 06:22): was 17 (NAMED_TEST_FLAKY of CI_SCAN came from voided_by); 18 before the fold: DERIVED_5 had one keep (MERGE_OF_MAIN_PURE), READ already had it

    def test_a_change_not_on_the_list_never_moves_the_ticket(self):
        for g in ALL:
            for stray in ("COMMENT_ADDED", "LABEL_CHANGED", "", "body_edited"):
                self.assertIsNone(rulesets.void_for(ALL[g], stray), f"{g}/{stray!r}")

    def test_a_void_never_sends_the_ticket_forward(self):
        for g, rs in ALL.items():
            for v in rs["voided_by"]:
                if v["to_stage"] != "stays":
                    self.assertLessEqual(v["to_stage"], max(rs["stage_to"], rs["stage_from"]), f"{g}/{v['event']}")

    def test_the_partial_rule_lives_in_the_merge_gate(self):
        m = ALL["MERGE_ARGOS"]
        self.assertIn("every part is merged", m["approves"])
        self.assertEqual(rulesets.void_for(m, "PART_PR_CLOSED_UNMERGED")["to_stage"], 5)    # the row stays at Ready to merge
        self.assertIsNone(rulesets.void_for(m, "PART_MERGED_OTHERS_PENDING"))

    def test_reader_fix_case(self):
        v = rulesets.void_for(ALL["READ"], "READER_FIX_PUSHED")
        self.assertEqual(v["to_stage"], 4)
        self.assertEqual(v["source"], "proposal")                         # a different reader reads the delta: confirmed 24-11, wording still a proposal in the file


class FixesFromTheDrafts(unittest.TestCase):
    """24-11d: each gap, wrong stage or contradiction the drafts already decide (Romanoff review 24-11, task 1)."""

    def test_entry_refusals_are_not_voids(self):
        for g, names in ENTRY_REFUSALS.items():
            self.assertEqual([x["event"] for x in ALL[g]["entry_refusals"]], names, g)
            for e in names:
                self.assertIsNone(rulesets.void_for(ALL[g], e), f"{g}/{e}: a refusal voids nothing")
        for g in ALL:
            if g not in ENTRY_REFUSALS:
                self.assertNotIn("entry_refusals", ALL[g])

    def test_a_refusal_also_listed_as_a_void_is_refused_by_the_validator(self):
        r = copy.deepcopy(ALL["BUILDER"]); r["entry_refusals"].append({"event": "POINTS_EDITED", "text": "x", "blocked_by": "y", "source": "page"})
        self.assertTrue(any("also in voided_by" in x for x in rulesets.validate(r)))

    def test_ci_scan_voids_on_new_head_map_change_and_test_removed(self):
        for e in ("NEW_COMMIT", "POINT_MAP_CHANGED", "TEST_RENAMED_OR_REMOVED"):
            self.assertEqual(rulesets.void_for(ALL["CI_SCAN"], e)["to_stage"], 2, e)
        self.assertIsNone(rulesets.void_for(ALL["CI_SCAN"], "MERGE_OF_MAIN_PURE"))

    def test_ready_to_merge_falls_to_building_when_the_pr_closes_unmerged(self):
        self.assertEqual(rulesets.void_for(ALL["READ"], "PR_CLOSED_UNMERGED")["to_stage"], 2)       # was DERIVED_5; the READ gate computes stage 5 now

    def test_merge_gate_carries_the_entry_to_6_evidence_and_the_part_rules(self):
        m = ALL["MERGE_ARGOS"]
        for word in ("merge commit sha", "Tests passed", "Rule 20", "follow-up ticket", "Row <id> part <x> of <y>", "mergeable state clean"):
            self.assertIn(word, m["approves"], word)
        for k in ("merged_pr", "merge_commit_sha", "follow_up_id", "part_x", "part_y"):
            self.assertIn(k, m["recorded_as"], k)
        self.assertIn("recorded at the entry to 6", ALL["DONE"]["approves"])
        self.assertIn("never raised", ALL["DONE"]["approves"])

    def test_merge_gate_pure_merge_other_part_and_macos_never_void(self):
        for e in ("MERGE_OF_MAIN_PURE", "NEW_HEAD_OTHER_PART", "MACOS_SHARD_FAILED_OR_NOT_RUN"):
            self.assertIsNone(rulesets.void_for(ALL["MERGE_ARGOS"], e), e)
        self.assertEqual(rulesets.void_for(ALL["MERGE_ARGOS"], "NEW_COMMIT")["to_stage"], 4)   # still a void for a real new head

    def test_identical_patch_keeps_the_read_and_the_checks(self):
        for g in ("READ", "PT_MAP_CI"):
            self.assertIsNone(rulesets.void_for(ALL[g], "IDENTICAL_PATCH"), g)

    def test_read_voids_on_point_map_change_and_scope_change(self):
        self.assertEqual(rulesets.void_for(ALL["READ"], "POINT_MAP_CHANGED")["to_stage"], 2)
        self.assertEqual(rulesets.void_for(ALL["READ"], "SCOPE_CHANGE")["to_stage"], 0)

    def test_tag_is_report_only_for_the_first_two_cuts_and_a_retarget_keeps_the_row(self):
        self.assertIn("REPORT-ONLY for the first two cuts", ALL["TAG"]["approves"])
        self.assertIn("report-only for the first two cuts", rulesets.void_for(ALL["TAG"], "TAG_CHECK_MISS")["text"])
        self.assertIsNone(rulesets.void_for(ALL["TAG"], "RELEASE_RETARGETED"))


class ValidatorRefuses(unittest.TestCase):
    def base(self):
        return copy.deepcopy(ALL["LINT"])

    def assertBad(self, rs, text):
        p = rulesets.validate(rs)
        self.assertTrue(any(text in x for x in p), (text, p))

    def test_each_defect_is_named(self):
        r = self.base(); r["gate"] = "NINTH"; self.assertBad(r, "not one of the nine")
        r = self.base(); r["version"] = 0; self.assertBad(r, "version")
        r = self.base(); r["kind"] = "x"; self.assertBad(r, "kind")
        r = self.base(); r["stage_to"] = 9; self.assertBad(r, "stage_to")
        r = self.base(); r["approves"] = ""; self.assertBad(r, "approves")
        r = self.base(); r["recorded_as"] = []; self.assertBad(r, "recorded_as")
        r = self.base(); r["signed_by_roles"] = ["Wanda"]; self.assertBad(r, "signed_by_roles")
        r = self.base(); r["signed_by_roles"] = []; self.assertBad(r, "signed_by_roles")
        r = self.base(); r["voided_by"] = []; self.assertBad(r, "voided_by")
        r = self.base(); r["voided_by"][0]["to_stage"] = 12; self.assertBad(r, "to_stage")
        r = self.base(); r["voided_by"][0]["notify"] = ["Jarvis"]; self.assertBad(r, "notify")
        r = self.base(); r["voided_by"][0]["blocked_by"] = ""; self.assertBad(r, "blocked_by")
        r = self.base(); r["voided_by"][0]["source"] = "guess"; self.assertBad(r, "source")
        r = self.base(); r["voided_by"].append(copy.deepcopy(r["voided_by"][0])); self.assertBad(r, "twice")
        r = self.base(); r["not_voided_by"].append({"event": "BODY_EDITED", "text": "x", "source": "page"}); self.assertBad(r, "also in voided_by")
        self.assertEqual(rulesets.validate("nope"), ["the ruleset is not an object"])

    def test_the_database_stores_a_ruleset_row(self):
        from bifrost import db
        con = db.migrate(db.connect())
        for g, rs in ALL.items():
            con.execute("INSERT INTO rulesets VALUES (?,?,?,?,?,?)", (g, rs["version"], rulesets.hash_of(rs), rulesets.canon(rs), "Human", 1))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rulesets").fetchone()[0], 8)


if __name__ == "__main__":
    unittest.main()
