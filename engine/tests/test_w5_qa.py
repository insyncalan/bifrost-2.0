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


if __name__ == "__main__":
    unittest.main()
