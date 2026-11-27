"""P7 done list (plan boxes: merged at the tested sha, conflict -> Rework, a fix touching a new file refused) plus the two Rework limits.
Run: cd engine && python3 -m unittest tests.test_p7_merge"""
import unittest
from datetime import datetime, timedelta, timezone

from bifrost import decider, merge_path, rework
from bifrost.collector import Collector

H, H2, M = "b" * 40, "c" * 40, "d" * 40
QA = {"state": "4", "work": "active", "done_check_failed": False}


def mergify_check(run, head, conclusion, name="Tests passed"):
    return {"event": "check_run", "payload": {"sender": {"login": "mergify[bot]"}, "check_run": {
        "status": "completed", "head_sha": head, "name": name, "id": run, "completed_at": "2026-11-26T20:00:00Z", "conclusion": conclusion,
        "app": {"slug": "mergify"}, "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}}}}


def merged_pr(head):
    return {"event": "pull_request", "payload": {"action": "closed", "sender": {"login": "mergify[bot]"}, "pull_request": {
        "number": 7, "merged": True, "merge_commit_sha": M, "merged_at": "2026-11-26T20:05:00Z", "merged_by": {"login": "mergify[bot]"},
        "head": {"sha": head, "ref": "row-9"}, "title": "Row 9", "updated_at": "2026-11-26T20:05:00Z"}}}


def run(items):
    out = []
    c = Collector(out.append)
    for i in items:
        c.ingest(i)
    return merge_path.engine_events(out)


class P7(unittest.TestCase):
    def test_1_a_green_pr_merged_by_mergify_at_the_tested_sha_is_merged_with_its_merge_sha(self):
        ev = run([mergify_check(1, H, "success"), merged_pr(H)])
        merged = [e for e in ev if e["type"] == "MERGED"]
        self.assertEqual(len(merged), 1)
        self.assertEqual((merged[0]["merge_sha"], merged[0]["tested_sha"], merged[0].get("outside_pipeline", False)), (M, H, False))
        got = decider.decide(QA, merged[0])
        self.assertEqual((got["ok"], got["state"]["state"], got["outside_pipeline"]), (True, "5", False))
        other = [e for e in run([mergify_check(1, H, "success"), merged_pr(H2)]) if e["type"] == "MERGED"][0]      # merged a sha Mergify did not test
        self.assertEqual((other["outside_pipeline"], other["sha_mismatch"]), (True, True))

    def test_1c_the_real_mergify_run_the_merge_commit_is_not_the_tested_sha_but_has_its_tree(self):
        """clark#2504, 27-11 12:14 Dubai: Tests passed ran on the draft head T (87bc5cff), the PR head was b7837ff3, the merge commit M (3a411558) is a
        new commit with the same parents and the same tree as T. A merge counts as tested when its tree is the tree of a passed combined run."""
        T, PR, MC, TREE = "87bc5cff" + "0" * 32, "b7837ff3" + "0" * 32, "3a411558" + "0" * 32, "03dd0c2b" + "0" * 32
        passed = {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": "pass", "head_sha": T, "tree": TREE, "ticket": "2504"}
        merged = {"name": "MERGED", "head_sha": PR, "evidence": MC, "tree": TREE, "ticket": "2504", "actor": "mergify[bot]"}
        got = [e for e in merge_path.engine_events([passed, merged]) if e["type"] == "MERGED"][0]
        self.assertEqual((got["merge_sha"], got["tested_sha"], got["outside_pipeline"], got["sha_mismatch"]), (MC, T, False, False))
        for bad in (dict(merged, tree="e" * 40), {k: v for k, v in merged.items() if k != "tree"}):      # another tree, or a tree not read: not a pass
            e = [x for x in merge_path.engine_events([passed, bad]) if x["type"] == "MERGED"][0]
            self.assertEqual((e["outside_pipeline"], e["sha_mismatch"], e["tested_sha"]), (True, True, None))
        red = dict(passed, result="fail")
        e = [x for x in merge_path.engine_events([passed, red, merged]) if x["type"] == "MERGED"][0]            # a later red voids the earlier pass for that tree too
        self.assertEqual((e["outside_pipeline"], e["sha_mismatch"]), (True, True))
        conflict = {"name": "MERGE_CONFLICT", "head_sha": T, "ticket": "2504"}                            # a conflict after the pass voids it as well
        e = [x for x in merge_path.engine_events([passed, conflict, merged]) if x["type"] == "MERGED"][0]
        self.assertEqual((e["outside_pipeline"], e["sha_mismatch"]), (True, True))

    def test_1b_only_the_combined_check_counts_and_a_later_fail_voids_a_pass(self):
        only_summary = [e for e in run([mergify_check(1, H, "success", "Summary"), merged_pr(H)]) if e["type"] == "MERGED"][0]
        self.assertEqual((only_summary["outside_pipeline"], only_summary["sha_mismatch"]), (True, True))
        pass_fail = [e for e in run([mergify_check(1, H, "success"), mergify_check(2, H, "failure"), merged_pr(H)]) if e["type"] == "MERGED"][0]
        self.assertEqual((pass_fail["outside_pipeline"], pass_fail["sha_mismatch"]), (True, True))
        self.assertEqual([e for e in run([mergify_check(3, H, "failure", "Summary")]) if e["type"] == "MERGE_FAILED"], [])

    def test_2_a_red_or_conflicting_queue_run_goes_to_rework_and_a_pass_returns_to_the_queue(self):
        ev = [e for e in run([mergify_check(2, H, "failure")]) if e["type"] == "MERGE_FAILED"]
        self.assertEqual((len(ev), ev[0]["head_sha"], ev[0]["reason"]), (1, H, "red"))
        conflict = merge_path.merge_failed(H, "conflict")
        res = decider.decide_batch(QA, [ev[0], {"type": "REWORK_SUBMITTED", "result": "fail"}, {"type": "REWORK_SUBMITTED", "result": "pass"}, conflict])
        self.assertEqual([r["state"]["state"] for r in res["results"]], ["4R", "4R", "4", "4R"])

    def test_3_a_fix_that_touches_a_file_outside_the_pr_is_refused(self):
        self.assertEqual(rework.check_fix(["a.py", "t.py"], ["a.py"], honesty_ok=True), (True, []))
        ok, why = rework.check_fix(["a.py"], ["a.py", "new.py"], honesty_ok=True)
        self.assertEqual((ok, why), (False, ["file not in the PR: new.py"]))
        self.assertEqual(rework.check_fix(["a.py"], ["a.py"], honesty_ok=False), (False, ["test-honesty failed"]))

    def test_4_rework_limits_escalate_to_jarvis(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone(timedelta(hours=4)))
        rows = [{"ticket": str(i), "work": "active"} for i in range(5)]
        self.assertEqual(rework.alerts(rows, now), [])
        self.assertEqual(rework.alerts(rows + [{"ticket": "6", "work": "active"}], now), [{"to": ["Jarvis"], "event": "REWORK_QUEUE_OVER_LIMIT", "count": 6}])
        held = [{"ticket": "1", "work": "hold", "hold_since": (now - timedelta(hours=24, minutes=1)).isoformat()},
                {"ticket": "2", "work": "hold", "hold_since": (now - timedelta(hours=23)).isoformat()}]
        self.assertEqual(rework.alerts(held, now), [{"to": ["Jarvis"], "event": "DECISION_WAITING_24H", "ticket": "1"}])


if __name__ == "__main__":
    unittest.main()
