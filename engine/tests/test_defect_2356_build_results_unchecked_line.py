"""Row 2356: tools/build_results.py no longer drops a ticket whose DoD has lines marked NOT CHECKABLE HERE (every ticket ends with its live paste line, so on the tower all tickets were dropped: entries=0).
Such a ticket gets its entry for the tests it names, with "unchecked": <n marker lines> and one UNCHECKED line; a skipped line is never named and never passed. The marker alone does not change the exit code;
a DoD id over 300 characters, no named test, no body, no junit file and every other cause stay NOT CHECKED with no entry (exit 2). Fakes only (the rig of row 3a)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
from test_g11_v1_n3a_build_results import Base, BODY, GOOD, SINCE, junit_text, build_results, row  # noqa: E402
from bifrost import sweep_readers  # noqa: E402

LIVE = "DoD-6 | AP6: Live check by Jarvis after the merge. | NOT CHECKABLE HERE (live logs on the tower; Jarvis pastes them after the merge)\n"
MARKED = BODY + LIVE
LONG = "DoD-7 | AP7: too long | engine/tests/test_n3a_fix.py::A::" + "t" * 300 + "\n"
EV = {"event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE}
UNCHECKED_LINE = "UNCHECKED: ticket 10: 1 line(s) marked NOT CHECKABLE HERE, entry written for 3 named test(s)"


class Marked(Base):
    def setUp(self):
        super().setUp()
        self.events([dict(EV, ticket="10"), dict(EV, ticket="11")])
        self.bodies({"10": MARKED, "11": BODY})
        self.junit(junit_text(GOOD))
        self.rows = {"10": row(), "11": row()}

    def go(self, extra=(), rows=None):
        return self.run_tool(list(extra), rows=rows or self.rows)

    def test_a_marked_line_does_not_drop_the_ticket(self):      # AP1
        rc, lines = self.go()
        self.assertEqual(lines[-1], "build_results tickets=2 entries=2 not_checked=0 written=-", lines)
        self.assertEqual(self.not_checked(lines, "10"), [], lines)

    def test_the_entry_names_only_checked_tests_and_counts_the_unchecked(self):      # AP2
        rc, lines = self.go(self.write_args())
        ent = self.made()
        self.assertEqual(ent["10"]["unchecked"], 1)
        self.assertNotIn("unchecked", ent["11"])
        self.assertEqual(ent["10"]["named"], ent["11"]["named"])      # the marker line is not a named test
        self.assertEqual(len(ent["10"]["named"]), 3)
        self.assertEqual(sorted(ent["10"]["results"]), sorted(ent["10"]["named"]))      # nothing for the skipped line, so never counted as passed
        self.assertEqual([x for x in lines if x.startswith("UNCHECKED")], [UNCHECKED_LINE], lines)

    def test_only_the_marker_keeps_rc_0_and_the_other_causes_keep_rc_2(self):      # AP3
        rc, lines = self.go()
        self.assertEqual(rc, 0, lines)
        cases = {
            "over 300 characters": MARKED + LONG,
            "no named test": "x\n" + LIVE,
            "no body": None,
        }
        for why, body in cases.items():
            self.bodies({"10": body, "11": BODY} if body is not None else {"11": BODY})
            rc, lines = self.go(self.write_args())
            self.assertEqual(rc, 2, (why, lines))
            self.assertEqual(len(self.not_checked(lines, "10")), 1, (why, lines))
            self.assertNotIn("10", self.made(), why)      # no entry
            self.assertIn("11", self.made(), why)      # the other ticket still writes
        os.unlink(os.path.join(self.runs, "%s-%s" % ("804", "a" * 8), "junit.xml"))      # no junit file
        self.bodies({"10": MARKED, "11": BODY})
        rc, lines = self.go()
        self.assertEqual(rc, 2, lines)
        self.assertEqual(len(self.not_checked(lines, "10")), 1, lines)

    def test_the_file_is_written_with_a_marked_ticket_and_a_zero_run_still_clears(self):      # AP4 (pin for the zero run)
        rc, lines = self.go(self.write_args())
        self.assertEqual(sorted(self.made()), ["10", "11"])
        self.assertEqual(lines[-1], "build_results tickets=2 entries=2 not_checked=0 written=%s" % self.out_path, lines)
        os.unlink(os.path.join(self.runs, "%s-%s" % ("804", "a" * 8), "junit.xml"))
        rc, lines = self.go(self.write_args())
        self.assertEqual(self.made(), {})
        self.assertEqual(rc, 2, lines)

    def test_build_progress_reads_an_entry_with_an_unchecked_field(self):      # AP5 (pin: build_progress_of ignores the extra field)
        self.go(self.write_args())
        got = sweep_readers.build_progress_of(self.made()["10"])

        self.assertNotEqual(got["action"], "not checked")


if __name__ == "__main__":
    unittest.main()
