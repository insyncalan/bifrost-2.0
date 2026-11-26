"""Parts named by their PR, and evidence that must not come back (25-11, Lang's hostile pack B; triage F1 F2 F6 F7 n31b n26). INV = docs/bifrost-invalidation-rule-example-23-11.md."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

MAP = {p: "Covered" for p in POINTS}
HEADS = {2100: H1, 2200: H2, 2300: H3}
EVIDENCE = ("map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "pr")


def give(t, head, read=True):
    t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
    t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
    t.green(head)
    if read:
        t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
    t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": head})
    t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
    return t


def merge(t, head):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40})


def opened(t, pr):
    t.do("CI", {"kind": "PR_OPENED", "pr": pr, "head": HEADS[pr], "size": 40})
    return t


def parts(y=2, merged=(2100,), open_=None):
    """A row of y parts with these merged, and (open_) one more open with all of its evidence."""
    t = XT(2)
    t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": y, "follow_up_id": "T-next"})
    for pr in merged:
        assert merge(give(opened(t, pr), HEADS[pr]), HEADS[pr]) is None
    if open_:
        give(opened(t, open_), HEADS[open_])
    return t


def shown(t):
    return [p["pr"] for p in t.s["parts"]["merged"]]


def evidence(t):
    return json.dumps({k: t.s[k] for k in EVIDENCE}, sort_keys=True)


def fold(t, by, ev):
    """One event of an old log, replayed on today's rules."""
    t.ts += 60
    t._st = t.E.decide(t._st, by, ev, t.ts, fold=True)
    return t.s


