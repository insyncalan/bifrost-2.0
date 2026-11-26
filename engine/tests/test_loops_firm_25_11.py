"""25-11, Lang's red list 2 and 3 on loops, built to rulings Q5 Q7 Q8 Q10 Q11 (Q8 Q10 Q11 provisional), ruling 12 (provisional), F06 F08 F13, 3b-12 and n28 (INV s8, case A).
LIMIT: how a blocked point shows at a gate is not ruled: it is recorded only."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from xhelpers import H1, H2, XE, XT, POINTS, REQ  # noqa: E402

MAP = {p: "Covered" for p in POINTS}
SPLIT = {"kind": "PR_CLOSED_UNMERGED"}


def red(t, name=None, cause="x"):
    t.do("CI", dict({"kind": "CHECK_RED", "name": name or REQ[0], "head": t.s["pr"]["head"]}, **({"cause": cause} if cause else {})))


def changes(t, n=1):
    t.do("FDE", {"kind": "READ_CHANGES", "head": t.s["pr"]["head"], "actor": f"r{n}", "points": ["AP1"]})


def again(t, head):
    """The row's open PR gets all its evidence on `head`."""
    for by, ev in [("CI", {"kind": "CI_SCAN_GREEN", "head": head})] + [("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")] + [
            ("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.refused(by, ev)


def esc(t):
    return sorted(int(k) for k, lp in t.s["loops"].items() if lp["escalated"])


def saved(t):
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


class Escalations(unittest.TestCase):
    def test_q5_the_escalation_stays_below_its_stage_with_a_fresh_count_and_holds_the_way_up(self):
        t = XT(3)
        for _ in range(4):
            red(t)
        self.assertEqual((esc(t), t.s["loops"]["3"]["overruns"]), ([3], 1))
        t.do("CI", SPLIT)
        self.assertEqual((t.stage, esc(t), t.s["loops"]["3"]["attempts"]), (2, [3], {"x": 3}))             # stage 3's count is kept until 4 (Q10)
        t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H2, "size": 5})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        again(t, H2)
        self.assertEqual((t.stage, esc(t)), (3, [3]))
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "m" * 40}))
        t.do("FDE", {"kind": "LOOP_RESOLVED", "stage": 3, "reason": "named"})
        self.assertEqual((t.stage > 3, esc(t)), (True, []))

    def test_q5_the_count_is_fresh_for_a_stage_with_no_keep_until(self):
        t = XT(6)
        for _ in range(3):
            t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertEqual((esc(t), t.s["loops"]["5"]["overruns"]), ([5], 1))
        t.do("CI", SPLIT)
        self.assertEqual((esc(t), t.s["loops"]["5"]["attempts"], t.s["loops"]["5"]["overruns"]), ([5], {}, 0))

    def test_q10_stage_3_keeps_its_count_until_the_row_reaches_4(self):
        t = XT(3)
        red(t); red(t)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        self.assertEqual(t.s["loops"]["3"]["attempts"], {"x": 2})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        red(t)
        self.assertEqual(esc(t), [3])
        t = XT(3)
        red(t)
        t.green(H1)
        self.assertEqual((t.stage, "3" in t.s["loops"]), (4, False))

    def test_three_checks_of_one_run_are_three_causes_and_one_check_three_times_is_one(self):
        t = XT(3)
        for n in REQ[:3]:
            red(t, n, None)
        self.assertEqual(esc(t), [])
        t = XT(3)
        for _ in range(3):
            red(t, REQ[0], None)
        self.assertEqual(esc(t), [3])


class StageFive(unittest.TestCase):
    def test_q7_a_changes_read_at_5_is_not_a_return(self):
        t = XT(6)
        changes(t)
        self.assertEqual((t.stage, t.s["flags"].get("back_to_4_from_5")), (4, None))
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        self.assertEqual((t.stage, t.s["flags"].get("back_to_4_from_5")), (4, 1))

    def test_q8_a_refused_merge_and_a_return_are_one_count_either_way_round(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        self.assertEqual((t.s["flags"]["escalated"]["role"], "refused merges" in t.s["flags"]["escalated"]["reason"]), ("Head", True))
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        again(t, H2)
        self.assertEqual(t.stage, 5)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertEqual((esc(t), t.stage), ([5], 5))
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 5, "reason": "go"})
        t.do("Head", {"kind": "MERGE_REFUSED"})
        self.assertEqual(esc(t), [])                                                       # the one count starts again as one

    def test_q8_an_escalated_loop_is_not_counted_a_second_time_as_a_return(self):
        t = XT(6)
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("Head", {"kind": "MERGE_REFUSED"})
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        self.assertEqual((esc(t), t.s["flags"].get("escalated"), t.s["flags"]["back_to_4_from_5"]), ([5], None, 1))


