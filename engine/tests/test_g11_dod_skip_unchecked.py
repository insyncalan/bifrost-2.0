"""WO-M61451: the DoD parser skips a DoD line marked "NOT CHECKABLE HERE" and a DoD id longer than 300 characters.
A skipped line is UNCHECKED: listed with a reason, never counted as passed. Pure: no network, no git."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from bifrost import qa_named  # noqa: E402
import exit_facts  # noqa: E402
import build_results  # noqa: E402
from bifrost import gh_state_writer  # noqa: E402

OK = "DoD-1 | AP1: x | engine/tests/test_x.py::test_one\n"
MARK = "DoD-2 | AP2: needs the tower | NOT CHECKABLE HERE\n"
PAREN = "DoD-8 | AP8: a live dry tick | NOT CHECKABLE HERE (live dry tick on the tower, shown by Jarvis)\n"      # ticket 2319 DoD-8: the column STARTS with the marker


def long_id(n):
    pre = "engine/tests/test_x.py::test_"
    return pre + "a" * (n - len(pre))


def dod(i):
    return "DoD-3 | AP3: y | %s\n" % i


class QaNamed(unittest.TestCase):
    def test_marked_line_is_skipped_and_unchecked(self):
        ids, skipped = qa_named.dod_scan(OK + MARK)
        self.assertEqual(ids, ["engine/tests/test_x.py::test_one"])
        self.assertEqual(len(skipped), 1)
        self.assertIn("NOT CHECKABLE HERE", skipped[0]["why"])
        self.assertEqual(qa_named.dod_ids(OK + MARK), ids)

    def test_300_kept_301_skipped(self):
        self.assertEqual(len(long_id(300)), 300)
        ids, skipped = qa_named.dod_scan(dod(long_id(300)))
        self.assertEqual((len(ids), skipped), (1, []))
        ids, skipped = qa_named.dod_scan(dod(long_id(301)))
        self.assertEqual(ids, [])
        self.assertEqual(len(skipped), 1)
        self.assertIn("300", skipped[0]["why"])
        self.assertLessEqual(len(skipped[0]["id"]), 100)

    def test_hostile(self):
        for body in ("", "\n\n", "no dod here\n", 5, None):
            self.assertEqual(qa_named.dod_scan(body), ([], []))
        ids, sk = qa_named.dod_scan("DoD-1 | a | not checkable here\n")      # lower case: not the marker
        self.assertEqual(sk, [])
        self.assertEqual(ids, ["not checkable here"])      # stays an id; it is refused later, never passed
        ids, sk = qa_named.dod_scan("DoD-1 | a | tests/test_x.py::test_NOT CHECKABLE HERE\n")
        self.assertEqual((ids, sk), (["tests/test_x.py::test_NOT CHECKABLE HERE"], []))
        r = qa_named.named_tests(ids, ["tests/test_x.py::test_NOT CHECKABLE HERE"])
        self.assertEqual(r["lines"], [])

    def test_driver_never_passes_with_unchecked(self):
        def run(body, added):
            return qa_named.drive_named(["1"], lambda _: {"body": body, "added": added})["items"][0]
        it = run(MARK, [])
        self.assertEqual(it["result"], qa_named.NC)
        self.assertIn("NOT CHECKABLE HERE", it["why"])
        it = run(OK + MARK, ["tests/test_x.py::test_one"])
        self.assertNotEqual(it["result"], "pass")
        self.assertEqual(len(it["unchecked"]), 1)
        it = run(dod(long_id(301)), ["tests/test_x.py::test_aaa"])
        self.assertEqual(it["result"], qa_named.NC)


class ExitFacts(unittest.TestCase):
    def test_named_skips_and_reports(self):
        un = []
        self.assertEqual(exit_facts._named(OK + MARK + dod(long_id(301)), un), ["tests/test_x.py::test_one"])
        self.assertEqual(len(un), 2)
        self.assertEqual(exit_facts._named(OK + dod(long_id(300)), []).__len__(), 2)

    def test_only_skipped_lines_is_not_checked(self):
        for body in (MARK, dod(long_id(301)), MARK + dod(long_id(301)), "", "DoD-1 | a | \n"):
            with self.assertRaises(exit_facts.NotChecked):
                exit_facts._named(body, [])

    def test_lower_case_marker_and_marker_in_id_are_not_skipped(self):
        for body in ("DoD-1 | a | not checkable here\n", "DoD-1 | a | tests/test_x.py::test_NOT CHECKABLE HERE\n"):
            with self.assertRaises(exit_facts.NotChecked) as c:
                exit_facts._named(body, [])
            self.assertIn("not of the form", str(c.exception))

    def test_entry_with_an_unchecked_line_is_never_green(self):
        un = []
        exit_facts._named(OK + MARK, un)
        self.assertTrue(un)
        self.assertEqual(sorted(un[0]), ["id", "why"])


if __name__ == "__main__":
    unittest.main()


class ParentheticalMarker(unittest.TestCase):
    """Ticket 2319 rule 1: a DoD line whose last column STARTS with NOT CHECKABLE HERE is skipped, also with words after it."""

    def test_qa_named_skips_a_marker_with_a_parenthetical(self):
        ids, skipped = qa_named.dod_scan(OK + PAREN)
        self.assertEqual(ids, ["engine/tests/test_x.py::test_one"])
        self.assertEqual(len(skipped), 1)
        self.assertIn("NOT CHECKABLE HERE", skipped[0]["why"])

    def test_exit_facts_named_skips_a_marker_with_a_parenthetical(self):
        un = []
        self.assertEqual(exit_facts._named(OK + PAREN, un), ["tests/test_x.py::test_one"])
        self.assertEqual(len(un), 1)
        self.assertIn("NOT CHECKABLE HERE", un[0]["why"])
        with self.assertRaises(exit_facts.NotChecked) as c:
            exit_facts._named(PAREN, [])
        self.assertNotIn("not of the form", str(c.exception))      # skipped, not a malformed id

    def test_the_marker_must_start_the_column_in_capitals(self):
        for col in ("see NOT CHECKABLE HERE", "not checkable here (x)", "Not Checkable Here (x)"):
            self.assertEqual(qa_named.dod_scan("DoD-1 | a | %s\n" % col), ([col], []))      # not the marker: stays an id, refused later, never passed
        self.assertEqual(qa_named.dod_scan("DoD-1 | a | NOT CHECKABLE HERE (x)\n")[0], [])

    def test_entry_with_a_parenthetical_marker_is_unchecked_never_green(self):
        facts = {"repo": gh_state_writer.BIFROST_REPO, "ticket": "1", "head_sha": "a" * 40, "pr": "5", "approvals": {"sha": "a" * 40, "tests": {}, "scan": {}}}
        with mock.patch.object(exit_facts, "_signal", return_value={"head": "a" * 40, "pr": "5"}), mock.patch.object(exit_facts, "_record", return_value={}):
            with self.assertRaises(exit_facts.NotChecked) as c:
                exit_facts.entry("1", {}, facts, OK + PAREN, lambda h: ["tests/test_x.py::test_one"])
        self.assertIn("UNCHECKED", str(c.exception))
        self.assertIn("NOT CHECKABLE HERE", str(c.exception))

    def test_build_results_with_a_parenthetical_marker_is_unchecked(self):
        row = {"pr": "5", "gh_state": {"head_sha": "a" * 40}}
        with mock.patch.object(build_results, "clock_of", return_value=(2, 1)):
            with mock.patch.object(build_results, "read_junit", return_value=None), mock.patch.object(build_results, "results_of", return_value={}):      # row 2356 changed ONLY these asserts (name kept): a marker line no longer drops the ticket, its entry counts the marker lines
                ent = build_results.one_ticket("1", row, {}, {}, {"1": OK + PAREN}, "/nonexistent", 10)
        self.assertEqual(ent["unchecked"], 1)
        self.assertEqual((ent["hour"], ent["since"], ent["head"]), (2, 1, "a" * 40))
        self.assertNotIn("NOT CHECKABLE HERE", " ".join(ent["named"]))      # the marker line is never a named test, so never passed
