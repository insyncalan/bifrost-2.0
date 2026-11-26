"""25-11, gaps of the mutation run on 4a2ae7b, group "check": one-place changes of countLoop, ofHead, check(), earlyFacts and redCheck (xstate/core.mjs) that no test noticed. Count: an event counts in the loop only when it is about the head of
the PR (a red or skipped check also by its first letters, seven or more, or in capitals; a read by its documented eight); a head before there is a PR is no reason not to count. Told: what CI said of a head that is not there yet is kept for that head, by
name and head, the last one told stands, and counts with its own cause when the head comes; a red of this head is no new run when the head comes back. Below: a required check red under its gate ends the gate's approval and the read (06:52, C4); a check
nobody requires ends nothing. NOT PINNED (not settled or a finding, see the report): a merge refusal by the first letters, which of two short reds stands, a head longer than 40 letters, a required red on a row held at 4 with its read."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, REQ, XE, XT  # noqa: E402

MERGE = {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40}
BAD = ("CHECK_RED", "CHECK_SKIPPED")


def ci(t, kind, head, name=REQ[0], **kw):
    return t.do("CI", {"kind": kind, "name": name, "head": head, **kw})


def pure(t, head):
    return t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9, "pure_merge_of_main": True})


def merge(t, head=H1):
    return t.refused("Head", dict(MERGE, head=head))


def counts(t, stage="3"):
    return t.s["loops"].get(stage, {}).get("attempts", {})


class Count(unittest.TestCase):
    """countLoop: which event is about the head."""

    def test_a_skipped_check_by_the_first_letters_counts_where_the_file_counts_skips(self):
        with tempfile.TemporaryDirectory() as d:
            for g, rs in copy.deepcopy(rulesets.load_all()).items():
                if g == "PT_MAP_CI":
                    rs["loop"]["counts"] = list(BAD)
                (Path(d) / f"{g}.json").write_text(json.dumps(rs))
            e = XEngine(d)
            self.addCleanup(e.close)
            for kind in BAD:
                for head in (H1, H1[:8], H1.upper()):
                    t = XT(3, engine=e)
                    ci(t, kind, head, cause="x")
                    self.assertEqual(counts(t), {"x": 1}, (kind, head))

    def test_a_red_of_another_whole_head_with_the_same_first_letters_is_not_counted(self):
        for head in (H1[:8] + "f" * 32, H1[:39] + "f", H2):
            t = XT(3)
            ci(t, "CHECK_RED", head, cause="x")
            self.assertEqual((counts(t), t.s["checks"][REQ[0]]["head"]), ({}, head), head)

    def test_a_head_named_before_there_is_a_pr_is_no_reason_not_to_count(self):
        t = XT(0)
        for n in (1, 2):
            self.assertIsNone(t.refused("FDE", {"kind": "REVIEW_CHANGES", "head": H1}))
            self.assertEqual(counts(t, "0"), {"_": n})
        self.assertEqual(t.s["loops"]["0"]["escalated"]["to"], "wanda")

    def test_a_merge_refused_on_the_head_counts_and_one_on_another_head_does_not(self):
        for extra, n in (({}, 1), ({"head": H1}, 1), ({"head": H2}, 0)):
            t = XT(6)
            t.do("Head", {"kind": "MERGE_REFUSED", **extra})
            self.assertEqual(counts(t, "5"), {"_": 1} if n else {}, extra)

    def test_a_head_of_less_than_seven_letters_told_as_it_is_counts(self):
        t = XT(3, head="abc12")
        ci(t, "CHECK_RED", "abc12", cause="x")
        self.assertEqual(counts(t), {"x": 1})


class OfHead(unittest.TestCase):
    """ofHead: the first letters of the head, whatever the letters' case."""

    HEAD = "c" * 20 + "1234567" + "d" * 13

    def test_the_first_letters_only(self):
        for said, mine in ((self.HEAD[:7], True), ("1234567", False), (self.HEAD[20:], False), (self.HEAD[-8:], False), (self.HEAD[1:], False)):
            for kind in BAD:
                t = XT(6, head=self.HEAD)
                ci(t, kind, said, cause="x")
                self.assertEqual(merge(t, self.HEAD) is not None, mine, (said, kind))

    def test_a_head_that_is_held_in_capitals(self):
        for said in ("A" * 40, "a" * 40, "a" * 8, "A" * 8):
            t = XT(3, head="A" * 40)
            ci(t, "CHECK_RED", said, cause="x")
            self.assertEqual(counts(t), {"x": 1}, said)

    def test_a_row_whose_head_an_old_log_left_as_no_text_takes_the_red(self):
        for head in (12345678, ["a"] * 8, {"length": 9}):
            t = XT(2)
            t._st = XE.decide(t._st, "CI", {"kind": "PR_OPENED", "pr": 2100, "head": head, "size": 9}, t.ts + 60, fold=True)
            self.assertEqual((t.s["pr"]["head"], t.s["flags"].get("unread")), (head, None))
            self.assertIsNone(t.refused("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": H1}), head)
            self.assertEqual(t.s["checks"][REQ[0]], {"head": H1, "result": "red"})