class ANamedPart(unittest.TestCase):
    """INV:93, :96: a part's revert or drift takes out that part and no other; another part's approval is not touched (DR3)."""

    def test_f1_a_revert_names_the_first_of_two_merged_parts(self):
        t = parts(2, (2100, 2200))
        before = evidence(t)
        self.assertEqual(t.stage, 6)
        t.do("CI", {"kind": "PR_REVERTED", "pr": 2100})
        self.assertEqual((shown(t), t.stage, t.s["merged"]["pr"]), ([2200], 5, 2200))
        self.assertEqual(evidence(t), before)                                            # part 2 is merged and stays as it was
        self.assertIn("PARTIAL 1 of 2", t.s["blocked_by"])
        self.assertIsNone(merge(give(opened(t, 2300), H3), H3))
        self.assertEqual((shown(t), t.stage), ([2200, 2300], 6))

    def test_f1_the_done_check_and_the_tag_of_the_whole_row_end_with_it(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            t = parts(2, (2100, 2200))
            # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
            t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H2[:8], "acceptance_verified_sha": H2})
            t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
            self.assertEqual(t.stage, 7)
            t.do("CI", {"kind": kind, "pr": 2100})
            self.assertEqual((t.stage, t.s["done"], t.s["tag"]), (5, None, None), kind)

    def test_f1_f2_the_open_part_keeps_its_pr_and_its_evidence(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for named in ({"pr": 2100}, {}):                                              # with no pr: the last merged one, part 1
                t = parts(2, (2100,), 2200)
                before = evidence(t)
                t.do("CI", dict({"kind": kind}, **named))
                self.assertEqual((shown(t), evidence(t), t.s["merged"]), ([], before, None), (kind, named))
                self.assertEqual((t.stage, t.s["blocked_by"]), (5, None))
                self.assertIsNone(merge(t, H2))
                self.assertEqual((shown(t), t.stage), ([2200], 5))

    def test_f1_one_after_the_other(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            t = parts(3, (2100, 2200))
            t.do("CI", {"kind": kind, "pr": 2200})
            self.assertEqual(shown(t), [2100])
            t.do("CI", {"kind": kind, "pr": 2100})
            self.assertEqual((shown(t), t.s["merged"]), ([], None))
            t = parts(3, (2100, 2200))
            t.do("CI", {"kind": kind, "pr": 2100})
            t.do("CI", {"kind": kind, "pr": 2200})
            self.assertEqual((shown(t), t.s["merged"], t.s["read"], t.s["merge_state"]), ([], None, None, None))

    def test_f1_f2_the_same_one_told_twice_takes_out_no_other(self):
        for kind in ("PR_REVERTED", "DRIFT_DETECTED"):
            for named in ({"pr": 2200}, {}):
                t = parts(3, (2100, 2200))
                t.do("CI", dict({"kind": kind}, **named))
                self.assertIn("nothing is merged", t.refused("CI", dict({"kind": kind}, **named)))
                self.assertEqual(shown(t), [2100])

    def test_f2_drift_of_an_earlier_part_at_2_of_2(self):
        t = parts(2, (2100, 2200))
        before = evidence(t)
        t.do("CI", {"kind": "DRIFT_DETECTED", "pr": "2100"})                              # written as text, as PR_REVERTED takes it
        self.assertEqual((shown(t), t.stage, t.s["merged"]["pr"], evidence(t)), ([2200], 5, 2200, before))

    def test_f2_drift_that_names_the_open_part_takes_out_no_merged_one(self):
        t = parts(2, (2100,), 2200)
        before = evidence(t)
        t.do("CI", {"kind": "DRIFT_DETECTED", "pr": 2200})
        self.assertEqual((shown(t), evidence(t)), ([2100], before))

    def test_control_the_last_merged_part_itself(self):
        for named in ({"pr": 2200}, {}):
            t = parts(2, (2100, 2200))
            t.do("CI", dict({"kind": "PR_REVERTED"}, **named))
            self.assertEqual((shown(t), t.s["pr"]["state"], t.s["read"], t.s["merge_state"], t.s["merged"], t.stage), ([2100], "open", None, None, None, 5))
            t = parts(2, (2100, 2200))
            t.do("CI", dict({"kind": "DRIFT_DETECTED"}, **named))
            self.assertEqual((shown(t), t.s["pr"]["state"], t.s["ci_scan"], t.s["checks"], t.s["merged"], t.stage), ([2100], "closed", None, {}, None, 5))

    def test_control_a_row_with_no_parts_whose_pr_is_named(self):
        for kind, stage in (("PR_REVERTED", 4), ("DRIFT_DETECTED", 2)):
            t = XT(7)
            t.do("CI", {"kind": kind, "pr": 2100})
            self.assertEqual((t.s["merged"], t.s["read"], t.stage), (None, None, stage))

    def test_control_a_revert_of_a_pr_that_is_no_part(self):
        t = parts(2, (2100,), 2200)
        before = evidence(t)
        t.do("CI", {"kind": "PR_REVERTED", "pr": 999})
        t.do("CI", {"kind": "PR_REVERTED", "pr": 2200})
        self.assertEqual((shown(t), evidence(t)), ([2100], before))


class ChangesNamesItsPoints(unittest.TestCase):
    """gates-stages-0-4:180: the row stays at 4 with the points that fail named."""

    def test_f6_the_points_are_kept_and_are_no_read(self):
        for points in (["AP2"], ["AP2", "AP1"]):                                          # all of the map too
            t = XT(4)
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2", "points": points})
            self.assertEqual((t.s["read"]["points"], t.s["read"]["verdict"], t.stage), (sorted(points), "CHANGES", 4))
            t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertEqual(t.stage, 4)
            t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
            self.assertEqual((t.s["read"]["points"], t.stage), (sorted(points), 4))
            self.assertIsNotNone(merge(t, H2))

    def test_f6_on_the_open_part_of_a_partial_row(self):
        t = parts(2, (2100,), 2200)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H2, "actor": "reader-2", "points": ["AP2", "AP1"]})
        self.assertEqual((t.s["read"]["points"], t.s["read"]["verdict"]), (["AP1", "AP2"], "CHANGES"))
        self.assertIsNotNone(merge(t, H2))

    def test_control_no_points_named(self):
        t = XT(4)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2"})
        self.assertEqual((t.s["read"]["points"], t.s["read"]["verdict"]), ([], "CHANGES"))


