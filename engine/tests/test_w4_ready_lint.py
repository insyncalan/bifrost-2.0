"""W4: the Ready lint holds the five items of Stage 0 -> 1 (size, split, 5 to 10 test cases each naming its test, risk) and returns the section hash."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import ready  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "ready"


def body(name):
    return (FX / name).read_text()


class ReadyLint(unittest.TestCase):
    def test_five_and_ten_cases_pass(self):
        self.assertEqual(ready.ready_lint(body("pass_five_ui.md")), (True, 5, []))
        self.assertEqual(ready.ready_lint(body("pass_ten.md")), (True, 10, []))

    def test_four_and_eleven_cases_fail_on_count(self):
        self.assertEqual(ready.ready_lint(body("fail_four.md")), (False, 4, ["CASES_COUNT"]))
        self.assertEqual(ready.ready_lint(body("fail_eleven.md")), (False, 11, ["CASES_COUNT"]))

    def test_case_without_a_named_test_fails(self):
        self.assertEqual(ready.ready_lint(body("fail_case_no_test.md")), (False, 6, ["CASE_TEST"]))

    def test_missing_size_and_risk_fail(self):
        self.assertEqual(ready.ready_lint(body("fail_no_size_no_risk.md")), (False, 5, ["SIZE", "RISK"]))

    def test_risk_outside_the_list_fails(self):
        bad = body("pass_ten.md").replace("Risk: none", "Risk: probably fine")
        self.assertEqual(ready.ready_lint(bad), (False, 10, ["RISK"]))

    def test_l_needs_a_split_note_and_no_part_sections(self):
        self.assertEqual(ready.ready_lint(body("fail_l_no_split.md")), (False, 5, ["SPLIT_L"]))
        parted = body("pass_ten.md").replace("Test cases:", "## Part 2\nTest cases:")
        self.assertIn("PART_SECTION", ready.ready_lint(parted)[2])

    def test_no_section_fails_and_hashes_to_none(self):
        self.assertEqual(ready.ready_lint("just text"), (False, 0, ["NO_SECTION"]))
        self.assertIsNone(ready.five_items_hash("just text"))

    def test_hash_same_body_same_hash_and_only_the_section_counts(self):
        b = body("pass_ten.md")
        self.assertEqual(ready.five_items_hash(b), ready.five_items_hash(b))
        self.assertEqual(ready.five_items_hash(b), ready.five_items_hash(b.replace("in: the box", "in: something else").replace("the spec", "a new source")))
        self.assertNotEqual(ready.five_items_hash(b), ready.five_items_hash(b.replace("Size: M", "Size: S")))

    def _with(self, extra, where="in"):
        b = body("pass_ten.md")
        if where == "in":
            return b.replace("Risk: none", "Risk: none\n" + extra)
        return b.replace("in: the box", "in: the box " + extra)

    def test_hold_words_in_the_five_items_fail_ready(self):
        self.assertEqual(ready.ready_lint(self._with("Note: this ticket is on hold")), (False, 10, ["HOLD_TEXT"]))

    def test_each_hold_phrase_is_found_case_insensitively(self):
        for phrase in ("on hold", "ON  HOLD", "On Hold", "hold until X", "Hold  Until the spec", "blocked until the spec lands", "BLOCKED  UNTIL x", "NO BUILD", "no build", "No Build"):
            self.assertEqual(ready.ready_lint(self._with("Note: " + phrase))[2], ["HOLD_TEXT"], phrase)

    def test_a_bare_hold_or_a_word_that_contains_hold_does_not_fail(self):
        for word in ("hold", "hold the line", "hold on a second", "holder", "threshold", "withhold", "upholds", "no builder"):
            self.assertEqual(ready.ready_lint(self._with("Note: " + word)), (True, 10, []), word)

    def test_hold_text_outside_the_five_items_is_ignored(self):
        self.assertEqual(ready.ready_lint(self._with("on hold, NO BUILD", "out")), (True, 10, []))

    def test_the_existing_seven_codes_are_unchanged_and_the_new_one_is_listed(self):
        self.assertEqual(ready.ready_lint("just text"), (False, 0, ["NO_SECTION"]))
        self.assertEqual(ready.ready_lint(body("fail_no_size_no_risk.md")), (False, 5, ["SIZE", "RISK"]))
        self.assertEqual(ready.HOLD_TEXT, "HOLD_TEXT")
        self.assertIn("HOLD_TEXT", ready.ready_lint.__doc__)
        for c in ("NO_SECTION", "SIZE", "PART_SECTION", "SPLIT_L", "CASES_COUNT", "CASE_TEST", "RISK"):
            self.assertIn(c, ready.ready_lint.__doc__)


if __name__ == "__main__":
    unittest.main()
