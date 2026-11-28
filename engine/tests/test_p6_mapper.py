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


def raw(check, code, out, **kw):
    from bifrost import qa_map
    args = dict(ticket="1712", head=A, run_id=7, finished_at=AT)
    args.update(kw)
    return qa_map.result(check, code, out, **args)


def said(check, code, out, **kw):
    return raw(check, code, out, **kw)["event"]["result"]


class MapperGuards(unittest.TestCase):
    """Each test dies when the guard it names is removed from qa_map.result."""

    def test_exit_0_with_ok_false_and_empty_lists_is_not_checked_for_scope_and_honesty(self):
        self.assertEqual(said("scope", 0, {"ok": False, "ticket": "1712", "changed": [], "extra": []}), "not checked")
        self.assertEqual(said("test_honesty", 0, dict(HON_OK, ok=False)), "not checked")

    def test_honesty_exit_1_needs_ok_false_and_a_bad_list_else_it_is_not_checked(self):
        self.assertEqual(said("test_honesty", 1, dict(HON_OK, ok=True)), "not checked")
        self.assertEqual(said("test_honesty", 1, dict(HON_BAD, ok=True)), "not checked")
        self.assertEqual(said("test_honesty", 1, dict(HON_OK, ok=False)), "not checked")
        self.assertEqual(said("test_honesty", 1, dict(HON_OK, ok=False, files=[])), "not checked")
        self.assertEqual(said("scope", 1, dict(SCOPE_EXTRA, ok=True)), "not checked")

    def test_a_bool_exit_code_is_not_a_valid_exit_code(self):
        for check, out in (("scope", SCOPE_EXTRA), ("test_honesty", HON_BAD)):
            self.assertEqual(said(check, True, out), "not checked", check)
        for check, out in (("scope", SCOPE_OK), ("test_honesty", HON_OK)):
            self.assertEqual(said(check, False, out), "not checked", check)

    def test_a_bad_head_or_run_id_gives_no_envelope(self):
        for head in ("a" * 39, "a" * 41, "A" * 40, "g" * 40, "", None, 7, A.encode()):
            self.assertIsNone(raw("scope", 0, SCOPE_OK, head=head), head)
        for run in ("7", 7.0, True, False, None, [7]):
            self.assertIsNone(raw("scope", 0, SCOPE_OK, run_id=run), run)
        self.assertIsNotNone(raw("scope", 0, SCOPE_OK, run_id=0))

    def test_the_exit_code_is_the_argument_in_the_exit_code_field_and_output_fields_do_not_replace_it(self):
        got = raw("scope", 0, dict(SCOPE_OK, code=1, exit_code=1))["event"]
        self.assertEqual((got["result"], got["exit_code"]), ("pass", 0))
        self.assertNotIn("code", got)
        self.assertEqual(raw("scope", 2, None)["event"]["exit_code"], 2)
        self.assertEqual(said("scope", 0, dict(SCOPE_OK, exit_code=2)), "pass")

    def test_json_bytes_are_read_like_the_text_and_bytes_that_are_not_json_are_not_checked(self):
        self.assertEqual(raw("scope", 1, json.dumps(SCOPE_EXTRA).encode()), line("scope", 1, SCOPE_EXTRA))
        self.assertEqual(raw("test_honesty", 0, json.dumps(HON_OK).encode())["event"]["result"], "pass")
        self.assertEqual(said("scope", 0, b"\xff\xfe"), "not checked")
        self.assertEqual(said("scope", 0, b""), "not checked")

    def test_each_honesty_category_alone_is_a_fail_and_with_exit_0_it_is_not_checked(self):
        for key in ("deleted", "skips", "asserts", "errors"):
            one = dict(HON_OK, **{key: ["tests/test_a.py: x"]})
            self.assertEqual(said("test_honesty", 1, dict(one, ok=False)), "fail", key)
            self.assertEqual(raw("test_honesty", 1, dict(one, ok=False))["event"][key], ["tests/test_a.py: x"], key)
            self.assertEqual(said("test_honesty", 0, dict(one, ok=False)), "not checked", key)
            self.assertEqual(said("test_honesty", 0, one), "not checked", key)

    def test_the_source_id_uses_the_canonical_check_name_the_rules_name_test_honesty(self):
        a, b = raw("test honesty", 0, HON_OK), raw("test_honesty", 0, HON_OK)
        self.assertEqual(a["source_id"], "1712:result:test_honesty:7")
        self.assertEqual(a, b)
        self.assertEqual(raw("scope", 0, SCOPE_OK, ticket=1712)["source_id"], "1712:result:scope:7")

    def test_the_envelope_is_the_qa_role_and_this_exact_shape(self):
        got = raw("scope", 0, SCOPE_OK)
        self.assertEqual(got["role"], "QA")
        self.assertEqual(set(got), {"ticket", "source", "source_id", "event", "head", "actor", "role", "ts"})
        self.assertEqual(got["event"], {"kind": "QA_CHECK_RESULT", "check": "scope", "head": A, "result": "pass", "run_id": 7, "finished_at": AT, "exit_code": 0,
                                        "changed": ["src/a.py"], "extra_files": []})

    def test_a_scope_result_with_a_missing_or_wrong_list_key_is_not_checked_not_an_error(self):
        for key in ("extra", "changed"):
            self.assertEqual(said("scope", 0, {k: v for k, v in SCOPE_OK.items() if k != key}), "not checked", key)
            self.assertEqual(said("scope", 0, dict(SCOPE_OK, **{key: "src/a.py"})), "not checked", key)
            self.assertEqual(said("scope", 0, dict(SCOPE_OK, **{key: None})), "not checked", key)
            self.assertEqual(said("scope", 0, dict(SCOPE_OK, **{key: [1]})), "not checked", key)
        for key in ("files", "deleted", "skips", "asserts", "errors"):
            self.assertEqual(said("test_honesty", 0, {k: v for k, v in HON_OK.items() if k != key}), "not checked", key)
            self.assertEqual(said("test_honesty", 0, dict(HON_OK, **{key: "x"})), "not checked", key)
            self.assertEqual(said("test_honesty", 0, dict(HON_OK, **{key: [None]})), "not checked", key)

    def test_a_not_checked_result_carries_no_fact_only_the_exit_code(self):
        want = {"kind": "QA_CHECK_RESULT", "check": "scope", "head": A, "result": "not checked", "run_id": 7, "finished_at": AT, "exit_code": 0}
        self.assertEqual(raw("scope", 0, dict(SCOPE_OK, extra=["x.py"]))["event"], want)
        self.assertEqual(raw("scope", 0, "not json")["event"], want)
        self.assertEqual(raw("test_honesty", 0, dict(HON_OK, skips=["x: 0 -> 1"]))["event"], dict(want, check="test_honesty"))
        self.assertEqual(raw("scope", 2, SCOPE_OK)["event"], dict(want, exit_code=2))