class AHeadThatComesBack(unittest.TestCase):
    """INV:13 (the thing approved changed: the approval is void), INV:55, :56 (the exact head)."""

    def back(self, t):
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 40})
        self.assertEqual((t.s["read"], t.s["ci_scan"], t.s["checks"], t.s["pt_ok"]), (None, None, {}, None))
        t.do("CI", {"kind": "NEW_COMMIT", "head": H1, "size": 40})
        return t

    def test_f7_pushed_away_while_the_builder_is_released(self):
        for kw in ({}, {"parts": (1, 2)}):
            t = XT().reach(6, size=40, **kw)
            t.do("Head", {"kind": "BUILDER_RELEASED"})
            self.back(t)
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
            self.assertEqual((t.stage, "ci_scan" in t.s["blocked_by"]), (2, True))
            t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertIsNotNone(merge(t, H1))
            t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})                             # the scan alone: the checks are not latched (pt_ok), the row waits at 3
            self.assertEqual((t.stage, "missing" in t.s["blocked_by"]), (3, True))
            give(t, H1)
            self.assertIsNone(merge(t, H1))

    def test_f7_pushed_away_at_2_before_the_scan(self):
        t = XT(3)
        t.do("CI", {"kind": "CHECK_GREEN", "name": REQ[0], "head": H1})
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t"})                      # the scan is void, the row is at 2; the checks are above
        self.assertEqual(t.stage, 2)
        t.green(H1)
        self.back(t)
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})
        self.assertEqual(t.stage, 3)

    def test_control_evidence_of_the_new_head_that_came_first_stays(self):
        t = XT(2)
        t.do("CI", {"kind": "PR_OPENED", "pr": 2100, "head": H1, "size": 40})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 40})
        self.assertEqual((t.s["ci_scan"], {c["head"] for c in t.s["checks"].values()}, len(t.s["checks"])), ({"head": H2}, {H2}, len(REQ)))

    def test_control_a_pure_merge_of_main_below_the_gate_carries_it(self):
        t = XT().reach(6, size=40)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "pure_merge_of_main": True})
        self.assertEqual((t.s["ci_scan"]["head"], {c["head"] for c in t.s["checks"].values()}, t.s["read"]["head8"], t.s["pt_ok"]["head"]), (H2, {H2}, H2[:8], H2))


class TheReaderBecomesTheBuilder(unittest.TestCase):
    """INV:61: a read on the head, by a reader who is not the builder."""

    def test_n31b_their_read_does_not_count_any_more(self):
        for released in (True, False):
            t = XT().reach(6, size=40)
            if released:
                t.do("Head", {"kind": "BUILDER_RELEASED"})
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "reader-1", "points_hash": t.s["body_hash"]})
            self.assertEqual((t.stage, t.s["blocked_by"], t.s["read"]), (4, "no read yet", None))
            self.assertIsNotNone(merge(t, H1))
            t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]})
            self.assertEqual(t.stage, 4)                                                  # a void does not come back
            self.assertIsNotNone(merge(t, H1))
            t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-2", "points": list(POINTS)})
            self.assertIsNone(merge(t, H1))

    def test_n31b_the_open_part_of_a_partial_row(self):
        t = parts(2, (2100,), 2200)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "reader-1", "points_hash": t.s["body_hash"]})
        self.assertIsNone(t.s["read"])
        self.assertIsNotNone(merge(t, H2))

    def test_control_another_builder_a_changes_read_and_a_merged_row(self):
        t = XT().reach(6, size=40)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-8", "points_hash": t.s["body_hash"]})
        self.assertEqual((t.stage, t.s["read"]["actor"]), (5, "reader-1"))
        t = XT(4)
        t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2", "points": ["AP2"]})
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "reader-2", "points_hash": t.s["body_hash"]})
        self.assertEqual((t.stage, t.s["read"]["points"]), (4, ["AP2"]))                  # it never counted; the points that fail stay named
        t = XT(7)
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "reader-1", "points_hash": t.s["body_hash"]})
        self.assertEqual((t.stage, t.s["read"]["actor"]), (6, "reader-1"))                # what was merged was read before


TEXT = "follow-up ticket missing for part x of y"


