"""live_gates decides by ENGINE stage and the row's stage_numbering (row 1878): numbering 1 (field absent or 1) behaves exactly as before (table over every stage value and sub_state), a numbering 2 Merged (5) or Released (6) row is NOT a row with an open PR, a numbering that is not 1 or 2 is not checked."""
import itertools
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import live_gates as lg  # noqa: E402

NC = "not checked"
HEAD = "a" * 40
NOW = 2100000000
STAGE_VALUES = [-1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, None, True, False, "4", 4.0, [], {}]
SUBS = [None, "qa", "ready_to_merge", "rework", "x"]


def row(**kw):
    return dict(dict(row=1, stage=4, pr=12, owner="Owner-x"), **kw)


def facts():
    return dict(pr=12, head_sha=HEAD, merge_state="CLEAN", pr_author="Builder",
                checks=dict(runs=[["Tests passed", "success", 5], ["Scan", "success", 5], ["bifrost-point-map", "success", 5]], statuses=[["argos", "success", 5]]),
                reads=[])


def old_rule_open(r):
    """the rule as it stood before row 1878 (frozen copy): the raw stage is in (2, 3, 4, 5, 6) and not a bool"""
    return isinstance(r, dict) and r.get("stage") in (2, 3, 4, 5, 6) and not isinstance(r.get("stage"), bool)


class Numbering1Unchanged(unittest.TestCase):
    def test_table_every_old_stage_value_and_sub_state_decides_as_before(self):
        n = 0
        for numbering, st, sub in itertools.product(("absent", 1), STAGE_VALUES, SUBS):
            r = row(stage=st)
            if numbering != "absent":
                r["stage_numbering"] = numbering
            if sub is not None:
                r["sub_state"] = sub
            want = old_rule_open(r)
            n += 1
            self.assertEqual(lg.open_stage(r) is not None, want, (numbering, st, sub))
            self.assertEqual(bool(lg.open_gates(r, facts(), NOW)), want, (numbering, st, sub))
            note = lg.live_gates_patch(r, facts(), NOW)[1]
            self.assertEqual(bool(note and note[0].startswith("REFUSED: the row's stage is")), not want, (numbering, st, sub, note))
            if want:      # the stage that decides the read gate is the raw stage, as before
                self.assertEqual(lg.open_stage(r), st)
                self.assertEqual(lg.open_gates(r, facts(), NOW)["gates"]["read"], "wait" if st in (3, 4) else NC, (st, sub))
        self.assertEqual(n, 2 * len(STAGE_VALUES) * len(SUBS))

    def test_old_refusal_text_is_the_same_words(self):
        self.assertEqual(lg.live_gates_patch(row(stage=7), facts(), NOW)[1], ["REFUSED: the row's stage is 7, live gates are for stages 2 to 6"])
        self.assertEqual(lg.live_gates_patch(row(stage=7, stage_numbering=1), facts(), NOW)[1], ["REFUSED: the row's stage is 7, live gates are for stages 2 to 6"])

    def test_non_rows_are_still_no_row(self):
        for r in (None, "x", [], 5):
            self.assertEqual(lg.open_gates(r, facts(), NOW), {})


class Numbering2ByEngineStage(unittest.TestCase):
    def test_merged_and_released_are_not_an_open_pr(self):
        for st in (5, 6):
            r = row(stage=st, stage_numbering=2)
            self.assertIsNone(lg.open_stage(r), st)
            self.assertEqual(lg.open_gates(r, facts(), NOW), {}, st)
            self.assertEqual(lg.live_gates_patch(r, facts(), NOW), (None, ["REFUSED: the row's stage is %d under stage_numbering 2, live gates are for the engine stages 2 to 4" % st]))
            self.assertTrue(lg.live_gates_patch(row(stage=st), facts(), NOW)[0] is not None, "the same raw number under numbering 1 is a row with an open PR (Reads passed / Merge ready)")

    def test_engine_stages_2_3_4_are_open_and_the_read_gate_waits_at_3_and_4(self):
        for st, want in ((2, NC), (3, "wait"), (4, "wait")):
            r = row(stage=st, stage_numbering=2)
            self.assertEqual(lg.open_stage(r), st)
            o = lg.open_gates(r, facts(), NOW)
            self.assertEqual(o["gates"]["read"], want, st)
            self.assertEqual(o["gates"]["ci"], "pass")
            rec, notes = lg.live_gates_patch(r, facts(), NOW)
            self.assertEqual(notes, [])
            self.assertEqual(rec["pr"], 12)
        for sub in ("qa", "ready_to_merge", "rework"):
            self.assertEqual(lg.open_stage(row(stage=4 if sub != "qa" else 3, stage_numbering=2, sub_state=sub)), 4 if sub != "qa" else 3)

    def test_the_same_raw_number_means_a_different_row_by_numbering(self):
        # raw 5: Reads passed (open PR, numbering 1) versus Merged (no open PR, numbering 2); raw 6 likewise
        for st in (5, 6):
            self.assertIsNotNone(lg.open_stage(row(stage=st)))
            self.assertIsNone(lg.open_stage(row(stage=st, stage_numbering=2)))
        # raw 7 and 8 under numbering 2 are outside 0..6 and never open
        for st in (7, 8):
            self.assertIsNone(lg.open_stage(row(stage=st, stage_numbering=2)))
        # a pair outside the rules under numbering 2 is not open (not guessed)
        self.assertIsNone(lg.open_stage(row(stage=3, stage_numbering=2, sub_state="rework")))
        self.assertIsNone(lg.open_stage(row(stage=2, stage_numbering=2, sub_state="qa")))


class UnknownNumbering(unittest.TestCase):
    def test_not_1_or_2_is_not_checked_never_open(self):
        for bad in (3, 0, -1, "2", "1", None, True, False, 2.0, [], {}, 99):
            r = row(stage=4, stage_numbering=bad)
            self.assertIsNone(lg.open_stage(r), bad)
            self.assertEqual(lg.open_gates(r, facts(), NOW), {}, bad)
            self.assertEqual(lg.live_gates_patch(r, facts(), NOW), (None, ["NOT CHECKED: stage_numbering %r is not 1 or 2" % (bad,)]), bad)


if __name__ == "__main__":
    unittest.main()