class Told(unittest.TestCase):
    """check() and earlyFacts: what is told of a head before the row is on it."""

    def test_the_last_told_of_the_whole_head_stands(self):
        for told, ok in ((("RED", "GREEN"), True), (("SKIPPED", "GREEN"), True), (("GREEN", "RED"), False), (("RED", "GREEN", "RED"), False)):
            t = L(6)
            for k in told:
                self.assertIsNone(t.do("CI", {"kind": f"CHECK_{k}", "name": REQ[0], "head": H2, "cause": "x"}))
            self.assertIsNone(t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9, "pure_merge_of_main": True}))
            self.assertEqual(t.do("Head", dict(MERGE, head=H2)) is None, ok, told)
            self.assertTrue(t.rebuilt_equal())

    def test_a_second_red_replaces_the_first_by_the_first_letters_as_by_the_whole_head(self):
        for head in (H2, H2[:8]):
            for kinds, want in ((("CHECK_RED", "CHECK_RED"), {"y": 1}), (("CHECK_SKIPPED", "CHECK_RED"), {"y": 1}), (("CHECK_RED", "CHECK_SKIPPED"), {})):
                t = XT(3)
                for kind, cause in zip(kinds, "xy"):
                    ci(t, kind, head, cause=cause)
                pure(t, H2)
                self.assertEqual((t.stage, counts(t), t.s["early_checks"][REQ[0]][H2]["result"]), (3, want, "red" if want else "skipped"), (head, kinds))

    def test_a_red_told_early_counts_once_with_its_own_cause(self):
        for head in (H2, H2[:8]):
            for told, want in (({"cause": "why"}, {"why": 1}), ({}, {REQ[0]: 1})):
                t = XT(3)
                ci(t, "CHECK_RED", head, **told)
                self.assertEqual(counts(t), {})
                pure(t, H2)
                self.assertEqual((t.stage, counts(t)), (3, want), head)

    def test_a_red_of_this_head_is_no_new_run_when_the_head_comes_back(self):
        t = XT(3)
        ci(t, "CHECK_RED", H1, cause="x")
        self.assertEqual(counts(t), {"x": 1})
        for head in (H2, H1, H2, H1):
            pure(t, head)
            self.assertEqual((t.stage, counts(t)), (3, {"x": 1}), head)

    def test_a_red_of_another_head_is_not_this_one_s_and_is_kept_for_its_own(self):
        for red in (H3, H3[:8]):
            for first in (None, "CHECK_GREEN", "CHECK_RED"):                                          # of the head that comes first
                t = XT(6)
                ci(t, "CHECK_RED", red, cause="x")
                if first:
                    ci(t, first, H2, cause="y")
                pure(t, H2)
                u = copy.copy(t)
                self.assertEqual(merge(u, H2) is None, first != "CHECK_RED", (red, first))
                pure(t, H3)
                self.assertIsNotNone(merge(t, H3), (red, first))

    def test_a_short_red_told_after_the_whole_head_stands(self):
        t = XT(6)
        ci(t, "CHECK_GREEN", H2)
        ci(t, "CHECK_RED", H2[:8], cause="x")
        pure(t, H2)
        self.assertIsNotNone(merge(t, H2))
        for kind, want in (("CHECK_RED", {"y": 1}), ("CHECK_SKIPPED", {})):                        # after the whole head's own red too: the later one, its cause
            t = XT(3)
            ci(t, "CHECK_RED", H2, cause="x")
            ci(t, kind, H2[:8], cause="y")
            pure(t, H2)
            self.assertEqual(counts(t), want, kind)

    def test_two_short_reds_give_the_live_row_what_the_stored_row_gives(self):
        for kinds in (BAD, BAD[::-1], ("CHECK_RED", "CHECK_RED")):
            for heads in ((H2[:12], H2[:8]), (H2[:8], H2[:12])):
                t = XT(3)
                for kind, head, cause in zip(kinds, heads, "xy"):
                    ci(t, kind, head, cause=cause)
                u = copy.copy(t)
                u._st = json.loads(json.dumps(t._st, sort_keys=True))                                # the store sorts its keys
                for x in (t, u):
                    pure(x, H2)
                self.assertEqual(json.dumps(t._st, sort_keys=True), json.dumps(u._st, sort_keys=True), (kinds, heads))