class MapperParity(unittest.TestCase):
    """qa_map.result gives None where qa.ci_result gives None, and rejects the same inputs."""

    def test_a_finished_at_that_is_not_an_iso_time_gives_no_envelope_as_the_ci_line_reader_does(self):
        from bifrost import qa
        for bad in ("not a time", "", None, 5, "2026-13-45T00:00:00"):
            self.assertIsNone(raw("scope", 0, SCOPE_OK, finished_at=bad), bad)
            self.assertIsNone(qa.ci_result(self.fact(finished_at=bad)), bad)

    def test_a_time_at_or_before_1970_gives_no_envelope_as_the_ci_line_reader_does(self):
        from bifrost import qa
        for bad in ("1970-01-01T00:00:00+00:00", "1969-12-31T23:59:59+00:00", "1970-01-01T04:00:00+04:00"):
            self.assertIsNone(raw("scope", 0, SCOPE_OK, finished_at=bad), bad)
            self.assertIsNone(qa.ci_result(self.fact(finished_at=bad)), bad)
        self.assertEqual(raw("scope", 0, SCOPE_OK, finished_at="1970-01-01T00:00:01+00:00")["ts"], 1)

    def test_a_ticket_that_is_not_a_non_empty_str_or_int_gives_no_envelope_as_the_ci_line_reader_does(self):
        from bifrost import qa
        for bad in ("", "  ", None, True, False, 1.5, ["1712"], {"a": 1}):
            self.assertIsNone(raw("scope", 0, SCOPE_OK, ticket=bad), bad)
            self.assertIsNone(qa.ci_result(self.fact(ticket=bad)), bad)
        self.assertEqual(raw("scope", 0, SCOPE_OK, ticket=0)["ticket"], "0")

    def test_an_unknown_check_name_still_raises_whatever_else_is_wrong(self):
        for bad in ("ci", None, 5, "Scope"):
            with self.assertRaises(ValueError):
                raw(bad, 0, SCOPE_OK, ticket=None)

    @staticmethod
    def fact(**kw):
        return dict({"name": "CI_RESULT", "ticket": "1712", "head_sha": A, "check": "Tests passed", "run_id": 3, "finished_at": AT, "result": "pass"}, **kw)

    def test_the_fact_helper_itself_gives_an_envelope_so_the_none_above_is_the_bad_field(self):
        from bifrost import qa
        self.assertIsNotNone(qa.ci_result(self.fact()))


class MapperTicket(unittest.TestCase):
    def test_a_script_ticket_that_is_not_the_ticket_asked_for_is_not_checked_and_names_both(self):
        got = raw("scope", 0, dict(SCOPE_OK, ticket="999"), ticket="1")["event"]
        self.assertEqual(got["result"], "not checked")
        self.assertEqual(got["evidence"], "the script's own ticket '999' is not the ticket asked for '1'")
        self.assertNotIn("extra_files", got)
        self.assertNotIn("changed", got)
        self.assertEqual(said("scope", 1, dict(SCOPE_EXTRA, ticket="999"), ticket="1"), "not checked")
        self.assertEqual(said("scope", 1, dict(SCOPE_EXTRA, ticket="999"), ticket="1712"), "not checked")

    def test_a_script_ticket_of_another_type_or_value_is_not_checked_and_the_same_ticket_as_int_or_str_matches(self):
        for bad in (None, True, 1.5, ["1712"], "", "1712 ", "#1712"):
            self.assertEqual(said("scope", 0, dict(SCOPE_OK, ticket=bad)), "not checked", bad)
        self.assertEqual(said("scope", 0, dict(SCOPE_OK, ticket=1712)), "pass")
        self.assertEqual(said("scope", 0, SCOPE_OK, ticket=1712), "pass")

    def test_a_script_result_with_no_ticket_field_is_compared_with_nothing(self):
        no = {k: v for k, v in SCOPE_OK.items() if k != "ticket"}
        self.assertEqual(said("scope", 0, no, ticket="1"), "pass")
        self.assertEqual(said("test_honesty", 0, HON_OK, ticket="1"), "pass")

    def test_the_ticket_mismatch_gives_no_qa_passed(self):
        from bifrost import qa
        bad = raw("scope", 0, dict(SCOPE_OK, ticket="999"), ticket="1")
        events = [ci(), bad["event"], raw("test_honesty", 0, HON_OK, ticket="1")["event"]]
        self.assertIsNone(qa.verdict("1", NEED, qa.results(events), A, T0))


if __name__ == "__main__":
    unittest.main()
