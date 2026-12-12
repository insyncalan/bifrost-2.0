"""Row 2319 AP7 / DoD-7: a real mixed body (the DoD block of clark-plan #2319 itself: 7 test ids and 1 NOT CHECKABLE HERE line with a parenthetical, copied as it stands on the ticket)
keeps its 7 ids through qa_named.dod_scan and exit_facts._named; the marked line is listed as skipped (unchecked), never an id and never a pass. Pure: no network, no git."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from bifrost import qa_named  # noqa: E402
import exit_facts  # noqa: E402

BODY = """DoD-1 | AP1: exit_facts skips a NOT CHECKABLE HERE line. | engine/tests/test_g11_dod_skip_unchecked.py::test_named_skips_and_reports
DoD-2 | AP2: qa_named skips it too. | engine/tests/test_g11_dod_skip_unchecked.py::test_marked_line_is_skipped_and_unchecked
DoD-3 | AP3: an id over 300 characters is skipped, not fatal. | engine/tests/test_g11_dod_skip_unchecked.py::test_300_kept_301_skipped
DoD-4 | AP4: skipped lines are listed and never counted as passed. | engine/tests/test_g11_dod_skip_unchecked.py::test_driver_never_passes_with_unchecked
DoD-5 | AP5: any other bad shape still fails. | engine/tests/test_g11_dod_skip_unchecked.py::test_lower_case_marker_and_marker_in_id_are_not_skipped
DoD-6 | AP6: only skipped lines is still no named tests. | engine/tests/test_g11_dod_skip_unchecked.py::test_only_skipped_lines_is_not_checked
DoD-7 | AP7: a real mixed body keeps its ids. | engine/tests/test_g11_dod_skip.py::test_a_real_mixed_body_keeps_its_ids
DoD-8 | AP8: a live dry junit tick no longer refuses those rows. | NOT CHECKABLE HERE (live dry tick on the tower, shown by the lead)"""
IDS = [
    "engine/tests/test_g11_dod_skip_unchecked.py::test_named_skips_and_reports",
    "engine/tests/test_g11_dod_skip_unchecked.py::test_marked_line_is_skipped_and_unchecked",
    "engine/tests/test_g11_dod_skip_unchecked.py::test_300_kept_301_skipped",
    "engine/tests/test_g11_dod_skip_unchecked.py::test_driver_never_passes_with_unchecked",
    "engine/tests/test_g11_dod_skip_unchecked.py::test_lower_case_marker_and_marker_in_id_are_not_skipped",
    "engine/tests/test_g11_dod_skip_unchecked.py::test_only_skipped_lines_is_not_checked",
    "engine/tests/test_g11_dod_skip.py::test_a_real_mixed_body_keeps_its_ids",
]


class RealBody(unittest.TestCase):
    def test_a_real_mixed_body_keeps_its_ids(self):
        ids, skipped = qa_named.dod_scan(BODY)
        self.assertEqual(ids, IDS)
        self.assertEqual(len(skipped), 1)
        self.assertIn("NOT CHECKABLE HERE", skipped[0]["why"])
        un = []
        self.assertEqual(exit_facts._named(BODY, un), [i.replace("engine/tests/", "tests/", 1) for i in IDS])
        self.assertEqual(len(un), 1)
        self.assertNotIn("DoD-8", " ".join(ids))


if __name__ == "__main__":
    unittest.main()
