"""Defect 2129: the sweep hour-1 branch_exists reads the row-N branch from the stored Dum-E copy of the repo refs (STATE/branch-refs.json; PROPOSED shape: a json object whose keys are branch names), with or without a PR number, and makes no gh call."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_g11_v1_sweep_wiring import H, NOW, Stub, row  # noqa: E402
import sweep_tick  # noqa: E402

EV = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
PASS = "sweep 1 stage 2 hour 1 rung branch_exists pass"
FAIL = "sweep 1 stage 2 hour 1 rung branch_exists fail"
NC = "sweep 1 stage 2 hour 1 rung branch_exists not checked"


class Defect2129(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        self.addCleanup(self.td.cleanup)
        self.lines = []

    def refs(self, content):
        with open(os.path.join(self.sd, "branch-refs.json"), "w") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))

    def go(self, rw):
        self.lines.clear()
        kv = Stub({"1": rw})
        return sweep_tick.main(["--state-dir", self.sd], opener=lambda by: kv, out=self.lines.append, now=NOW, env={}, events=EV)

    def test_branch_exists_without_a_pr_number(self):
        self.refs({"row-1": "abc"})
        self.go(row(2))
        self.assertIn(PASS, self.lines)
        self.assertNotIn(NC, self.lines)

    def test_existing_branch_passes(self):
        self.refs({"main": "x", "row-1": "abc"})
        self.go(row(2))
        self.assertIn(PASS, self.lines)
        self.assertNotIn("NOT CHECKED: ticket 1: gather branch_exists was not read", self.lines)

    def test_missing_branch_fails(self):
        self.refs({"main": "x", "row-10": "abc"})      # row-10 is not row-1
        self.go(row(2))
        # name kept (test honesty); PM ruling Q2: absent = NOT CHECKED, never fail
        self.assertIn(NC, self.lines)
        self.assertNotIn(FAIL, self.lines)
        self.assertNotIn(PASS, self.lines)

    def test_branch_check_makes_no_gh_call(self):
        self.refs({"row-1": "abc"})
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            self.go(row(2))
        run.assert_not_called()
        popen.assert_not_called()
        self.assertIn(PASS, self.lines)

    def test_an_unread_branch_state_is_not_checked(self):
        for bad in ("not json{", "[1, 2]"):
            self.refs(bad)
            rc = self.go(row(2, pr=88))      # today a PR number alone gave a pass
            self.assertEqual(rc, 2, bad)
            self.assertIn(NC, self.lines, bad)
            self.assertNotIn(PASS, self.lines, bad)
            self.assertIn("NOT CHECKED: ticket 1: gather branch_exists was not read: reason not known", self.lines, bad)
        os.remove(os.path.join(self.sd, "branch-refs.json"))      # no copy at all
        self.assertEqual(self.go(row(2, pr=88)), 2)
        self.assertIn(NC, self.lines)

    def test_a_pr_row_whose_branch_is_not_in_the_copy_is_not_checked_not_ruled(self):
        self.refs({"main": "x"})
        self.go(row(2, pr=88))
        self.assertIn(NC, self.lines)
        self.assertNotIn(FAIL, self.lines)

    def test_branch_data_reader_is_pure(self):
        from bifrost import sweep_readers
        self.assertEqual(sweep_readers.branch_data({"row-7": "s"}, "7", None), {"branch_exists": True, "branch": "row-7"})
        self.assertIsNone(sweep_readers.branch_data({}, "7", None))      # absent = NOT CHECKED, never False
        self.assertIsNone(sweep_readers.branch_data({"row-7": "s"}, "7", None, pr_conflict=True))
        for bad in (None, [], "x", 3):
            self.assertIsNone(sweep_readers.branch_data(bad, "7", None))

    def test_key_present_with_a_null_or_empty_sha_is_not_checked(self):
        # decision: a present key with no usable sha is a broken copy, so NOT CHECKED (never pass, never fail)
        for bad in (None, "", "  ", 0, [], {}):
            self.refs({"main": "x", "row-1": bad})
            self.assertEqual(self.go(row(2)), 2, repr(bad))
            self.assertIn(NC, self.lines, repr(bad))
            self.assertNotIn(PASS, self.lines, repr(bad))
            self.assertNotIn(FAIL, self.lines, repr(bad))

    def test_branch_name_case_and_whitespace_variants_are_not_row_1(self):
        # git branch names are case-sensitive and exact: only the key row-1 is the branch
        for key in ("Row-1", "ROW-1", "row-1 ", " row-1", "row-1\n", "row_1", "row-01"):
            self.refs({"main": "x", key: "abc"})
            self.go(row(2))
            self.assertIn(NC, self.lines, repr(key))      # not row-1 = absent = NOT CHECKED, never fail
            self.assertNotIn(FAIL, self.lines, repr(key))
            self.assertNotIn(PASS, self.lines, repr(key))

    def test_a_ticket_that_is_not_a_plain_number_is_not_checked(self):
        from bifrost import sweep_readers
        refs = {"row-1a": "s", "row-": "s", "row-1/x": "s", "row- 1": "s", "row-\u0661": "s"}
        for t in ("1a", "", " 1", "1 ", "-1", "1/x", "1.0", "\u0661", None, 1, "row-1"):
            self.assertIsNone(sweep_readers.branch_data(refs, t, None), repr(t))
        self.assertEqual(sweep_readers.branch_data({"row-12": "s"}, "12", None), {"branch_exists": True, "branch": "row-12"})
        self.assertEqual(sweep_readers.branch_data({"row-0": "s"}, "0", None)["branch_exists"], True)

    # stamped ids of the ticket (row 2129) and the second-read findings
    def test_the_refs_copy_is_read_and_row_n_looked_up(self):
        self.refs({"row-2": "abc"})      # ticket 1 looks up row-1, not row-2
        self.go(row(2))
        self.assertIn(NC, self.lines)
        self.refs({"row-1": "abc", "row-2": "def"})
        self.go(row(2))
        self.assertIn(PASS, self.lines)

    def test_a_present_branch_key_passes(self):
        self.refs({"row-1": "abc"})
        self.go(row(2, pr=88))
        self.assertIn(PASS, self.lines)
        self.assertNotIn(NC, self.lines)

    def test_an_absent_key_is_not_checked(self):
        self.refs({"main": "x"})
        self.assertEqual(self.go(row(2)), 2)
        self.assertIn(NC, self.lines)
        self.assertNotIn(FAIL, self.lines)

    def test_a_missing_copy_is_not_checked(self):
        rp = os.path.join(self.sd, "branch-refs.json")
        self.assertFalse(os.path.exists(rp))
        self.assertEqual(self.go(row(2)), 2)
        self.assertIn(NC, self.lines)
        self.assertIn("no refs copy at %s" % rp, self.lines)      # the line names the path
        self.assertNotIn(PASS, self.lines)

    def test_a_pr_without_a_branch_key_is_not_checked(self):
        self.refs({"main": "x", "row-2": "abc"})
        self.go(row(2, pr=88))
        self.assertIn(NC, self.lines)
        self.assertNotIn(PASS, self.lines)
        self.assertNotIn(FAIL, self.lines)

    def test_a_contradictory_pr_is_not_checked_even_when_the_branch_is_there(self):
        self.refs({"row-1": "abc"})
        self.assertEqual(self.go(row(2, pr=88, gh_state={"pr": 77})), 2)
        self.assertIn(NC, self.lines)
        self.assertNotIn(PASS, self.lines)
        self.assertNotIn(FAIL, self.lines)

    def test_an_empty_copy_is_not_checked_for_every_row(self):
        from bifrost import sweep_readers
        self.assertIsNone(sweep_readers.branch_data({}, "1", None))
        self.refs({})      # readable, empty: not a read
        self.assertEqual(self.go(row(2)), 2)
        self.assertIn(NC, self.lines)
        self.assertNotIn(FAIL, self.lines)
        self.assertNotIn(PASS, self.lines)
        self.assertTrue(any(x.startswith("sweep tick ") and "fail=0" in x and "not_checked=1" in x for x in self.lines), self.lines)

    def test_the_refs_option_path_is_honoured(self):
        other = os.path.join(self.sd, "other-refs.json")
        with open(other, "w") as f:
            json.dump({"row-1": "abc"}, f)
        self.refs({"main": "x"})      # the default copy has no row-1
        self.lines.clear()
        sweep_tick.main(["--state-dir", self.sd, "--refs", other], opener=lambda by: Stub({"1": row(2)}), out=self.lines.append, now=NOW, env={}, events=EV)
        self.assertIn(PASS, self.lines)      # follows --refs, not the default file
        self.refs({"row-1": "abc"})
        with open(other, "w") as f:
            json.dump({"main": "x"}, f)
        self.lines.clear()
        sweep_tick.main(["--state-dir", self.sd, "--refs", other], opener=lambda by: Stub({"1": row(2)}), out=self.lines.append, now=NOW, env={}, events=EV)
        self.assertIn(NC, self.lines)
        self.assertNotIn(PASS, self.lines)


if __name__ == "__main__":
    unittest.main()
