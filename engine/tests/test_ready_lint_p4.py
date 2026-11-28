"""P4 Ready check lint, part 1 (no engine wiring): the five-item section is linted, hashed, and the assessment record has a fixed shape.
15 fixture bodies under tests/fixtures/ready/ (EXPECTED.tsv: pass, or the one failing code). Part 2 (the Wiring tests below) runs the real decider."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import decider, lint, ready, ready_wiring as wiring  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "ready"
EXPECTED = [ln.split("\t") for ln in (FIX / "EXPECTED.tsv").read_text().splitlines()]


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


class Fixtures(unittest.TestCase):
    def test_there_are_fifteen_bodies(self):
        self.assertEqual(len(EXPECTED), 15)
        self.assertEqual(len({n for n, _ in EXPECTED}), 15)

    def test_each_body_gives_its_one_expected_result_twice(self):
        for name, want in EXPECTED:
            a, b = ready.ready_lint(read(name)), ready.ready_lint(read(name))
            self.assertEqual(a, b, name)
            codes = [f["code"] for f in a["failures"]]
            self.assertEqual(codes, [] if want == "pass" else [want], name)
            self.assertEqual(a["ok"], want == "pass", name)

    def test_the_case_count_rule_is_five_to_ten_and_each_case_names_its_test(self):
        """W4-1: 5 and 10 pass, 4 and 11 are refused (CASES_COUNT); a case with no named test is refused (CASE_TEST)."""
        base = read("01_pass_m.md")
        head, _, rest = base.partition("Test cases:\n")
        tail = rest[rest.index("\n## Scope"):]

        def with_cases(n):
            return head + "Test cases:\n" + "\n".join("%d. case %d is true | test: tests/test_x.py::test_case_%d" % (i, i, i) for i in range(1, n + 1)) + "\n" + tail
        for n, ok in ((4, False), (5, True), (10, True), (11, False)):
            r = ready.ready_lint(with_cases(n))
            self.assertEqual((r["ok"], r["cases"], [f["code"] for f in r["failures"]]), (ok, n, [] if ok else ["CASES_COUNT"]), n)
        self.assertEqual([f["code"] for f in ready.ready_lint(with_cases(5).replace(" | test: tests/test_x.py::test_case_3", ""))["failures"]], ["CASE_TEST"])

    def test_result_shape(self):
        r = ready.ready_lint(read("01_pass_m.md"))
        self.assertEqual(set(r), {"ok", "hash", "failures", "size", "risk", "cases"})
        self.assertRegex(r["hash"], r"^v[0-9a-f]{8}$")
        self.assertEqual((r["size"], r["risk"], r["cases"]), ("M", "none", 10))

    def test_failures_name_the_item_and_say_what_is_wrong(self):
        for name, want in EXPECTED:
            for f in ready.ready_lint(read(name))["failures"]:
                self.assertEqual(set(f), {"code", "item", "text"})
                self.assertIn(f["item"], (1, 2, 3, 4, 0))
                self.assertTrue(f["text"])

    def test_risk_list_is_the_design_list(self):
        self.assertEqual(ready.RISKS, ("visible UI", "data", "security", "none"))
        self.assertEqual(ready.SIZES, ("S", "M", "L"))


class Hash(unittest.TestCase):
    B = read("01_pass_m.md")

    def test_unhashed_text_does_not_change_it(self):
        h = lint.ready_hash(self.B)
        self.assertRegex(h, r"^v[0-9a-f]{8}$")
        for a, b in (("row 9", "row 10"), ("in: the box", "in: the box and more"), ("the spec", "another spec")):
            self.assertEqual(lint.ready_hash(self.B.replace(a, b)), h, a)
        self.assertEqual(lint.ready_hash("preamble line\n" + self.B + "\n## Review\nREVIEW APPROVE Al v12345678\n"), h)

    def test_whitespace_does_not_change_it(self):
        h = lint.ready_hash(self.B)
        self.assertEqual(lint.ready_hash(self.B.replace("\n", "  \r\n")), h)
        self.assertEqual(lint.ready_hash(self.B.replace("Size: M", "Size:   M")), h)

    def test_any_change_inside_the_section_changes_it(self):
        h = lint.ready_hash(self.B)
        for a, b in (("Size: M", "Size: S"), ("Risk: none", "Risk: data"), ("Split: one piece", "Split: two pieces"),
                     ("case 3 is true", "case 3 is false"), ("test_case_4", "test_case_44")):
            self.assertNotEqual(lint.ready_hash(self.B.replace(a, b)), h, a)

    def test_no_section_hashes_empty_and_is_stable(self):
        b = read("03_fail_no_section.md")
        self.assertEqual(lint.ready_hash(b), lint.ready_hash(b))
        self.assertEqual(lint.ready_hash(b), lint.ready_hash("anything\n"))

    def test_legacy_hash_paths_are_gone(self):
        self.assertFalse(hasattr(lint, "legacy_points_hash"))

    def test_hash_in_lint_result_is_the_section_hash(self):
        self.assertEqual(ready.ready_lint(self.B)["hash"], lint.ready_hash(self.B))

    def test_five_item_change_helper(self):
        self.assertTrue(ready.five_items_changed(self.B, self.B.replace("Size: M", "Size: S")))
        self.assertFalse(ready.five_items_changed(self.B, self.B.replace("row 9", "row 10")))


class Assessment(unittest.TestCase):
    H = "v1a2b3c4d"

    def rec(self, **kw):
        a = dict(row=1700, hash=self.H, verdict="pass", items=[{"item": i, "ok": True, "note": ""} for i in (1, 2, 3, 4)],
                 model="sonnet", at="26-11-2026 23:59")
        a.update(kw)
        return ready.assessment_result(**a)

    def test_shape(self):
        r = self.rec()
        self.assertEqual(r["event"], "READY_ASSESSMENT_RESULT")
        self.assertEqual(set(r), {"event", "row", "hash", "verdict", "items", "model", "at"})
        self.assertEqual(r["hash"], self.H)

    def test_bad_records_are_refused(self):
        for kw in (dict(verdict="maybe"), dict(hash="1a2b3c4d"), dict(row="x"), dict(items=[{"item": 9, "ok": True, "note": ""}]),
                   dict(items=[{"item": 1, "ok": "yes", "note": ""}]), dict(verdict="pass", items=[{"item": 1, "ok": False, "note": "no"}])):
            with self.assertRaises(ValueError, msg=str(kw)):
                self.rec(**kw)

    def test_fail_needs_a_failing_item(self):
        with self.assertRaises(ValueError):
            self.rec(verdict="fail")
        r = self.rec(verdict="fail", items=[{"item": 3, "ok": False, "note": "case 2 is vague"}])
        self.assertEqual(r["verdict"], "fail")

    def test_the_call_is_stubbed_and_makes_no_network_call(self):
        with self.assertRaises(NotImplementedError):
            ready.assess(read("01_pass_m.md"), row=1)
        got = ready.assess(read("01_pass_m.md"), row=1, runner=lambda body: dict(verdict="pass", items=[{"item": 1, "ok": True, "note": ""}]),
                           now="26-11-2026 23:59")
        self.assertEqual(got["hash"], lint.ready_hash(read("01_pass_m.md")))
        self.assertEqual(got["event"], "READY_ASSESSMENT_RESULT")


class Wiring(unittest.TestCase):
    """P4 part 2 (engine wiring): bifrost/ready_wiring.py turns a body into the events the engine (decide.mjs, run for real here) decides on. Needs node (the pinned one) like the other decider tests."""

    def at(self, stage, work="active"):
        return {"state": stage, "work": work, "done_check_failed": False}

    def test_a_passing_body_is_READY_CHECK_PASSED_with_its_hash_and_the_engine_locks_it(self):
        body = read("01_pass_m.md")
        ev, order = wiring.check_events(body)
        self.assertEqual((ev, order), ({"type": "READY_CHECK_PASSED", "hash": lint.ready_hash(body)}, None))
        got = decider.decide(self.at("0"), ev)
        self.assertEqual((got["ok"], got["state"]["state"], got["effects"]), (True, "1", {"lock": "five_item_hash"}))

    def test_todo_body_edit_in_stage_1_moves_the_ticket_to_state_0(self):
        old = read("01_pass_m.md")
        new = old.replace("Size: M", "Size: S")
        self.assertNotEqual(lint.ready_hash(old), lint.ready_hash(new))
        ev = wiring.body_edit_event("1", old, new)
        self.assertEqual(ev, {"type": "BODY_CHANGED"})
        got = decider.decide(self.at("1"), ev)
        self.assertEqual((got["ok"], got["state"]["state"]), (True, "0"))                       # back to Backlog: both checks run again on the next body
        self.assertEqual(wiring.check_events(new)[0]["hash"], lint.ready_hash(new))              # and the new body is checked on its own hash

    def test_todo_body_edit_in_stage_2_to_4_is_body_changed_in_flight_escalated(self):
        old = read("01_pass_m.md")
        new = old.replace("Size: M", "Size: S")
        for stage in ("2", "3", "4", "4R"):
            ev = wiring.body_edit_event(stage, old, new)
            self.assertEqual(ev, {"type": "BODY_CHANGED_IN_FLIGHT"}, stage)
            got = decider.decide(self.at(stage), ev)
            self.assertEqual((got["ok"], got["state"]["state"], got["state"]["work"], got["effects"]["to"], got["effects"]["no_reset"]), (True, stage, "escalated", ["Jarvis", "Wanda"], True), stage)

    def test_an_edit_outside_the_five_items_is_no_event_in_any_stage(self):
        old = read("01_pass_m.md")
        new = old + "\n\nA later note outside the section.\n"
        self.assertEqual(lint.ready_hash(old), lint.ready_hash(new))
        for stage in ("0", "1", "2", "3", "4", "4R", "5"):
            self.assertIsNone(wiring.body_edit_event(stage, old, new), stage)
        self.assertIsNone(wiring.body_edit_event("1", old, old))

    def test_todo_failing_items_go_to_a_ticket_comment_via_dume(self):
        bad = read("11_fail_case_no_test.md")
        ev, order = wiring.check_events(bad, ticket="1712")
        res = ready.ready_lint(bad)
        self.assertEqual(ev["type"], "READY_CHECK_FAILED")
        self.assertEqual(ev["failing_items"], [{"code": f["code"], "item": f["item"], "text": f["text"]} for f in res["failures"]])
        self.assertEqual((order["op"], order["target"], sorted(order["payload"])), ("issue.comment", "1712", ["body"]))
        for f in res["failures"]:
            self.assertIn(f["text"], order["payload"]["body"])                                    # every failing item is in the comment, in the words of the lint
        self.assertIn(res["hash"], order["payload"]["body"])
        got = decider.decide(self.at("0"), ev)
        self.assertEqual((got["ok"], got["state"]["state"], got["effects"]), (True, "0", {"comment": "failing_items"}))      # stays in 0; the body itself is never edited
        self.assertEqual(wiring.check_events(bad, ticket="1712")[1]["key"], order["key"])        # same body, same order key: a retry never posts twice

    def test_a_null_body_is_an_empty_body_not_a_crash(self):
        """GitHub sends null for an empty issue body (Jarvis read of PR 31, 27-11)."""
        ev, order = wiring.check_events(None, ticket="1712")
        self.assertEqual(ev["type"], "READY_CHECK_FAILED")
        self.assertEqual([f["code"] for f in ev["failing_items"]], ["NO_SECTION"])
        self.assertEqual(order["op"], "issue.comment")
        self.assertEqual(wiring.check_events(None, ticket="1712"), wiring.check_events("", ticket="1712"))
        self.assertIsNone(wiring.body_edit_event("1", None, ""))                               # null and empty are the same body: no event
        self.assertEqual(wiring.body_edit_event("1", None, read("01_pass_m.md")), {"type": "BODY_CHANGED"})
        self.assertEqual(wiring.body_edit_event("2", read("01_pass_m.md"), None), {"type": "BODY_CHANGED_IN_FLIGHT"})

    def test_a_failing_body_without_a_ticket_number_is_refused(self):
        with self.assertRaises(ValueError):
            wiring.check_events(read("03_fail_no_section.md"), ticket=None)


if __name__ == "__main__":
    unittest.main()
