"""kv_pickup_plan: the pick-up plan on plain dicts (rows, queue, check results). No store of any kind."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import kv_pickup_plan as kp  # noqa: E402
from bifrost.pickup import reentry_queue  # noqa: E402

PASS = {"result": "pass", "reason": None, "failing": []}
FAIL = {"result": "fail", "reason": "blocked", "failing": [{"check": "five_hash", "why": "changed since Ready"}]}


def row(stage, **kw):
    return dict({"stage": stage, "stage_numbering": 2, "ready_hash": "h"}, **kw)


class Plan(unittest.TestCase):
    def test_file_clash_with_an_open_pr_skips_the_row_with_its_reason_and_the_next_is_taken(self):
        clash = {"result": "fail", "reason": "clash", "failing": [{"check": "file_clash", "why": "same files as: 1189 PR #2679 (b.py)"}]}
        rows = {"1582": row(1), "1600": row(1), "1189": row(1)}
        out = kp.plan(rows, ["1582", "1600"], {"1582": clash, "1600": PASS}, queue=["1582", "1600"])
        self.assertEqual(out["picked"], ["1600"])
        self.assertEqual([x["ticket"] for x in out["skipped"]], ["1582"])
        for s in ("file_clash", "1189", "#2679", "b.py"):
            self.assertIn(s, out["skipped"][0]["reason"])

    def test_failed_row_is_skipped_and_the_passing_rows_are_picked(self):
        rows = {"1": row(1), "2": row(1), "3": row(1)}
        got = kp.plan(rows, ["1", "2", "3"], {"1": FAIL, "2": PASS, "3": PASS}, queue=["1", "2", "3"])
        self.assertEqual(got["picked"], ["2", "3"])
        self.assertEqual([s["ticket"] for s in got["skipped"]], ["1"])
        self.assertIn("five_hash", got["skipped"][0]["reason"])

    def test_not_checked_row_is_skipped_and_never_blocks(self):
        rows = {"1": row(1), "2": row(1), "3": row(1)}
        got = kp.plan(rows, ["1", "2", "3"], {"2": PASS, "3": PASS}, queue=["1", "2", "3"])      # no check result for row 1
        self.assertEqual(got["picked"], ["2", "3"])
        self.assertIn("not checked", got["skipped"][0]["reason"])

    def test_missing_row_is_skipped_and_the_rest_go_on(self):
        got = kp.plan({"2": row(1)}, ["1", "2"], {"2": PASS})
        self.assertEqual(got["picked"], ["2"])
        self.assertIn("no row in the KV", got["skipped"][0]["reason"])

    def test_stage_by_name(self):
        for stage, sub, want in ((0, None, 0), (1, None, 1), (2, None, 2), (5, None, 5), (6, None, 6), (3, "qa", 3), (4, None, 4)):
            r = {"stage": stage, "stage_numbering": 2}
            if sub:
                r["sub_state"] = sub
            self.assertEqual(kp.row_stage(r)[0], want, (stage, sub))
        self.assertTrue(kp.row_stage({"stage": 4, "stage_numbering": 2})[1])       # provisional
        self.assertFalse(kp.row_stage({"stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge"})[1])
        self.assertIsNone(kp.row_stage({"stage": 5, "stage_numbering": 2, "sub_state": "qa"})[0])      # outside the rules
        s = kp.plan_row("1", {"stage": 5, "stage_numbering": 2}, PASS)
        self.assertEqual((s["action"], s["stage"]), ("skip", 5))
        self.assertIn("not 1", s["reason"])

    def test_ready_hash_missing_is_not_checked_for_that_row_only(self):
        rows = {"1": {"stage": 1, "stage_numbering": 2}, "2": row(1)}
        got = kp.plan(rows, ["1", "2"], {"1": FAIL, "2": PASS})
        by = {r["ticket"]: r for r in got["rows"]}
        self.assertEqual(by["1"]["not_checked"], ["NOT CHECKED: the KV row has no ready_hash"])
        self.assertNotIn("not_checked", by["2"])
        self.assertEqual(got["picked"], ["2"])

    def test_an_explicit_ready_hash_override_is_not_a_missing_field(self):
        got = kp.plan({"1": {"stage": 1, "stage_numbering": 2}}, ["1"], {"1": PASS}, overrides={"1": "x"})
        self.assertNotIn("not_checked", got["rows"][0])

    def test_hash_state(self):
        self.assertEqual(kp.hash_state(row(1), None, "h"), "match")
        self.assertEqual(kp.hash_state(row(1), None, "g"), "mismatch")
        self.assertEqual(kp.hash_state(row(1), "g", "g"), "match")      # the override wins
        self.assertTrue(kp.hash_state({"stage": 1, "stage_numbering": 2}, None, "h").startswith("not checked"))
        self.assertTrue(kp.hash_state(row(1), None, None).startswith("not checked"))

    def test_entry_head_is_used_for_the_stage_2_resume(self):
        rows = {"1": {"stage": 2, "stage_numbering": 2, "entry_head": "a" * 40}, "2": {"stage": 2, "stage_numbering": 2}}
        got = kp.plan(rows, ["1", "2"], {})
        by = {r["ticket"]: r for r in got["rows"]}
        self.assertEqual((by["1"]["action"], by["1"]["head"]), ("resume", "a" * 40))
        self.assertEqual(by["2"]["action"], "skip")
        self.assertIn("NOT CHECKED: the KV row has no entry_head", by["2"]["reason"])
        self.assertEqual(got["resumed"], ["1"])

    def test_queue_order_and_top_without_the_planned_tickets(self):
        self.assertEqual(kp.order(["5", "3", "9", "4"], ["3", "4", "5"]), ["3", "4", "5", "9"])
        rows = {"1": row(1), "2": row(1), "3": row(2)}
        self.assertEqual(kp.queue_top(rows, ["3", "1", "2"]), "1")      # 3 is in stage 2
        self.assertEqual(kp.queue_top(rows, ["3", "1", "2"], passed=("1",)), "2")      # row 1 was planned: it does not hold the top
        self.assertIsNone(kp.queue_top(rows, None))


class OrderLimitReport(unittest.TestCase):
    def test_order_equals_pickup_reentry_queue(self):
        stopped, queue = [("S2", 300), ("S1", 100)], ["R1", "S2", "R2", "S1"]
        want = reentry_queue(stopped, queue)
        self.assertEqual(kp.order(list(want), queue, stopped), want)
        self.assertEqual(kp.order(["R2", "S1", "R1", "S2"], queue, stopped), want)      # the input order does not matter for queued tickets
        self.assertEqual(kp.order(["9", "R2", "R1"], queue, []), ["R1", "R2", "9"])      # not in the queue: after, as given
        self.assertEqual(kp.plan({}, want, {}, queue=queue, stopped=stopped)["order"], want)

    def test_failed_row_one_then_rows_two_and_three_in_queue_order(self):
        rows = {t: row(1) for t in "123"}
        got = kp.plan(rows, ["3", "2", "1"], {"1": FAIL, "2": PASS, "3": PASS}, queue=["1", "2", "3"])
        self.assertEqual(got["picked"], ["2", "3"])
        self.assertEqual([s["ticket"] for s in got["skipped"]], ["1"])
        self.assertEqual(got["skipped_lines"], ["skipped 1: " + got["skipped"][0]["reason"]])
        self.assertEqual(got["exit"], 0)

    def test_limit_a_failed_row_does_not_use_a_slot(self):
        rows = {t: row(1) for t in "1234"}
        checks = {"1": FAIL, "2": PASS, "3": PASS, "4": PASS}
        got = kp.plan(rows, list("1234"), checks, queue=list("1234"), limit=2)
        self.assertEqual(got["picked"], ["2", "3"])
        self.assertEqual([s["ticket"] for s in got["skipped"]], ["1", "4"])
        self.assertIn("no free slot", got["skipped"][1]["reason"])

    def test_every_row_failing_picks_nothing_lists_every_reason_and_exits_2(self):
        rows = {"1": row(1), "2": {"stage": 1, "stage_numbering": 2}, "3": row(1, ready_hash="")}
        got = kp.plan(rows, ["1", "2", "3", "4"], {"1": FAIL, "2": FAIL}, queue=list("1234"))
        self.assertEqual((got["picked"], got["resumed"], got["exit"]), ([], [], 2))
        self.assertEqual([s["ticket"] for s in got["skipped"]], ["1", "2", "3", "4"])
        self.assertEqual(len(got["skipped_lines"]), 4)


class QueueTop(unittest.TestCase):
    ROWS = {"1": row(1), "2": row(1), "3": row(1)}

    def test_no_failed_as_before(self):
        self.assertEqual(kp.queue_top(self.ROWS, ["1", "2"]), "1")
        self.assertEqual(kp.queue_top(self.ROWS, ["1", "2"], ["1"]), "2")
        self.assertEqual(kp.queue_top(self.ROWS, ["9", "2"]), "9")      # no row, not failed: still the top
        self.assertIsNone(kp.queue_top_note(self.ROWS, ["1", "2"], (), ()))

    def test_failed_head_gives_no_top_and_a_note(self):
        rows = {"2": row(1)}      # key 1 failed to read: not in rows
        self.assertIsNone(kp.queue_top(rows, ["1", "2"], (), ("1",)))
        self.assertEqual(kp.queue_top_note(rows, ["1", "2"], (), ("1",)), "NOT CHECKED: queue top: read of ticket 1 failed")

    def test_failed_after_the_first_eligible_entry_does_not_matter(self):
        rows = {"1": row(1)}
        self.assertEqual(kp.queue_top(rows, ["1", "2"], (), ("2",)), "1")
        self.assertIsNone(kp.queue_top_note(rows, ["1", "2"], (), ("2",)))
        rows = {"1": row(3), "2": row(1)}      # 1 is past stage 1, so 2 is the first eligible; 3 failed after it
        self.assertEqual(kp.queue_top(rows, ["1", "2", "3"], (), ("3",)), "2")

    def test_passed_tickets_are_skipped_before_the_failed_check(self):
        rows = {"2": row(1)}
        self.assertEqual(kp.queue_top(rows, ["1", "2"], ("1",), ("1",)), "2")
        self.assertIsNone(kp.queue_top_note(rows, ["1", "2"], ("1",), ("1",)))

    def test_failed_after_ineligible_entries_still_blocks(self):
        rows = {"1": row(3), "2": row(1)}
        self.assertIsNone(kp.queue_top(rows, ["1", "3", "2"], (), ("3",)))

    def test_out_of_range_stage_says_not_in_the_stage_rules(self):
        s, _p, why = kp.row_stage({"stage": 99, "stage_numbering": 2})
        self.assertIsNone(s)
        self.assertEqual(why, "not checked: KV stage 99 is not in 0..6 under stage_numbering 2")      # row 1878 step 6b: the exact new text


if __name__ == "__main__":
    unittest.main()
