"""Row 2128: tools/build_results.py reads a stage 2 row that has a row-N branch and no PR, with an injected head_reader (no live source), so build-results.json is written,
build_progress is read for those rows and a build with no movement for 5 hours gets a dry BUILD_STOPPED. An unreadable head is NOT CHECKED. No live KV, GitHub or Dum-E; temp dirs only."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import GOOD, HEAD, HOUR, SINCE  # noqa: E402
import build_progress_tick  # noqa: E402
import build_results  # noqa: E402
import sweep_tick  # noqa: E402


def branch_row():
    return {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": None, "gh_state": {}}


class Defect2128(n3a.Base):
    def go(self, extra=(), rows=None, now=SINCE + 10, head_reader=lambda t, r: HEAD):
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + list(extra)
        lines = []
        rows = {"10": branch_row()} if rows is None else rows
        rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: now, out=lines.append, head_reader=head_reader)
        return rc, lines

    def seed(self, tickets=("10",), runs=None):
        """row 2288: a run that ran but passed no named test (a junit.xml with no testcase), so the named tests are missing (count 0); an ABSENT run folder is NOT CHECKED now"""
        for t in tickets:
            folder = os.path.join(runs or self.runs, "row-%s-%s" % (t, HEAD[:8]))
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, "junit.xml"), "w") as f:
                f.write(n3a.junit_text([], ref="row-%s" % t))

    def test_a_branch_only_row_gets_an_entry(self):
        self.seed()
        rc, lines = self.go(self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertTrue(lines[-1].startswith("build_results tickets=1 entries=1 not_checked=0 "), lines)
        self.assertEqual(list(self.made()), ["10"])

    def test_a_branch_only_entry_carries_the_branch_field(self):
        self.seed()
        rc, lines = self.go(self.write_args())
        self.assertEqual(rc, 0, lines)
        self.assertEqual(self.made()["10"]["branch"], "row-10")
        # the other consumers still judge the entry with the extra key
        gather = sweep_tick.default_gather({"10": branch_row()}, [], build_results=self.made())
        self.assertIsNotNone(gather("build_progress", "10"))

    def test_a_pr_row_entry_has_no_branch_key(self):
        row = {"stage": 2, "stage_numbering": 2, "entered": 1, "pr": n3a.PR, "gh_state": {"head_sha": HEAD}}
        self.junit(n3a.junit_text(GOOD))
        rc, lines = self.go(self.write_args(), rows={"10": row})
        self.assertEqual(rc, 0, lines)
        self.assertNotIn("branch", self.made()["10"])

    def test_build_results_file_is_written(self):
        facts = os.path.join(self.dir, "not-yet", "facts")
        self.seed(runs=facts)
        argv = self.write_args() + ["--runs", facts]
        rc, lines = self.go(argv)
        self.assertEqual(rc, 0, lines)
        self.assertTrue(os.path.isfile(self.out_path))
        self.assertTrue(os.path.isfile(self.hist_path))
        self.assertTrue(os.path.isdir(facts))
        self.assertIn("written=%s" % self.out_path, lines[-1])

    def test_build_progress_reads_the_file(self):
        tickets = ["2082", "2115", "2120", "2124"]
        self.events([{"ticket": t, "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE} for t in tickets])
        self.bodies({t: n3a.BODY for t in tickets})
        rows = {t: branch_row() for t in tickets}
        self.seed(tickets)
        rc, lines = self.go(self.write_args(), rows=rows)
        self.assertEqual(rc, 0, lines)
        facts = []
        gather = sweep_tick.default_gather(rows, facts, build_results=self.made())
        got = [gather("build_progress", t) for t in tickets]
        self.assertEqual(len([g for g in got if g is not None]), 4)
        self.assertEqual(len([g for g in got if g is None]), 0)

    def test_five_hours_gives_build_stopped(self):
        """The run folder holds a junit.xml with no testcase (seed), so every named test is missing (count 0) at every hour: no rise, so hour 5 stops. See test_a_rising_count_does_not_stop for the other side."""
        rows = {"10": branch_row()}
        self.seed()
        self.go(self.write_args(), rows=rows, now=SINCE + 10)                  # hour 0 baseline
        for hours, stops in ((4, 0), (5, 1)):
            self.go(self.write_args(), rows=rows, now=SINCE + hours * HOUR + 10)
            lines = []
            with mock.patch.object(build_progress_tick, "fetch_branch", lambda b: 0), mock.patch.object(build_progress_tick, "branch_in_mirror", lambda b, mirror=None: True):      # row 2363: no Dum-E and no mirror here
                rc = build_progress_tick.main(["--results", self.out_path, "--bundle-dir", os.path.join(os.path.dirname(self.out_path), "state")], reader=lambda: (rows, []), out=lines.append, clock=lambda: SINCE + hours * HOUR + 10)      # row 2136: a stop needs --bundle-dir (dry run: nothing written)
            self.assertEqual(rc, 0, lines)
            self.assertEqual(len([l for l in lines if l.startswith("would write: ticket 10 BUILD_STOPPED")]), stops, lines)
            if stops:
                self.assertIn("would write: ticket 10 BUILD_STOPPED hour 5", lines)

    def test_a_wrong_runs_dir_is_not_checked_and_write_makes_it(self):      # Hawkeye 06:31 (row 2128 on #995)
        import shutil
        shutil.rmtree(self.runs)
        rc, lines = self.go([])      # no --write: an absent --runs is NOT CHECKED, not 'no test ran'
        self.assertEqual(rc, 2, lines)
        self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") and "runs folder" in l for l in lines), lines)
        rc, lines = self.go(self.write_args())      # --write makes the facts folder first: the first run reads 'no run' as before
        self.assertTrue(os.path.isdir(self.runs), lines)
        self.assertFalse(any("runs folder" in l for l in lines), lines)

    def test_an_unreadable_head_is_not_checked(self):
        def raises(t, r):
            raise OSError("no ref")
        for reader in (raises, lambda t, r: None, lambda t, r: "abc"):
            if os.path.exists(self.out_path):
                os.unlink(self.out_path)
            rc, lines = self.go(self.write_args(), head_reader=reader)
            self.assertEqual(rc, 2, lines)
            nc = self.not_checked(lines)
            self.assertEqual(len(nc), 1, lines)
            self.assertIn("branch head not read", nc[0])
            self.assertTrue(lines[-1].startswith("build_results tickets=1 entries=0 not_checked=1 "), lines)
            self.assertFalse(os.path.exists(self.out_path))

    def test_a_changing_branch_field_is_not_checked(self):
        self.seed()
        for branch, ok in (("row-10", True), ("row-99", False), (None, False), ("main", False)):
            if os.path.exists(self.out_path):
                os.unlink(self.out_path)
            r = branch_row()
            r["branch"] = branch
            rc, lines = self.go(self.write_args(), rows={"10": r})
            self.assertEqual(rc, 0 if ok else 2, (branch, lines))
            self.assertEqual(len(self.not_checked(lines)), 0 if ok else 1, (branch, lines))
            if not ok:
                self.assertIn("branch is not row-10", self.not_checked(lines)[0])

    def test_a_rising_count_does_not_stop(self):
        # LIMIT: build_progress sees counts only (no head), so a head that changes cannot be expressed; a count that rises can.
        rows = {"10": branch_row()}
        self.seed()
        self.go(self.write_args(), rows=rows, now=SINCE + 10)                  # hour 0: a run with no named testcase, count 0
        for hours, cases in ((4, GOOD[:1]), (5, GOOD[:2])):
            self.junit(n3a.junit_text(cases, ref="row-10"), pr="row-10")
            self.go(self.write_args(), rows=rows, now=SINCE + hours * HOUR + 10)
        self.assertEqual(self.made()["10"]["history"], [0, 1])
        lines = []
        rc = build_progress_tick.main(["--results", self.out_path], reader=lambda: (rows, []), out=lines.append)
        self.assertEqual(rc, 0, lines)
        self.assertEqual([l for l in lines if "BUILD_STOPPED" in l], [], lines)

    def folder(self):
        return os.path.join(self.runs, "row-10-%s" % HEAD[:8])

    def branch_junit(self, text):
        os.makedirs(self.folder(), exist_ok=True)
        with open(os.path.join(self.folder(), "junit.xml"), "w") as f:
            f.write(text)

    def test_folder_present_without_junit_is_not_checked(self):
        os.mkdir(self.folder())
        rc, lines = self.go(self.write_args())
        self.assertEqual(rc, 2, lines)
        self.assertEqual(len(self.not_checked(lines)), 1, lines)
        self.assertIn("entries=0", lines[-1])
        self.assertFalse(os.path.exists(self.out_path))

    def test_a_run_with_no_named_testcase_counts_zero_entry(self):      # row 2288: was test_folder_absent_counts_zero_entry; an absent folder is NOT CHECKED now (test_defect_build_results_live_head)
        self.seed()
        rc, lines = self.go(self.write_args())
        self.assertEqual(rc, 0, lines)
        e = self.made()["10"]
        self.assertEqual(set(e["results"].values()), {"missing"})
        self.assertEqual(e["branch"], "row-10")

    def test_a_present_but_unusable_run_folder_is_cannot_not_no_run_folder(self):
        """Only an ABSENT folder is NoRunFolder (NOT CHECKED, no entry, row 2288). A folder that is a plain file, unreadable (0o000), holds a junit.xml that is a directory, or sits under an unreadable runs dir is Cannot and NOT CHECKED."""
        import shutil
        name = os.path.basename(self.folder())
        def unit():
            with self.assertRaises(build_results.Cannot) as cm:
                build_results.read_junit(self.runs, "row-10", HEAD, name=name)
            self.assertNotIsInstance(cm.exception, build_results.NoRunFolder)
        def main_not_checked():
            rc, lines = self.go(self.write_args())
            self.assertEqual((rc, len(self.not_checked(lines))), (2, 1), lines)
            self.assertIn("entries=0", lines[-1])
            self.assertFalse(os.path.exists(self.out_path))
        with open(self.folder(), "w") as f:                 # the run folder is a plain file
            f.write("x")
        unit(); main_not_checked()
        os.unlink(self.folder())
        os.makedirs(os.path.join(self.folder(), "junit.xml"))   # junit.xml is a directory
        unit(); main_not_checked()
        shutil.rmtree(self.folder())
        os.mkdir(self.folder())
        os.chmod(self.folder(), 0)                          # permission denied on the folder
        try:
            self.assertFalse(os.access(self.folder(), os.R_OK | os.X_OK), "permissions not enforced: run as a non-root user")
            unit(); main_not_checked()
        finally:
            os.chmod(self.folder(), 0o700)
        shutil.rmtree(self.folder())
        os.chmod(self.runs, 0)                              # permission denied on the runs dir itself
        try:
            unit(); main_not_checked()
        finally:
            os.chmod(self.runs, 0o700)

    def test_hostile_junit_on_branch_only_path_is_not_checked(self):
        import shutil
        # symlinked folder
        real = os.path.join(self.dir, "realfolder")
        os.mkdir(real)
        with open(os.path.join(real, "junit.xml"), "w") as f:
            f.write(n3a.junit_text(GOOD, ref="row-10"))
        os.symlink(real, self.folder())
        rc, lines = self.go(self.write_args())
        self.assertEqual((rc, len(self.not_checked(lines))), (2, 1), lines)
        self.assertFalse(os.path.exists(self.out_path))
        os.unlink(self.folder())
        # wrong ref
        self.branch_junit(n3a.junit_text(GOOD, ref="805"))
        rc, lines = self.go(self.write_args())
        self.assertEqual((rc, len(self.not_checked(lines))), (2, 1), lines)
        self.assertFalse(os.path.exists(self.out_path))
        # oversize
        self.branch_junit(n3a.junit_text(GOOD, ref="row-10") + " " * (build_results.MAX_JUNIT + 1))
        rc, lines = self.go(self.write_args())
        self.assertEqual((rc, len(self.not_checked(lines))), (2, 1), lines)
        self.assertFalse(os.path.exists(self.out_path))
        self.assertIn("over", self.not_checked(lines)[0])
        shutil.rmtree(self.folder())

    def test_no_head_reader_is_not_checked(self):
        """PIN, not red-first: the default head_reader=None was already NOT CHECKED when this test was written; it holds that default so nobody wires a guess."""
        rc, lines = self.go(head_reader=None)
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.not_checked(lines)), 1)
        self.assertIn("entries=0", lines[-1])


if __name__ == "__main__":
    unittest.main()
