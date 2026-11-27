"""P7 D2 (red half, second real code): the real red of clark#2515 (27-11, draft #2517, run 45983762505) gave the bot comment dequeue_reason.code CHECKS_FAILED, not CHECKS_INTERRUPTED,
and its payload lists the failing checks. The engine must read it as a red run (MERGE_FAILED red -> Rework) when a check on the draft that stops 'Tests passed' is in that list
(the gate itself, Plan, an ubuntu job); a list of only Scan, the advisory Argos check, the bifrost guards or macOS is not red, and nothing is guessed from a list that is missing.
Run: cd engine && python3 -m unittest tests.test_p7_checks_failed"""
import unittest

from bifrost import decider, merge_path
from tests.test_p7_dequeue import FIRST, H, QA, body, collect, comment, pr_seen

REAL_2515 = {"version": 1, "state": "dequeued", "queue_rule_name": "default", "queued_at": "2026-11-27T10:37:58.470542+00:00", "estimated_time_of_merge": None,
             "speculative_check_pr": None, "required_conditions": [], "left_at": "2026-11-27T11:00:03.299016+00:00",
             "dequeue_reason": {"code": "CHECKS_FAILED", "label": "checks failed", "message": "The merge conditions cannot be satisfied due to failing checks",
                                "checks": ["Tests passed", "Scan", "Screenshots (Argos, advisory)", "ubuntu-24.04 · Python 3.x · shard 8/10"], "checks_count": 4}}


def with_checks(checks, code="CHECKS_FAILED"):
    return dict(REAL_2515, dequeue_reason=dict(REAL_2515["dequeue_reason"], code=code, checks=checks))


def types(payload):
    return [(x["type"], x.get("reason")) for x in merge_path.engine_events(collect([pr_seen(), comment(body(payload))]))]


class ChecksFailed(unittest.TestCase):
    def test_1_the_real_red_of_2515_is_a_red_run_and_goes_to_rework(self):
        out = collect([pr_seen(), comment(body(REAL_2515))])
        self.assertEqual([e["dequeue_code"] for e in out if e["name"] == "MERGE_DEQUEUED"], ["CHECKS_FAILED"])
        failed = [x for x in merge_path.engine_events(out) if x["type"] == "MERGE_FAILED"]
        self.assertEqual([(x["head_sha"], x["reason"], x["ticket"]) for x in failed], [(H, "red", "9")])
        self.assertEqual(decider.decide(QA, failed[0])["state"]["state"], "4R")

    def test_2_a_failing_list_of_only_scan_argos_guards_or_macos_is_not_red(self):
        for checks in (["Scan"], ["Scan", "Screenshots (Argos, advisory)"], ["bifrost-point-map"], ["macos-latest · Python 3.x · shard 4/9"], []):
            self.assertEqual(types(with_checks(checks)), [], checks)

    def test_3_the_gate_alone_or_one_job_behind_it_is_red(self):
        for checks in (["Tests passed"], ["Plan"], ["ubuntu-24.04 · Python 3.9 · compile check"], ["Scan", "ubuntu-24.04 · Python 3.x · named tests"]):
            self.assertEqual(types(with_checks(checks)), [("MERGE_FAILED", "red")], checks)

    def test_4_a_list_that_is_missing_or_not_a_list_is_not_guessed(self):
        for bad in (None, "Tests passed", {"a": 1}, 5):
            self.assertEqual(types(with_checks(bad)), [], bad)
        gone = dict(REAL_2515, dequeue_reason={"code": "CHECKS_FAILED"})
        self.assertEqual(types(gone), [])

    def test_5_the_interrupted_code_and_an_unknown_code_behave_as_before(self):
        self.assertEqual(types(FIRST), [("MERGE_INTERRUPTED", None)])
        self.assertEqual(types(with_checks(["Tests passed"], code="SOMETHING_NOT_SEEN_YET")), [])

    def test_6_a_red_dequeue_voids_an_earlier_pass_for_that_head(self):
        passed = {"name": "MERGIFY_RESULT", "check": "Tests passed", "result": "pass", "head_sha": H, "ticket": "9"}
        merged = {"name": "MERGED", "head_sha": H, "evidence": "d" * 40, "ticket": "9", "actor": "mergify[bot]"}
        events = [passed] + collect([pr_seen(), comment(body(REAL_2515))]) + [merged]
        got = [e for e in merge_path.engine_events(events) if e["type"] == "MERGED"][0]
        self.assertEqual((got["outside_pipeline"], got["sha_mismatch"]), (True, True))


if __name__ == "__main__":
    unittest.main()
