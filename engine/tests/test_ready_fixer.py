"""Row 1884, piece b: the deterministic fixer repairs FORMAT only and never invents. The real ready.ready_lint and ready_fix.fix_ticket are used."""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import ready, ready_fix, ready_fixer  # noqa: E402
from bifrost.ready_fixer import deterministic_fixer as fixer  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "ready"
GOOD = (FX / "pass_ten.md").read_text()
AP = "\n| AP1 | a point | tests |\nDoD-1 | done | x\n"
CASES = "\n".join("%d. case %d is true | test: tests/test_x.py::test_case_%d" % (i, i, i) for i in range(1, 11))


def facts(body):
    """The information of the five-item section: (size, split, risk, [(statement, test name)]), read with the lint's own regexes."""
    lines = ready.section_lines(body) or []
    f = {}
    for ln in lines:
        m = ready.FIELD.match(ln)
        if m:
            f.setdefault(m.group(1).lower(), []).append(m.group(2).strip(" *_"))
    cases = []
    for ln in lines:
        m = ready.CASE.match(ln)
        if m:
            s, _, t = m.group(1).partition(" | test:")
            cases.append((s.strip(), t.strip()))
    return (f.get("size"), f.get("split"), [x.lower() for x in f.get("risk", [])], cases)


def mk(head="## Five items", size="Size: M", split="Split: one piece", risk="Risk: none", thead="Test cases:", cases=CASES):
    return "**Header: row 9**\n\n%s\n%s\n%s\n%s\n%s\n%s\n\n## Scope\nin: the box\n" % (head, size, split, risk, thead, cases)


class Fixable(unittest.TestCase):
    def check(self, bad, want=GOOD):
        self.assertFalse(ready.ready_lint(bad)[0])
        out = fixer("1", bad, ["x"])
        self.assertEqual(ready.ready_lint(out), (True, 10, []))
        self.assertEqual(facts(out), facts(want))
        self.assertEqual(fixer("1", out, []), out)            # idempotent
        self.assertEqual(ready_fix.dropped(bad, out), [])
        return out

    def test_heading_variants(self):
        for h in ("### Five items", "# Five items", "## Five Items:", "**Five items**", "Five items:", "#### FIVE ITEMS"):
            self.check(mk(head=h))

    def test_size_variants(self):
        for s in ("size: m", "Size - M", "- **Size:** m", "**Size** = M.", "Size M"):
            self.check(mk(size=s))
        self.assertIn("\nSize: M\n", fixer("1", mk(size="Size : M")))      # lint-clean already, spelling normalised

    def test_risk_and_split_variants(self):
        for r in ("Risk - none", "Risk none"):
            self.check(mk(risk=r))
        for r in ("risk: None", "* Risk : NONE"):
            self.assertIn("\nRisk: none\n", fixer("1", mk(risk=r)))
        want = mk(size="Size: L", split="Split: pieces a and b")
        out = self.check(mk(size="Size: L", split="split - pieces a and b"), want)
        self.assertIn("\nSplit: pieces a and b\n", out)
        self.assertIn("Risk: visible UI", fixer("1", mk(risk="risk: Visible ui")))

    def test_case_header_and_markers(self):
        self.check(mk(thead="- test cases"))
        self.check(mk(thead="### Test cases"))              # a heading that cut the section short
        ok = mk(cases=CASES.replace(". case", ") case"))
        self.assertEqual(fixer("1", ok), ok)                  # `1)` is accepted by the lint: left alone
        self.check(mk(cases=re.sub(r"^\d+\. ", "- ", CASES, flags=re.M)))
        self.check(mk(cases=re.sub(r"^(\d+)\. ", r"Case \1: ", CASES, flags=re.M)))

    def test_missing_header_line_is_scaffolding(self):
        self.check(mk(thead="", cases=CASES))

    def test_test_name_elsewhere_in_the_line(self):
        c = CASES.replace(" | test: tests/test_x.py::test_case_3", " (tests/test_x.py::test_case_3)")
        c = c.replace(" | test: tests/test_x.py::test_case_4", "").replace("case 4 is true", "case 4 is true, see test_case_4")
        c = c.replace("| test: tests/test_x.py::test_case_6", "| test: `tests/test_x.py::test_case_6`.")
        out = self.check(mk(cases=c), GOOD.replace("tests/test_x.py::test_case_4", "test_case_4").replace("case 4 is true", "case 4 is true, see test_case_4").replace("case 3 is true", "case 3 is true (tests/test_x.py::test_case_3)"))
        self.assertIn("| test: test_case_4", out)

    def test_crlf_and_blank_line(self):
        bad = mk(head="### Five items", size="Size : m").replace("\n", "\r\n").replace("\r\n\r\n### Five", "\r\n### Five")
        bad = bad.replace("**Header: row 9**\r\n\r\n", "**Header: row 9**\r\n")
        out = self.check(bad)
        self.assertIn("\r\n\r\n## Five items\r\n", out)
        self.assertNotIn("\n\n\n", out)

    def test_outside_section_byte_identical(self):
        bad = "intro  line \t\nAP1 | a\n" + mk(head="### Five items", size="size: m") + "tail   \n"
        out = fixer("1", bad)
        cut = lambda b: (b.split("Five items")[0].rstrip("#\n ").split("\n")[0:2], b[b.index("## Scope"):])
        self.assertEqual(cut(out), cut(bad))
        self.assertTrue(out.endswith("tail   \n"))

    def test_every_added_line_is_structural(self):
        bad = mk(head="Five items:", thead="", cases=CASES)
        out = fixer("1", bad)
        added = [ln for ln in out.split("\n") if ln not in bad.split("\n")]
        self.assertTrue(all(ln in ("## Five items", "Test cases:", "") for ln in added), added)