class TheFollowUpIsMissing(unittest.TestCase):
    """MERGE_ARGOS.json PART_FOLLOWUP_MISSING; build-plan-24-11:73 (2.11): a Part-of PR merges only if its follow-up ticket exists."""

    def missing(self, t):
        t.do("CI", {"kind": "PART_FOLLOWUP_MISSING"})
        return t

    def test_n26_the_merge_is_refused_until_it_is_set_again(self):
        for t, head, n in ((parts(2, (), 2100), H1, 1), (parts(3, (2100,), 2200), H2, 2)):
            self.missing(t)
            self.assertEqual((t.stage, t.s["blocked_by"]), (5, TEXT))
            self.assertEqual(merge(t, head), f"merge refused: {TEXT}")
            t.do("Head", {"kind": "PARTS_SET", "x": n, "y": t.s["parts"]["y"], "follow_up_id": "T-new"})
            self.assertIsNone(t.s["last_void"])
            self.assertNotIn("follow-up", t.s["blocked_by"] or "")
            self.assertIsNone(merge(t, head))
            self.assertEqual(len(shown(t)), n)

    def test_n26_another_void_does_not_hide_it(self):
        t = self.missing(parts(2, (), 2100))
        t.do("CI", {"kind": "CHECK_RED", "name": "Scan", "head": H1})
        t.do("CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1})
        t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "reader-1", "points": list(POINTS)})
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, "merge state is unknown, not clean"))      # the part's own gap is said first
        t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, TEXT))
        self.assertEqual(merge(t, H1), f"merge refused: {TEXT}")

    def test_n26_said_below_the_gate(self):
        t = XT().reach(3, parts=(1, 2))
        self.missing(t)
        give(t, H1)
        self.assertEqual((t.stage, t.s["blocked_by"]), (5, TEXT))
        self.assertIsNotNone(merge(t, H1))

    def test_n26_the_words_are_the_files(self):
        t = self.missing(parts(2, (), 2100))
        self.assertEqual(t.s["parts"]["follow_up_missing"], TEXT)

    def test_control_a_whole_row_waits_for_no_follow_up(self):
        t = XT().reach(6)
        self.missing(t)
        self.assertEqual(t.s["last_void"]["event"], "PART_FOLLOWUP_MISSING")
        self.assertEqual(merge(t, H1), None)
        t = XT().reach(6, parts=(1, 1))
        self.missing(t)
        self.assertEqual(merge(t, H1), None)

    def test_control_the_missing_evidence_of_the_part_is_said_first(self):
        t = self.missing(parts(2, (), 2100))
        t.do("CI", {"kind": "MERGE_STATE", "state": "dirty"})
        self.assertIn("merge needs stage 5", merge(t, H1))

    def test_control_a_released_row_says_nothing_of_it(self):
        t = parts(2, (2100, 2200))
        self.missing(t)
        # moved with 2.8 door rule (Wanda 26-11 07:37): was DONE_CHECK with no acceptance_verified_sha
        t.do("Product Manager", {"kind": "DONE_CHECK", "head8": H2[:8], "acceptance_verified_sha": H2})
        t.do("CI", {"kind": "TAG_OBSERVED", "name": "v1.3.9"})
        t.do("Head", {"kind": "TAG_CHECK", "passed": True})
        self.assertEqual((t.stage, t.s["blocked_by"]), (7, None))

    def test_control_setting_the_parts_again_hides_no_other_void(self):
        t = parts(2, (), 2100)
        t.do("CI", {"kind": "CHECK_RED", "name": "Scan", "head": H1})
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "T-new"})
        self.assertEqual((t.s["last_void"]["event"], t.s["blocked_by"]), ("REQUIRED_CHECK_RED", "required check red: Scan"))

    def test_a_replay_takes_an_old_merge(self):
        t = self.missing(parts(2, (), 2100))
        fold(t, "Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        self.assertEqual(shown(t), [2100])

    def test_the_signers_are_as_they_were(self):
        self.assertEqual(sorted(XE.signers["PART_FOLLOWUP_MISSING"]), ["CI", "FDE", "Head", "Human", "Product Manager"])


if __name__ == "__main__":
    unittest.main()
