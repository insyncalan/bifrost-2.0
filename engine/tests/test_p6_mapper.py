"""P6 mapper: the results of the scope and test-honesty scripts (parsed --json output and the exit code) become QA_CHECK_RESULT envelopes in the shape qa.py reads:
the names `scope` and `test_honesty`, the scope key `extra_files`, a result of pass, fail or "not checked" (exit 2 or output that cannot be read: never a pass).
The scripts live in the clark repo (dev/tools); their output is given here as fixtures. Pure: no subprocess."""
import json
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A = "a" * 40
AT = "2026-11-28T09:30:00+04:00"
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
SCOPE_OK = {"ok": True, "ticket": "1712", "changed": ["src/a.py"], "extra": []}
SCOPE_EXTRA = {"ok": False, "ticket": "1712", "changed": ["src/a.py", "src/b.py"], "extra": ["src/b.py"]}
HON_OK = {"ok": True, "files": ["tests/test_a.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}
HON_BAD = {"ok": False, "files": ["tests/test_a.py"], "deleted": ["tests/test_a.py: test_x"], "skips": ["tests/test_a.py: 0 -> 1"],
           "asserts": ["tests/test_a.py: 5 -> 3"], "errors": ["tests/test_b.py: does not parse"]}


def line(check, code, out, run=7):
    from bifrost import qa_map
    return qa_map.result(check, code, out, ticket="1712", head=A, run_id=run, finished_at=AT)


def ci(run=3):
    return {"kind": "QA_CHECK_RESULT", "check": "ci", "head": A, "result": "pass", "run_id": run, "finished_at": AT}


class Mapper(unittest.TestCase):
    def test_scope_names_the_check_scope_and_the_key_extra_files(self):
        got = line("scope", 1, SCOPE_EXTRA)
        self.assertEqual(got["event"]["check"], "scope")
        self.assertEqual(got["event"]["extra_files"], ["src/b.py"])
        self.assertNotIn("extra", got["event"])
        self.assertEqual((got["event"]["kind"], got["event"]["head"], got["head"], got["event"]["run_id"], got["event"]["finished_at"]), ("QA_CHECK_RESULT", A, A, 7, AT))

    def test_honesty_script_name_with_a_space_becomes_test_honesty(self):
        from bifrost import qa_map
        for name in ("test_honesty", "test honesty"):
            self.assertEqual(line(name, 0, HON_OK)["event"]["check"], "test_honesty")
        with self.assertRaises(ValueError):
            qa_map.result("ci", 0, HON_OK, ticket="1712", head=A, run_id=1, finished_at=AT)

    def test_scope_with_extras_is_a_pass_that_carries_them_so_the_read_is_required(self):
        got = line("scope", 1, SCOPE_EXTRA)["event"]
        self.assertEqual((got["result"], got["extra_files"], got["changed"]), ("pass", ["src/b.py"], ["src/a.py", "src/b.py"]))
        clean = line("scope", 0, SCOPE_OK)["event"]
        self.assertEqual((clean["result"], clean["extra_files"]), ("pass", []))

    def test_scope_failed_without_extras_is_a_fail(self):
        got = line("scope", 1, {"ok": False, "ticket": "1712", "changed": [], "extra": []})["event"]
        self.assertEqual(got["result"], "fail")

    def test_honesty_fail_carries_every_fact(self):
        got = line("test_honesty", 1, HON_BAD)["event"]
        self.assertEqual(got["result"], "fail")
        for key in ("deleted", "skips", "asserts", "errors", "files"):
            self.assertEqual(got[key], HON_BAD[key])
        self.assertEqual(line("test_honesty", 0, HON_OK)["event"]["result"], "pass")

    def test_exit_2_or_unreadable_output_is_not_checked_never_a_pass(self):
        for check, ok in (("scope", SCOPE_OK), ("test_honesty", HON_OK)):
            for code, out in ((2, None), (2, ok), (0, None), (0, "not json"), (0, "[]"), (1, {}), (3, ok), (None, ok), (True, ok), (0, {"ok": False}), (1, dict(ok, ok=True)),
                              (0, dict(ok, ok="yes"))):
                self.assertEqual(line(check, code, out)["event"]["result"], "not checked", (check, code, out))
        self.assertEqual(line("scope", 0, dict(SCOPE_OK, extra=["x.py"]))["event"]["result"], "not checked")     # exit 0 with extras: the two disagree
        self.assertEqual(line("test_honesty", 0, dict(HON_OK, skips=["x: 0 -> 1"]))["event"]["result"], "not checked")

    def test_json_text_is_read_like_the_parsed_object(self):
        self.assertEqual(line("scope", 1, json.dumps(SCOPE_EXTRA)), line("scope", 1, SCOPE_EXTRA))

    def test_the_same_run_is_the_same_envelope_and_the_ci_shape_holds(self):
        a, b = line("scope", 0, SCOPE_OK), line("scope", 0, SCOPE_OK)
        self.assertEqual(a, b)
        self.assertEqual(a["source_id"], "1712:result:scope:7")
        self.assertEqual((a["source"], a["actor"], a["ts"], a["ticket"]), ("qa", "engine", int(__import__("datetime").datetime.fromisoformat(AT).timestamp()), "1712"))

    def test_round_trip_extras_and_no_read_is_no_qa_passed_and_with_the_read_it_is(self):
        scope, hon = line("scope", 1, SCOPE_EXTRA), line("test_honesty", 0, HON_OK)
        from bifrost import qa
        events = [ci(), scope["event"], hon["event"]]
        self.assertIsNone(qa.verdict("1712", NEED, qa.results(events), A, T0))
        read = {"kind": "QA_CHECK_RESULT", "check": "read", "head": A, "result": "pass", "run_id": 9, "finished_at": AT}
        env = qa.verdict("1712", NEED, qa.results(events + [read]), A, T0)
        self.assertEqual(env["event"]["kind"], "QA_PASSED")
        clean = qa.verdict("1712", NEED, qa.results([ci(), line("scope", 0, SCOPE_OK)["event"], hon["event"]]), A, T0)
        self.assertEqual(clean["event"]["kind"], "QA_PASSED")

    def test_round_trip_not_checked_never_passes_and_a_fail_fails(self):
        from bifrost import qa
        for scope, hon in ((line("scope", 2, None), line("test_honesty", 0, HON_OK)), (line("scope", 0, SCOPE_OK), line("test_honesty", 2, None))):
            self.assertIsNone(qa.verdict("1712", NEED, qa.results([ci(), scope["event"], hon["event"]]), A, T0))
        env = qa.verdict("1712", NEED, qa.results([ci(), line("scope", 0, SCOPE_OK)["event"], line("test_honesty", 1, HON_BAD)["event"]]), A, T0)
        self.assertEqual((env["event"]["kind"], env["event"]["failed"]), ("QA_FAILED", ["test_honesty"]))

    def test_verdict_does_not_pass_on_extras_without_the_read_whichever_key_carries_them(self):
        from bifrost import qa
        for key in ("extra_files", "extra"):
            scope = {"kind": "QA_CHECK_RESULT", "check": "scope", "head": A, "result": "pass", "run_id": 1, "finished_at": AT, key: ["src/b.py"]}
            events = [ci(), line("test_honesty", 0, HON_OK)["event"], scope]
            self.assertIsNone(qa.verdict("1712", NEED, qa.results(events), A, T0), key)


if __name__ == "__main__":
    unittest.main()