class Partial(unittest.TestCase):
    def open_part(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        t.do("CI", {"kind": "PR_OPENED", "pr": 2101, "head": H2, "size": 100})
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.green(H2)
        return t

    def test_q11_changes_reads_of_the_open_part_count_hold_its_merge_and_leave_the_row_partial(self):
        t = self.open_part()
        changes(t, 1)
        self.assertEqual((t.stage, esc(t), t.s["loops"]["4"]["attempts"]), (5, [], {"_": 1}))
        t.do("FDE", {"kind": "MAP_DRAFTED", "points": dict(MAP)})                           # any other event in between keeps the count
        changes(t, 2)
        self.assertEqual((t.stage, esc(t), "escalated to wanda" in t.s["blocked_by"]), (5, [4], True))
        again(t, H2)
        self.assertEqual((t.stage, "escalated to wanda" in t.s["blocked_by"]), (5, True))
        self.assertIsNotNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}))
        t.do("wanda", {"kind": "LOOP_RESOLVED", "stage": 4, "reason": "read again"})
        self.assertIsNone(t.refused("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40}))
        self.assertEqual(t.stage, 6)

    def test_q11_a_shard_failure_of_a_released_row_goes_to_the_head_and_holds_nothing(self):
        t = XT(8)
        t.do("CI", {"kind": "SHARD_FAILED"})
        t.do("Head", {"kind": "BY_EYE_NOTE", "point": "AP1"})
        self.assertEqual((t.stage, esc(t), t.s["loops"]["6"]["escalated"]["to"], t.s["blocked_by"]), (7, [6], "Head", None))
        t.do("Head", {"kind": "LOOP_RESOLVED", "stage": 6, "reason": "P0 row made"})
        self.assertEqual(esc(t), [])

    def test_n28_a_part_reopened_by_drift_is_not_merged_any_more(self):
        for pr in (None, 2101, "2101"):                                                    # named, not named (the merged PR), and the number as text
            t = self.open_part()
            again(t, H2)
            t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})
            self.assertEqual((t.stage, len(t.s["parts"]["merged"])), (6, 2))
            t.do("CI", dict({"kind": "DRIFT_DETECTED"}, **({"pr": pr} if pr else {})))
            self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [t.s["parts"]["merged"][0]["pr"]])
            self.assertLess(t.stage, 6)
        t = self.open_part()
        again(t, H2)
        t.do("Head", {"kind": "MERGED", "head": H2, "merge_sha": "n" * 40})
        first = t.s["parts"]["merged"][0]["pr"]
        t.do("CI", {"kind": "DRIFT_DETECTED", "pr": first})
        self.assertEqual([p["pr"] for p in t.s["parts"]["merged"]], [2101])


class TheWaitAtFour(unittest.TestCase):
    def wait(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 5})
        return t

    def test_f06_the_same_head_again_changes_nothing_but_the_size_and_who_fixed(self):
        t = self.wait()
        was = (t.stage, t.s["blocked_by"], t.s["flags"]["back_to_4_from_5"])
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 7, "fixed_by": "r1"})
        self.assertEqual((t.stage, t.s["blocked_by"], t.s["flags"]["back_to_4_from_5"], t.s["pr"]["size"], t.s["fixers"]), (*was, 7, ["r1"]))
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2})
        self.assertEqual((t.s["pr"]["size"], t.s["fixers"]), (7, ["r1"]))

    def test_f06_a_line_that_says_4_leaves_the_row_at_4_and_one_that_says_less_ends_the_wait(self):
        t = self.wait()
        self.assertIsNone(t.refused("CI", {"kind": "READER_FIX_PUSHED"}))
        self.assertEqual((t.stage, t.s["new_head_at_5"]), (4, H2))
        red(t)
        self.assertEqual((t.s["new_head_at_5"], t.stage < 4), (None, True))

    def test_ruling_12_a_flaky_named_test_is_recorded_once_per_test_and_moves_nothing(self):
        for step, stage in ((3, 3), (4, 4), (6, 5), (8, 7)):
            t = XT(step)
            t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "a", "point": "AP1"})
            t.do("CI", {"kind": "NAMED_TEST_FLAKY", "test": "a", "point": "AP2"})
            t.do("CI", {"kind": "NAMED_TEST_FLAKY"})
            self.assertEqual((t.stage, [(b["test"], b["point"]) for b in t.s["blocked_points"]]), (stage, [("a", "AP2"), ("?", None)]))

    def test_f13_the_scan_and_the_checks_gate_are_open_in_the_wait(self):
        def said(t):
            con = saved(t)
            one, al = readapi.ticket(con, "T")["gates"], readapi.gates(con)["per_gate"]
            regions = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])["value"]
            for g in one:
                self.assertEqual((al[g]["approved"], al[g]["open"], regions.get(g)), (int(one[g]), 1 - int(one[g]), "approved" if one[g] else "open"), g)
            return one["BUILDER"], one["CI_SCAN"], one["PT_MAP_CI"], one["READ"]
        t = self.wait()
        self.assertEqual(said(t), (True, False, False, False))
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        self.assertEqual(said(t), (True, True, False, False))
        t.green(H2)
        self.assertEqual((t.stage, said(t)), (4, (True, True, True, False)))
        self.assertEqual(said(XT(6)), (True, True, True, True))


class OldLogs(unittest.TestCase):
    """F08 (an old log's refused STALLED or CHASE folds) was built in 6966e1d and is taken out: what such an event does in a replay is ALAN's (M19661). The rebuild stops and says where, as before. [26-11 11:27 Dubai: STALE label, ruled final: Alan 25-11 12:47 R2 (line 10 / the replay split): 'keep (b) for now; what cannot be applied stops that ticket only' (alan-box-lang-25-11.md:11 item 10 'ANSWERED R2'); Lang stale-labels-6a3ee89]"""
    def test_at_the_door_both_are_still_refused(self):
        t = XT(6)
        self.assertIsNotNone(t.refused("Scheduler", {"kind": "STALLED", "stage": 2}))
        self.assertIsNotNone(t.refused("Scheduler", {"kind": "CHASE"}))


if __name__ == "__main__":
    unittest.main()
