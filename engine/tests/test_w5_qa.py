"""W5-3: QA has no RISK_RAISED event and no Mac check. A raised size or risk only makes the read and the by-eye required; Mac is a release-stage note."""
import json
import unittest

from bifrost import qa

HEAD = "a" * 40


class QaChecks(unittest.TestCase):
    def entry(self, declared, paths, lines=10):
        return qa.entry("1712", declared, qa.computed(lines, paths), HEAD, 1000)

    def test_raised_risk_requires_read_and_by_eye_and_emits_no_risk_event(self):
        got = self.entry({"size": "S", "risk": "none"}, ["web/page.html"])
        self.assertTrue(got["required"]["read"] and got["required"]["by_eye"])
        kinds = [e["event"]["kind"] for e in got["envelopes"]]
        self.assertEqual(set(kinds), {"QA_CHECK_STARTED"})
        self.assertNotIn("mac", [e["event"]["check"] for e in got["envelopes"]])

    def test_small_ticket_with_risk_none_gets_no_read(self):
        got = self.entry({"size": "S", "risk": "none"}, ["tools/x.py"])
        self.assertFalse(got["required"]["read"] or got["required"]["by_eye"])
        self.assertEqual([e["event"]["check"] for e in got["envelopes"]], ["test_honesty", "scope", "ci"])

    def test_verdict_passes_on_the_blocking_checks_alone_and_a_fail_sends_it_back(self):
        req = {"read": False, "by_eye": False}
        ok = {HEAD: {c: {"result": "pass", "run_id": 1} for c in ("test_honesty", "scope", "ci")}}
        self.assertEqual(qa.verdict("1712", req, ok, HEAD, 2)["event"]["kind"], "QA_PASSED")
        ok[HEAD]["ci"] = {"result": "fail", "run_id": 2}
        self.assertEqual(qa.verdict("1712", req, ok, HEAD, 3)["event"]["kind"], "QA_FAILED")

    def test_rules_that_bring_a_never_blocking_check_back_are_refused(self):
        rules = qa.load()
        rules["never_blocks"] = {"mac": {}}
        with self.assertRaises(ValueError):
            qa.verdict("1712", {"read": False, "by_eye": False}, {}, HEAD, 1, rules)
        self.assertNotIn("mac", json.dumps(qa.load()["ci_checks"]))


A, B = "a" * 40, "b" * 40
NEED = {"read": True, "by_eye": False}


def res(check, result="pass", head=A, run=1):
    return {"kind": "QA_CHECK_RESULT", "check": check, "head": head, "result": result, "run_id": run, "finished_at": "2026-11-27T02:00:00+04:00"}


class Verdict(unittest.TestCase):
    """The verdict regressions that stay (no Mac): refused heads, a head with no results, two blocking fails, the blocking list, QA_PASSED to state 4."""
    def verdict(self, extra, head=A, rules=None):
        base = [res(c) for c in ("test_honesty", "scope", "ci", "read")]
        return qa.verdict("1712", NEED, qa.results(base + extra), head, ts=1795000000, rules=rules)

    def test_a_head_that_is_not_a_full_sha_gets_no_verdict_and_the_full_sha_does(self):
        self.assertEqual(self.verdict([])["event"]["kind"], "QA_PASSED")
        for bad in ("", "short", "a" * 39, "a" * 41, "g" * 40, None):
            self.assertIsNone(self.verdict([], head=bad), repr(bad))

    def test_a_head_with_no_results_gets_no_verdict_whatever_another_head_holds(self):
        got = qa.results([res(c) for c in ("test_honesty", "scope", "ci", "read")])
        self.assertIsNone(qa.verdict("1712", NEED, got, B, ts=1795000000))
        self.assertIsNone(qa.verdict("1712", NEED, {}, A, ts=1795000000))

    def test_ci_and_scope_failing_together_are_both_named_in_the_order_of_the_blocking_list(self):
        env = self.verdict([res("ci", "fail", run=9), res("scope", "fail", run=8)])
        want = [c for c in qa.load()["blocking"] if c in ("ci", "scope")]
        self.assertEqual((env["event"]["kind"], env["event"]["failed"], env["result"]), ("QA_FAILED", want, "fail"))
        self.assertEqual(env["event"]["checks"]["read"], "pass")

    def test_a_blocking_list_without_a_listed_check_is_refused(self):
        with self.assertRaises(ValueError) as cm:
            qa.verdict("1712", NEED, {}, A, ts=1795000000, rules=dict(qa.load(), blocking=["test_honesty", "scope", "ci", "read"]))
        self.assertIn("blocking must list", str(cm.exception))

    def test_qa_passed_moves_the_engine_to_state_4(self):
        from bifrost import decider
        env = self.verdict([])
        got = decider.decide({"state": "3", "work": "active", "done_check_failed": False}, dict(env["event"], type="QA_PASSED"))
        self.assertEqual(got["state"]["state"], "4")


if __name__ == "__main__":
    unittest.main()