class Missing(unittest.TestCase):
    def stays_failing(self, bad, code):
        out = fixer("1", bad, [code])
        ok, _, codes = ready.ready_lint(out)
        self.assertFalse(ok)
        self.assertIn(code, codes)
        self.assertEqual(ready_fix.dropped(bad, out), [])
        return out

    def test_no_size_anywhere(self):
        bad = mk(size="")
        self.assertEqual(self.stays_failing(bad, "SIZE"), bad)

    def test_unreadable_or_double_size(self):
        self.stays_failing(mk(size="Size: big"), "SIZE")
        bad = mk(size="Size: M\nsize: S")
        self.assertEqual(self.stays_failing(bad, "SIZE"), bad)

    def test_no_risk_unknown_risk(self):
        self.stays_failing(mk(risk=""), "RISK")
        self.stays_failing(mk(risk="Risk: high"), "RISK")

    def test_size_l_without_split_not_invented(self):
        bad = mk(size="size - L", split="")
        out = self.stays_failing(bad, "SPLIT_L")
        self.assertNotIn("Split:", out)
        self.assertIn("Size: L", out)                      # the formattable part is fixed

    def test_too_few_cases_not_padded(self):
        bad = mk(cases="\n".join(CASES.split("\n")[:4]))
        out = self.stays_failing(bad, "CASES_COUNT")
        self.assertEqual(len([x for x in out.split("\n") if re.match(r"^\d+\. ", x)]), 4)

    def test_case_without_a_test_name_is_not_named(self):
        c = CASES.replace(" | test: tests/test_x.py::test_case_7", "")
        out = self.stays_failing(mk(cases=c), "CASE_TEST")
        self.assertIn("\n7. case 7 is true\n", out)

    def test_ambiguous_two_names_not_guessed(self):
        c = CASES.replace(" | test: tests/test_x.py::test_case_2", " tests/a.py::A::test_one and tests/b.py::B::test_two")
        out = self.stays_failing(mk(cases=c), "CASE_TEST")
        self.assertIn("test_two\n", out)
        self.assertNotIn("test_two |", out)

    def test_free_text_tail_not_rewritten(self):
        c = CASES.replace("| test: tests/test_x.py::test_case_2", "| test: the second one")
        self.stays_failing(mk(cases=c), "CASE_TEST")

    def test_no_section_and_part_and_hold_stay(self):
        for bad, code in (("just text\nSize: M\n", "NO_SECTION"), (GOOD.replace("Risk: none", "Risk: none\n### Part 1"), "PART_SECTION"),
                          (GOOD.replace("Split: one piece", "Split: on hold until later"), "HOLD_TEXT")):
            self.assertEqual(self.stays_failing(bad, code), bad)


