"""P4 Ready check lint, part 1 (no engine wiring): the five-item section is linted, hashed, and the assessment record has a fixed shape.
15 fixture bodies under tests/fixtures/ready/ (EXPECTED.tsv: pass, or the one failing code). Engine wiring waits for P2 (skipped tests below)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import lint, ready  # noqa: E402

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


class NeedsP2(unittest.TestCase):
    """TODO: engine wiring. These need the P2 engine (transitions); skipped with that reason and nothing else."""

    @unittest.skip("needs P2")
    def test_todo_body_edit_in_stage_1_moves_the_ticket_to_state_0(self):
        raise AssertionError("TODO: BODY_CHANGED in stage 1 -> 0 Backlog, both checks run again")

    @unittest.skip("needs P2")
    def test_todo_body_edit_in_stage_2_to_4_is_body_changed_in_flight_escalated(self):
        raise AssertionError("TODO: BODY_CHANGED_IN_FLIGHT -> ESCALATED (Jarvis, Wanda), same state, no reset")

    @unittest.skip("needs P2")
    def test_todo_failing_items_go_to_a_ticket_comment_via_dume(self):
        raise AssertionError("TODO: READY_CHECK_FAILED -> failing items as a Dum-E comment, body untouched")


if __name__ == "__main__":
    unittest.main()