class Below(unittest.TestCase):
    """redCheck: a check that is red while the row stands below its gate."""

    def at2(self):
        t = XT(6)
        t.do("CI", {"kind": "TEST_RENAMED_OR_REMOVED", "test": "t1"})
        self.assertEqual((t.stage, bool(t.s["pt_ok"]), t.s["read"]["verdict"]), (2, True, "APPROVE"))
        return t

    def at1(self):
        t = XT(6)
        t.do("Head", {"kind": "BUILDER_RELEASED"})
        self.assertEqual((t.stage, bool(t.s["pt_ok"]), t.s["read"]["verdict"]), (1, True, "APPROVE"))
        return t

    def up(self, t):
        t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": t.s["body_hash"]}) if t.stage == 1 else t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H1})

    def test_a_required_red_ends_the_gate_s_approval_and_the_read(self):
        for at in (self.at1, self.at2):
            for kind in BAD:
                for name in REQ:
                    t = at()
                    ci(t, kind, H1, name)
                    self.up(t)
                    self.assertEqual((t.stage, t.s["pt_ok"], t.s["read"]), (3, None, None), (kind, name))
                    self.assertIsNotNone(t.refused("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)}))
                    ci(t, "CHECK_GREEN", H1, name)
                    self.assertEqual((t.stage, t.s["blocked_by"]), (4, "no read yet"))

    def test_a_check_that_nobody_requires_ends_nothing(self):
        for at in (self.at1, self.at2):
            for kind in BAD:
                t = at()
                ci(t, kind, H1, "a check of nobody")
                self.up(t)
                self.assertEqual((t.stage, t.s["blocked_by"], bool(t.s["pt_ok"])), (5, None, True), kind)
                self.assertIsNone(merge(t))

    def test_a_red_scan_ends_the_read_and_not_the_gate_before_it(self):
        for at in (self.at1, self.at2):
            for kind in BAD:
                t = at()
                ci(t, kind, H1, "Scan")
                self.up(t)
                self.assertEqual((t.stage, bool(t.s["pt_ok"]), t.s["read"]), (4, True, None), kind)

    def test_a_red_scan_on_a_row_held_at_in_reads_ends_the_read(self):
        for kind in BAD:
            t = XT(6)
            for head in ("b" * 40, H1):                                                               # back from Ready to merge by two pushes (R3, ALAN 25-11 12:47): held at 4 until the Head resolves it, the read is there
                t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9})
                t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
                for name in (*REQ, "Scan"):
                    t.do("CI", {"kind": "CHECK_GREEN", "name": name, "head": head})
                t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)})
                t.do("CI", {"kind": "MERGE_STATE", "state": "clean"})
            self.assertEqual((t.stage, t.s["read"]["verdict"]), (4, "APPROVE"))
            ci(t, kind, H1, "Scan")
            ci(t, "CHECK_GREEN", H1, "Scan")
            t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "r"})
            self.assertEqual((t.stage, t.s["read"]), (4, None), kind)
            self.assertIsNotNone(merge(t))
            t.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r9", "points": list(POINTS)})
            self.assertIsNone(merge(t))


if __name__ == "__main__":
    unittest.main()