class Hostile(unittest.TestCase):
    def test_wrong_types_never_raise(self):
        for b in (None, 5, b"x", ["a"], {}):
            self.assertIs(fixer("1", b, []), b)
        self.assertEqual(fixer(None, "", None), "")
        self.assertEqual(fixer("1", GOOD, 7), GOOD)

    def test_huge_unicode_and_noise(self):
        huge = "x" * (ready_fixer.MAX_CHARS + 1)
        self.assertIs(fixer("1", huge), huge)
        big = (mk(head="### Five items", size="Size : m") + "☃ \u0000 |||| test: \n" * 20000)
        out = fixer("1", big)
        self.assertEqual(fixer("1", out), out)
        for b in ("", "\n\n", "## Five items", "## Five items\nTest cases:", "☃" * 100, "|" * 5000 + " test:" * 2000):
            self.assertEqual(fixer("1", fixer("1", b)), fixer("1", b))

    def test_two_sections_unchanged(self):
        bad = mk(size="Size : m") + "\n### Five items\nSize: S\n"
        self.assertEqual(fixer("1", bad), bad)

    def test_section_in_a_code_fence_unchanged(self):
        bad = "text\n```\n### Five items\nSize : m\n```\n"
        self.assertEqual(fixer("1", bad), bad)
        bad2 = mk(size="Size : m").replace("Test cases:", "Test cases:\n```\ncode\n```")
        self.assertEqual(fixer("1", bad2), bad2)

    def test_no_invention_property(self):
        """Over many degraded bodies every output word was already in the input, apart from the structural lines."""
        import itertools
        heads = ("## Five items", "### Five items", "Five items:")
        sizes = ("Size: M", "size - m", "")
        risks = ("Risk: none", "risk - None", "Risk: ?")
        for h, s, r, t in itertools.product(heads, sizes, risks, ("Test cases:", "- test cases", "")):
            bad = mk(head=h, size=s, risk=r, thead=t, cases=CASES.replace(". case", ") case"))
            out = fixer("1", bad)
            words = set(re.findall(r"\w+", bad.lower())) | {"five", "items", "test", "cases", "size", "split", "risk"}
            self.assertTrue(set(re.findall(r"\w+", out.lower())) <= words | set("abcdefghijklmnopqrstuvwxyz0123456789"))
            self.assertEqual(ready_fix.dropped(bad, out), [])
            self.assertEqual(fixer("1", out), out)


class ReviewRound1(unittest.TestCase):
    def five(self, case5):
        c = CASES.split("\n")[:4] + ["5. " + case5]
        return mk(cases="\n".join(c))

    def test_prose_tokens_are_not_test_names(self):
        for prose in ("the system is test_driven end to end", "see `test_foo` in code span", "link http://x.com/test_page works",
                      "ends with tests/x.py::T::test_y but not a test ref", "uses file_test_helper.py::Foo",
                      "mixed path tests/a.py::test_b and bare test_c"):
            bad = self.five(prose)
            out = fixer("1", bad)
            self.assertEqual(out, bad, prose)
            self.assertIn("CASE_TEST", ready.ready_lint(out)[2])

    def test_clear_reference_at_the_end_is_still_named(self):
        for line, name in (("case five tests/x.py::T::test_y", "tests/x.py::T::test_y"), ("case five (test_five).", "test_five")):
            out = fixer("1", self.five(line))
            self.assertIn("| test: " + name, out)
            self.assertEqual(ready.ready_lint(out), (True, 5, []))

    def test_notes_bullets_are_not_cases(self):
        c = "\n".join(CASES.split("\n")[:3])
        bad = mk(cases=c + "\nNotes:\n- run test_one nightly\n- see test_two")
        self.assertEqual(fixer("1", bad), bad)
        self.assertEqual(ready.ready_lint(fixer("1", bad))[1], 3)
        bad2 = mk(cases=c + "\n\n- run test_one\n- see test_two")
        self.assertEqual(fixer("1", bad2), bad2)

    def test_no_header_prose_bullet_is_not_made_a_case(self):
        four = "\n".join("- case %d | test: tests/test_x.py::test_c%d" % (i, i) for i in range(1, 5))
        bad = mk(thead="", cases="- not a case but mentions test_n1\n" + four)
        self.assertEqual(fixer("1", bad), bad)
        self.assertNotIn("test: test_n1", fixer("1", bad))

    def test_bullet_without_its_own_tail_stays_under_a_header(self):
        bullets = "- a | test: tests/t.py::test_a\n- b mentions test_b\n- c | test: tests/t.py::test_c"
        out = fixer("1", mk(cases=bullets))
        self.assertIn("\n- b mentions test_b\n", out)
        self.assertNotIn("test: test_b", out)

    def test_whitespace_bombs_are_fast(self):
        import time
        n = 990000
        for bad in ("Five items\n-" + " " * n + "x", "## Five items\n-" + " " * n + "x", "## Five items\nSize:" + " " * n, "## Five items\n" + " " * n,
                    "## Five items\nTest cases:\n1." + " " * n + "|" * 10):
            t = time.time()
            for _ in range(3):
                fixer("1", bad, [])
            self.assertLess(time.time() - t, 2.0)

    def test_fields_outside_the_section_stay_byte_identical(self):
        around = "Size - M\nRisk - None\nsplit : x\n"
        bad = around + mk(size="Size - M", risk="Risk - None") + around
        out = fixer("1", bad)
        self.assertTrue(out.startswith(around))
        self.assertTrue(out.endswith(around))
        self.assertEqual(out.count("Size - M"), 2)
        self.assertEqual(out.count("Risk - None"), 2)
        self.assertEqual(ready.ready_lint(out), (True, 10, []))


