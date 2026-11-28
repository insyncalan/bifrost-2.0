"""P6-01 box: what QA keeps from the reused test-honesty and scope scripts. The scripts live in the CLARK repo (dev/tools, P12) and are not in this repo; what is
pinned here is the QA side that reads their result lines (names, order, blocking, the extra_files key, what a not-checked result does). The WIP evidence pack
(wip/n-e87) is not on main and is not pinned."""
import json
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
A = "a" * 40
S_NONE = {"size": "S", "risk": "none"}


def res(check, result="pass", run=1, **more):
    return dict({"kind": "QA_CHECK_RESULT", "check": check, "head": A, "result": result, "run_id": run, "finished_at": "2026-11-27T02:00:00+04:00"}, **more)


class P601ReusedScripts(unittest.TestCase):
    def setUp(self):
        from bifrost import qa
        self.qa = qa
        self.rules = qa.load()

    def test_the_two_reused_checks_are_named_and_block_every_ticket(self):
        self.assertEqual(self.qa.ALWAYS, ("test_honesty", "scope", "ci"))
        self.assertEqual(self.rules["blocking"], ["test_honesty", "scope", "ci", "read", "by_eye"])
        self.assertEqual(self.rules["ordered"], ["test_honesty", "scope", "read", "by_eye"])
        self.assertNotIn("test_honesty", self.rules["never_blocks"])
        self.assertNotIn("scope", self.rules["never_blocks"])
        got = self.qa.entry("1712", S_NONE, {"size": "S", "lines": 1, "risk": []}, A, 1795000000)
        self.assertEqual((got["required"]["test_honesty"], got["required"]["scope"]), (True, True))
        started = {e["event"]["check"]: e["event"]["blocking"] for e in got["envelopes"]}
        self.assertEqual((started["test_honesty"], started["scope"]), (True, True))

    def test_the_scope_result_key_extra_files_is_what_makes_the_read_required(self):
        need = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
        others = [res("test_honesty"), res("ci")]
        for scope, kind in ((res("scope", extra_files=["src/other.py"]), None), (res("scope", extra_files=[]), "QA_PASSED"), (res("scope", extra="src/other.py"), None)):
            env = self.qa.verdict("1712", need, self.qa.results(others + [scope]), A, 1795000000)
            self.assertEqual(env and env["event"]["kind"], kind)

    def test_a_script_that_could_not_check_is_never_a_pass(self):
        """Both scripts exit 2 for "not checked"; the result line then says so and QA stays open (None), a fail is QA_FAILED."""
        need = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
        for check in ("test_honesty", "scope"):
            line = [res(c) for c in ("test_honesty", "scope", "ci") if c != check] + [res(check, "not checked")]
            self.assertIsNone(self.qa.verdict("1712", need, self.qa.results(line), A, 1795000000))
            line[-1] = res(check, "fail")
            env = self.qa.verdict("1712", need, self.qa.results(line), A, 1795000000)
            self.assertEqual((env["event"]["kind"], env["event"]["failed"]), ("QA_FAILED", [check]))

    def test_the_ci_line_keeps_the_evidence_the_collector_gave(self):
        fact = {"name": "CI_RESULT", "ticket": "1712", "head_sha": A, "check": "Tests passed", "run_id": 7, "result": "pass",
                "finished_at": "2026-11-27T02:00:00+04:00", "evidence": {"url": "https://example.invalid/run/7"}}
        env = self.qa.ci_result(fact)
        self.assertEqual((env["event"]["check"], env["event"]["evidence"], env["event"]["run_id"]), ("ci", {"url": "https://example.invalid/run/7"}, 7))
        self.assertEqual(json.loads(json.dumps(env))["event"]["evidence"], fact["evidence"])

    def test_the_ci_envelope_is_the_qa_check_result_of_the_ci_role(self):
        """The role is the one field ci_result changes from the QA default ("Engine"): the CI line is the CI's word, not the engine's."""
        from datetime import datetime
        fact = {"name": "CI_RESULT", "ticket": "1712", "head_sha": A, "check": "Tests passed", "run_id": 7, "result": "pass", "finished_at": "2026-11-27T02:00:00+04:00"}
        env = self.qa.ci_result(fact)
        self.assertEqual({k: env[k] for k in ("ticket", "source", "source_id", "head", "actor", "role")},
                         {"ticket": "1712", "source": "qa", "source_id": "1712:result:ci:7", "head": A, "actor": "engine", "role": "CI"})
        self.assertEqual(env["ts"], int(datetime.fromisoformat(fact["finished_at"]).timestamp()))
        self.assertEqual((env["event"]["kind"], env["event"]["head"]), ("QA_CHECK_RESULT", A))

    def test_a_ci_line_with_an_unknown_or_missing_result_is_not_checked_never_a_pass(self):
        """The collector's result is read as pass or fail only; anything else, or no result at all, becomes the event result "not checked"."""
        base = {"name": "CI_RESULT", "ticket": "1712", "head_sha": A, "check": "Tests passed", "run_id": 7, "finished_at": "2026-11-27T02:00:00+04:00"}
        for fact in (dict(base, result="bogus"), dict(base)):
            env = self.qa.ci_result(fact)
            self.assertEqual((env["event"]["check"], env["event"]["result"]), ("ci", "not checked"))
        self.assertEqual(self.qa.ci_result(dict(base, result="pass"))["event"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()
