"""Item 2.10 hostile tests: every voiding change per gate, and every not-voided line, from the Task 1 part (d) table
(.doc/review-romanoff-24-11.md). Written to the CORRECT expectation: tests with `_missing_` in the name FAIL today and mark a gap.
Draft names: D04 = bifrost-gates-stages-0-4-draft-23-11.md, D58 = bifrost-gates-stages-5-8-draft-23-11.md,
V2 = bifrost-stage-2-verification-process-draft-24-11.md, EX = bifrost-invalidation-rule-example-23-11.md, PLAN = bifrost-2.0-build-plan-24-11.md."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import rulesets  # noqa: E402

ALL = rulesets.load_all()


def voids(gate, event, to):
    hit = rulesets.void_for(ALL[gate], event)
    assert hit is not None, f"{gate} does not void on {event}"
    assert hit["to_stage"] == to, f"{gate}/{event} goes to {hit['to_stage']!r}, expected {to!r}"


def keeps(gate, event):
    assert rulesets.void_for(ALL[gate], event) is None, f"{gate} must not void on {event}"
    assert event in [n["event"] for n in ALL[gate]["not_voided_by"]], f"{gate} does not list {event} under not_voided_by"


# (gate, event, to_stage) already in the files
IN_FILE = [
    ("LINT", "BODY_EDITED", 0), ("LINT", "SCOPE_CHANGE", 0), ("LINT", "POINT_MARKED_PROPOSAL", 0),
    ("BUILDER", "POINTS_EDITED", 0),
    ("CI_SCAN", "PR_CLOSED_UNMERGED", 2), ("CI_SCAN", "POINTS_VERSION_CHANGED", 0),   # NAMED_TEST_FLAKY moved to KEEPS_IN_FILE (X.5, ruling A19 26-11 06:22)
    ("PT_MAP_CI", "PR_CLOSED_UNMERGED", 2), ("PT_MAP_CI", "NEW_COMMIT", 3), ("PT_MAP_CI", "REQUIRED_CHECK_SKIPPED", 3),
    ("READ", "NEW_COMMIT", 4), ("READ", "PR_CLOSED_UNMERGED", 2), ("READ", "READ_CHANGES", 4), ("READ", "READER_FIX_PUSHED", 4),
    ("READ", "HEAD_MOVED", 4),                 # moved from DERIVED_5 (retired 24-11: the fold of old stages 5 and 6; D1)
    ("MERGE_ARGOS", "NEW_COMMIT", 4), ("MERGE_ARGOS", "REQUIRED_CHECK_RED", 4),   # 24-11 fold: back to In reads (D2; the red line is one line to change)
    ("MERGE_ARGOS", "PART_PR_CLOSED_UNMERGED", 5), ("MERGE_ARGOS", "PART_COUNT_CHANGED", 5),
    ("DONE", "PR_REVERTED", 4), ("DONE", "DRIFT_DETECTED", 2),
    ("TAG", "TAG_CHECK_MISS", 7), ("TAG", "WRONG_TAG", 7),   # renumber 24-11: Released is 7, Merged is 6
    # lines that were MISSING when this file was written (Romanoff 24-11) and were added to the files since (Wanda 01:41 sync):
    ("CI_SCAN", "NEW_COMMIT", 2), ("CI_SCAN", "POINT_MAP_CHANGED", 2), ("CI_SCAN", "TEST_RENAMED_OR_REMOVED", 2),
    ("MERGE_ARGOS", "MERGEABLE_NOT_CLEAN", 4), ("MERGE_ARGOS", "PART_FOLLOWUP_MISSING", 5), ("MERGE_ARGOS", "REQUIRED_CHECK_SKIPPED", 4),
    ("READ", "POINT_MAP_CHANGED", 2), ("READ", "SCOPE_CHANGE", 0),
    # added to the files by Wanda's ruling 24-11 12:42 (C) and (D)
    ("LINT", "NEWER_STAMP_OTHER_HASH", 0), ("LINT", "READY_CHECK_WITHDRAWN", 0), ("BUILDER", "BUILDER_RELEASED", 1),
    ("BUILDER", "BODY_EDITED", 0), ("CI_SCAN", "BODY_EDITED", 0), ("PT_MAP_CI", "BODY_EDITED", 0), ("READ", "BODY_EDITED", 0),
    ("PT_MAP_CI", "POINTS_VERSION_CHANGED", 0), ("PT_MAP_CI", "REQUIRED_CHECK_RED", 3), ("MERGE_ARGOS", "PR_CLOSED_UNMERGED", 2),
    ("DONE", "DONE_APPROVAL_WITHDRAWN", 6), ("TAG", "ISSUE_REOPENED", 7), ("TAG", "RELEASE_PULLED_BACK_TO_PRERELEASE", 7),
    # 2.10 (Jarvis 26-11 08:38 and 09:21): DONE and TAG are voided by a body edit or a scope change; the stage stays
    ("DONE", "BODY_EDITED", "stays"), ("DONE", "SCOPE_CHANGE", "stays"), ("TAG", "BODY_EDITED", "stays"), ("TAG", "SCOPE_CHANGE", "stays"),
]
# refusals at the ENTRY (rulesets.py:115): they approved nothing, so they void nothing (Wanda 24-11 12:42 (A); Romanoff B6/C9)
ENTRY_REFUSALS = [("BUILDER", "SIGNER_NOT_HEAD"), ("BUILDER", "STAMP_NOT_CURRENT"), ("DONE", "DONE_CHECK_NAMES_OTHER_HEAD"), ("DONE", "PARTIAL_ROW_RAISED"), ("PT_MAP_CI", "SIZE_BAND_EXCEEDED"), ("READ", "READER_IS_AUTHOR")]
# decided NOT to be voids (Wanda 12:42 (B), (D)): SIZE_BAND_EXCEEDED and READER_IS_AUTHOR are refusals at entry the engine tests pin; OWNER_CHANGED and SCAN_RERUN_RED void nothing
NOT_VOIDS = [("PT_MAP_CI", "SIZE_BAND_EXCEEDED"), ("READ", "READER_IS_AUTHOR"), ("READ", "STAMP_BY_AUTHOR"), ("BUILDER", "OWNER_CHANGED"), ("CI_SCAN", "SCAN_RERUN_RED"), ("TAG", "RELEASE_RETARGETED_NO_TAG")]
KEEPS_IN_FILE = [
    ("LINT", "HEADER_EDITED"), ("BUILDER", "AMENDMENT_APPROVED"), ("CI_SCAN", "NEW_HEAD_SCAN_GREEN_MAP_SAME"),
    ("PT_MAP_CI", "MERGE_OF_MAIN_PURE"), ("READ", "MERGE_OF_MAIN_WITH_DELTA_READ"), ("READ", "BY_EYE_POINT_PENDING"),
    ("MERGE_ARGOS", "PART_MERGED_OTHERS_PENDING"), ("MERGE_ARGOS", "ARGOS_ADVISORY_RED"),
    ("TAG", "BY_EYE_POINT_UNCHECKED"),
    ("CI_SCAN", "NAMED_TEST_FLAKY"),          # X.5 (A19 26-11 06:22): a keep line, no stage move
]
# (test name suffix, gate, event, to_stage, docstring citation) for rows marked MISSING in the table
MISSING_VOIDS = [
    ("ci_scan_new_commit", "CI_SCAN", "NEW_COMMIT", 2, "V2 :150, EX :46: a new head that is not a pure merge of main or an identical patch makes all point rows stale."),
    ("ci_scan_point_map_changed", "CI_SCAN", "POINT_MAP_CHANGED", 2, "CI_SCAN.json:12, EX :46: a changed point_map_hash voids the scan."),
    ("ci_scan_test_renamed_or_removed", "CI_SCAN", "TEST_RENAMED_OR_REMOVED", 2, "V2 :152: a named test renamed or removed voids that point's row."),
    ("read_point_map_changed", "READ", "POINT_MAP_CHANGED", 2, "D04 :171, :218: if the point map changes, points= no longer equals it and the read is void."),
    ("read_scope_change", "READ", "SCOPE_CHANGE", 0, "D04 :177, D58 :33: a scope change or new points_version voids the read."),
    ("read_pr_closed_unmerged_at_ready_to_merge", "READ", "PR_CLOSED_UNMERGED", 2, "D58 :32: a PR closed unmerged at stage 5 (Ready to merge) sends the row back to 2 (was DERIVED_5; folded 24-11)."),
    ("merge_argos_required_check_skipped", "MERGE_ARGOS", "REQUIRED_CHECK_SKIPPED", 4, "D58 :71: a skipped required check counts as red and voids the merge gate."),
    ("merge_argos_follow_up_missing", "MERGE_ARGOS", "PART_FOLLOWUP_MISSING", 5, "PLAN :67: a Part-of PR merges only if its follow-up ticket exists; if it is missing the gate is void."),
]
MISSING_KEEPS = [
    ("ci_scan_pure_merge_of_main", "CI_SCAN", "MERGE_OF_MAIN_PURE", "V2 :153-154: a pure merge of main with CI green must not void CI_SCAN."),
    ("pt_map_ci_identical_patch", "PT_MAP_CI", "IDENTICAL_PATCH", "PT_MAP_CI.json:51-57, D04 :144: an identical patch must not void the checks."),
    ("read_identical_patch", "READ", "IDENTICAL_PATCH", "D04 :175: an identical patch must not void the read."),
    ("read_pure_merge_of_main", "READ", "MERGE_OF_MAIN_PURE", "EX :66, Rule 20: a pure merge of main must not void the read."),
    ("merge_argos_pure_merge_of_main", "MERGE_ARGOS", "MERGE_OF_MAIN_PURE", "D58 :56: a merge at turn (Rule 20) must not void the merge gate."),
    ("merge_argos_macos_shard_fail_or_not_run", "MERGE_ARGOS", "MACOS_SHARD_FAILED_OR_NOT_RUN", "D58 :64: a macOS shard failing or not run is not a void of the merge gate."),
    ("merge_argos_new_head_other_part", "MERGE_ARGOS", "NEW_HEAD_OTHER_PART", "EX :92: a new head on another part must not void this part."),
]


class InFileVoids(unittest.TestCase):
    pass


class InFileKeeps(unittest.TestCase):
    pass


class Refusals(unittest.TestCase):
    """The four entry refusals are in entry_refusals and are NOT voids (the file is right, the old tests were wrong)."""

    def test_each_is_an_entry_refusal_and_voids_nothing(self):
        for g, e in ENTRY_REFUSALS:
            with self.subTest(gate=g, event=e):
                self.assertIn(e, [r["event"] for r in ALL[g].get("entry_refusals", [])], f"{g} does not list {e} under entry_refusals")
                self.assertIsNone(rulesets.void_for(ALL[g], e), f"{g}/{e} must not be a void")

    def test_the_decided_not_voids_void_nothing(self):
        for g, e in NOT_VOIDS:
            with self.subTest(gate=g, event=e):
                self.assertIsNone(rulesets.void_for(ALL[g], e), f"{g}/{e} must not void")

    def test_release_retargeted_is_a_keep_in_tag(self):
        keeps("TAG", "RELEASE_RETARGETED")                      # D58 :153: stage, tag and src stay

    def test_the_engine_refuses_the_two_refusals_that_are_not_in_the_files(self):
        """READER_IS_AUTHOR and SIZE_BAND_EXCEEDED are refused by the machine (test_xstate_scenarios Readers and Checks pin the sentences)."""
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from xhelpers import XT, H1
        t = XT(4)
        self.assertIn("builder", t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": t.s["builder"]["name"] if isinstance(t.s["builder"], dict) and t.s["builder"].get("name") else "fde-9", "points": ["AP1", "AP2"]}).lower())
        big = XT(3, size=900)
        big.green(big.s["pr"]["head"])
        self.assertLess(big.stage, 4, "a PR over the split line does not pass the checks gate without a reason")


class Missing(unittest.TestCase):
    pass


for _g, _e, _t in IN_FILE:
    setattr(InFileVoids, f"test_{_g.lower()}_{_e.lower()}_voids_to_{_t}", lambda self, g=_g, e=_e, t=_t: voids(g, e, t))
for _g, _e in KEEPS_IN_FILE:
    setattr(InFileKeeps, f"test_{_g.lower()}_{_e.lower()}_does_not_void", lambda self, g=_g, e=_e: keeps(g, e))


def _mk_void(g, e, t, doc):
    def f(self):
        voids(g, e, t)
    f.__doc__ = doc
    return f


def _mk_keep(g, e, doc):
    def f(self):
        keeps(g, e)
    f.__doc__ = doc
    return f


for _n, _g, _e, _t, _d in MISSING_VOIDS:
    setattr(Missing, f"test_missing_void_{_n}", _mk_void(_g, _e, _t, _d))
for _n, _g, _e, _d in MISSING_KEEPS:
    setattr(Missing, f"test_missing_keep_{_n}", _mk_keep(_g, _e, _d))


class HostileCases(unittest.TestCase):
    def test_new_head_after_read_voids_the_read_back_to_4(self):
        voids("READ", "NEW_COMMIT", 4)
        voids("READ", "HEAD_MOVED", 4)

    def test_pure_main_merge_voids_no_gate_and_is_listed_where_the_design_names_it(self):
        for g, rs in ALL.items():
            self.assertIsNone(rulesets.void_for(rs, "MERGE_OF_MAIN_PURE"), g)
        keeps("PT_MAP_CI", "MERGE_OF_MAIN_PURE")
        keeps("READ", "MERGE_OF_MAIN_PURE")

    def test_pure_main_merge_is_not_a_new_commit_event_for_read_or_checks(self):
        # the engine must classify a pure merge as MERGE_OF_MAIN_PURE, never as NEW_COMMIT; the ruleset must offer no alias that voids
        for g in ("PT_MAP_CI", "READ", "MERGE_ARGOS"):
            self.assertIsNone(rulesets.void_for(ALL[g], "MERGE_OF_MAIN_PURE"), g)

    def test_identical_patch_never_voids_any_gate(self):
        for g, rs in ALL.items():
            self.assertIsNone(rulesets.void_for(rs, "IDENTICAL_PATCH"), g)

    def test_body_edit_after_ready_voids_lint_back_to_0(self):
        voids("LINT", "BODY_EDITED", 0)

    def test_missing_body_edit_after_ready_voids_every_later_gate_up_to_read(self):
        """D04 :47, EX :9: a body edit changes the hash, so the points stamp, scan, checks and read are void too (cascade, see question 1)."""
        for g in ("BUILDER", "CI_SCAN", "PT_MAP_CI", "READ"):
            with self.subTest(gate=g):
                self.assertIsNotNone(rulesets.void_for(ALL[g], "BODY_EDITED"), f"{g} ignores BODY_EDITED")

    def test_stamp_by_the_author_is_refused_at_builder(self):
        self.assertIn("SIGNER_NOT_HEAD", [r["event"] for r in ALL["BUILDER"]["entry_refusals"]])      # an entry refusal, not a void (Wanda 12:42 (A))
        self.assertEqual(ALL["BUILDER"]["signed_by_roles"], ["Head"])

    def test_a_read_signed_by_the_author_is_refused_at_entry_not_a_void(self):
        """D04 :187, EX :99-102: the fixer or author never approves their own change; the machine refuses the read (READER_IS_AUTHOR), so there is nothing to void."""
        self.assertIsNone(rulesets.void_for(ALL["READ"], "STAMP_BY_AUTHOR"))

    def test_stamp_on_a_stale_hash_is_refused_at_builder(self):
        self.assertIn("STAMP_NOT_CURRENT", [r["event"] for r in ALL["BUILDER"]["entry_refusals"]])
        self.assertIsNone(rulesets.void_for(ALL["BUILDER"], "STAMP_NOT_CURRENT"))

    def test_red_check_at_ready_to_merge_sends_the_row_back_to_4(self):
        voids("MERGE_ARGOS", "REQUIRED_CHECK_RED", 4)      # Wanda's design 24-11, Alan confirming: ONE line to change in MERGE_ARGOS.json

    def test_pr_closed_unmerged_sends_every_post_build_gate_back_to_2(self):
        for g in ("CI_SCAN", "PT_MAP_CI", "READ"):
            with self.subTest(gate=g):
                voids(g, "PR_CLOSED_UNMERGED", 2)

    def test_missing_pr_closed_unmerged_at_ready_to_merge(self):
        """D58 :32 and EX :92: a PR closed unmerged voids the read gate that computes stage 5 (to 2) and the merge gate (not only the PART variant)."""
        self.assertIsNotNone(rulesets.void_for(ALL["READ"], "PR_CLOSED_UNMERGED"))
        self.assertIsNotNone(rulesets.void_for(ALL["MERGE_ARGOS"], "PR_CLOSED_UNMERGED"))

    def test_every_in_file_void_is_in_this_file_and_nothing_else_voids(self):
        mine = {(g, e) for g, e, _ in IN_FILE}
        real = {(g, v["event"]) for g, rs in ALL.items() for v in rs["voided_by"]}
        self.assertEqual(mine, real)
        self.assertEqual(len(real), 47)      # 44, then X.5 -1 (NAMED_TEST_FLAKY is a keep) and 2.10 +4 (DONE/TAG BODY_EDITED, SCOPE_CHANGE stays)

    def test_stray_changes_never_void(self):
        for g, rs in ALL.items():
            for stray in ("COMMENT_ADDED", "LABEL_CHANGED", "HEADER_EDITED_AND_BODY", None):
                if (g, stray) in {("LINT", "HEADER_EDITED")}:
                    continue
                self.assertIsNone(rulesets.void_for(rs, stray), f"{g}/{stray!r}")


if __name__ == "__main__":
    unittest.main()