class ReviewRound2(unittest.TestCase):
    def five(self, case5):
        return mk(cases="\n".join(CASES.split("\n")[:4] + ["5. " + case5]))

    def test_two_different_names_in_one_line_not_guessed(self):
        for prose in ("covers test_a and test_b", "the cases are test_a, test_b", "covers test_x -- test_y"):
            bad = self.five(prose)
            self.assertEqual(fixer("1", bad), bad, prose)
        out = fixer("1", self.five("covers test_x then test_x"))        # the same name twice is one name
        self.assertIn("| test: test_x", out)

    def test_many_lines_returned_unchanged_and_fast(self):
        import time
        for bad in ("\n" * 1000000, "## Five items\n" + "-\n" * 500000, mk(size="Size : m") + "x\n" * 25000):
            t = time.time()
            for _ in range(3):
                self.assertEqual(fixer("1", bad, []), bad)
            self.assertLess(time.time() - t, 2.0)

    def test_bullets_after_a_gap_are_not_cases(self):
        c = "\n".join(CASES.split("\n")[:3])
        tail = "- a | test: tests/t.py::test_a\n- b | test: tests/t.py::test_a"
        for sep in ("\n\n", "\nNotes:\n"):
            bad = mk(cases=c + sep + tail)
            self.assertEqual(fixer("1", bad), bad)

    def test_a_very_long_case_line_is_left_as_is(self):
        bad = self.five("x" * 2500 + " test_five")
        self.assertEqual(fixer("1", bad), bad)


class EndToEnd(unittest.TestCase):
    def run_fix(self, bad, fx=fixer, **kw):
        calls = []

        def write(ticket, new, expected_sha):
            calls.append(("write", expected_sha, new))
            return True
        out = ready_fix.fix_ticket("1884", bad, fixer=fx, lint=ready.ready_lint, write_body=write, keep=lambda t, o, s, n=None, k=None: calls.append(("keep", s)) if k is None else None,
                                   restamp=lambda t, h: calls.append(("restamp", h)), escalate=lambda *a: calls.append(("escalate",)), stage=0, **kw)
        return out, calls

    def test_degraded_body_is_fixed_written_once_and_restamped(self):
        bad = mk(head="### Five items", size="Size : m", risk="Risk - None", thead="- test cases", cases=CASES.replace(". case", ") case")) + AP
        out, calls = self.run_fix(bad)
        self.assertEqual((out["state"], out["tries"], out["wrote"], out["restamped"]), ("fixed", 1, True, True))
        self.assertEqual([c[0] for c in calls], ["keep", "write", "restamp"])
        self.assertEqual(calls[1][1], ready_fix.sha_of(bad))
        self.assertEqual(ready.ready_lint(calls[1][2])[0], True)
        self.assertEqual(calls[2][1], ready.five_items_hash(calls[1][2]))
        self.assertIn(AP, calls[1][2])

    def test_missing_fact_retries_then_escalates_and_writes_nothing(self):
        bad = mk(size="") + AP
        out, calls = self.run_fix(bad)
        self.assertEqual((out["state"], out["tries"], out["wrote"], out["restamped"], out["escalated"]), ("escalated", 3, False, False, True))
        self.assertEqual([c[0] for c in calls], ["keep", "escalate"])

    def test_compliant_body_never_reaches_the_fixer(self):
        seen = []
        out, _ = self.run_fix(GOOD, fx=lambda *a: seen.append(a) or a[1])
        self.assertEqual((out["state"], seen), ("untouched", []))


if __name__ == "__main__":
    unittest.main()
