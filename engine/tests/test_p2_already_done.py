"""P2 R3 (ticket 1810): at Build hour 0, when every named test already passes, the sweep says "already done: check main" to Jarvis.
The 1460 and 1708 fixtures are the named test ids from the bodies of clark-plan#1460 and #1708 (the donechecks-23-11 files were not found), every one with result "pass"."""
import unittest

from bifrost import build_progress as bp

NAMED_1460 = [
    "tests/test_tpl_callout_1460.py::test_published_file_has_no_not_shown_tag",
    "tests/test_tpl_callout.py::Page::test_edit_tags_the_hidden_part_in_the_ticket_words_and_view_has_no_tag",
]
NAMED_1708 = ["tests/test_ask_index_page_1366.py::Page.test_note_is_one_size_smaller_than_the_folder_name_and_the_row_is_no_taller_when_it_fits"]
NAMED = ["tests/test_x.py::test_a", "tests/test_x.py::test_b", "tests/test_x.py::test_c"]


def run(named, results, hour=0, history=()):
    return bp.step(hour, list(history), bp.passing(named, results), total=len(set(named)))


class Hour0(unittest.TestCase):
    def test_every_named_test_passing_at_hour_0_is_already_done(self):
        got = run(NAMED, {t: "pass" for t in NAMED})
        self.assertEqual((got["action"], got["count"]), ("already_done", 3))

    def test_some_failing_at_hour_0_stays_a_baseline(self):
        self.assertEqual(run(NAMED, {NAMED[0]: "pass", NAMED[1]: "fail"})["action"], "baseline")
        self.assertEqual(run(NAMED, {})["action"], "baseline")
        self.assertEqual(bp.step(0, [], 0)["action"], "baseline")          # no total given: unchanged

    def test_after_hour_0_the_flag_never_fires(self):
        allpass = {t: "pass" for t in NAMED}
        self.assertEqual(run(NAMED, allpass, 2, [3])["action"], "keep")
        self.assertEqual(run(NAMED, allpass, 5, [3])["action"], "stop")
        self.assertEqual(run(NAMED, allpass, 3, [])["action"], "baseline")  # no history: old baseline path, not the flag

    def test_unread_results_are_not_already_done(self):
        self.assertEqual(run(NAMED, None)["action"], "not checked")
        self.assertEqual(run([], {NAMED[0]: "pass"})["action"], "not checked")
        for bad in (0, -1, 2.5, True, "3", None):
            self.assertNotEqual(bp.step(0, [], 3, total=bad)["action"], "already_done")


class Shapes(unittest.TestCase):
    def test_a_1460_shaped_input_is_flagged_at_hour_0(self):
        self.assertEqual(run(NAMED_1460, {t: "pass" for t in NAMED_1460})["action"], "already_done")

    def test_a_1708_shaped_input_is_flagged_at_hour_0(self):
        self.assertEqual(run(NAMED_1708, {t: "pass" for t in NAMED_1708})["action"], "already_done")


class Note(unittest.TestCase):
    def test_the_note_says_check_main_and_goes_to_jarvis(self):
        got = bp.already_done_note(1810)
        self.assertEqual(got["text"], "already done: check main")
        self.assertEqual(got["to"], ["Jarvis"])
        self.assertEqual(got["ticket"], 1810)


if __name__ == "__main__":
    unittest.main()
