"""Defect: the build_results head reader read EVERY row from one default repo (insyncalan/bifrost-2.0), so a clark row (branch row-N only on insyncalan/clark) got HTTP 422 every 5 minutes.
With no --repo and no --repos (the cron line) each row is now read from the repo its stored body names (`Repo: clark` = insyncalan/clark, `Repo: bifrost-2.0`); a row whose body names none keeps the old default and says "repo not told" if its head cannot be read (NOT CHECKED, never an error of its own).
Fake readers only: no network, no live Dum-E, GitHub or KV."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from test_g11_v1_n3a_build_results import HEAD, SINCE, GOOD, BODY  # noqa: E402
from test_g11_head_source_repo_per_row_2312 import PerRow, done, NOT_FOUND, BIF, CLARK  # noqa: E402
from test_defect_2128 import branch_row  # noqa: E402
import build_results  # noqa: E402
import pickup_inputs as pi  # noqa: E402


class PerRowFromBodies(PerRow):
    def go_bodies(self, answers, rows, bodies):
        calls = []

        def source(repo, branch):
            calls.append((repo, branch))
            return answers.get((repo, branch), NOT_FOUND)
        self.bodies(bodies)
        self.events([{"ticket": t, "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE} for t in rows])
        for t in rows:
            self.junit(__import__("test_g11_v1_n3a_build_results").junit_text(GOOD, ref="row-%s" % t), pr="row-%s" % t)
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args() + ["--head-source"]
        lines = []
        import head_source as tool
        with mock.patch.object(tool, "live_reader", return_value=source):
            rc = build_results.live_head_reader  # noqa: F841 (the reader is built by main)
            rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: SINCE + 10, out=lines.append)
        return rc, lines, calls

    def test_clark_row_asks_clark_bifrost_row_asks_bifrost(self):
        rows = {"10": branch_row(), "11": branch_row()}
        bodies = {"10": "Repo: clark\n" + BODY, "11": "Repo: bifrost-2.0\n" + BODY}
        answers = {(CLARK, "row-10"): done(HEAD), (BIF, "row-11"): done(HEAD)}
        rc, lines, calls = self.go_bodies(answers, rows, bodies)
        self.assertEqual(sorted(calls), [(BIF, "row-11"), (CLARK, "row-10")], lines)
        self.assertEqual(rc, 0, lines)

    def test_code_name_is_the_clark_repo(self):
        self.assertEqual(build_results.repo_of_row({"5": "code", "6": BIF}, "5"), CLARK)
        self.assertEqual(build_results.repo_of_row({"5": "code", "6": BIF}, "6"), BIF)
        self.assertEqual(build_results.repo_from_body({"5": "Repo: clark\nx"}, "5"), (CLARK, True))

    def test_unknown_row_is_repo_not_told_not_an_error(self):
        rows = {"12": branch_row()}
        rc, lines, calls = self.go_bodies({}, rows, {"12": BODY})      # no Repo line, branch not on the default repo
        self.assertEqual(calls, [(BIF, "row-12")], lines)      # old default kept
        txt = "\n".join(lines)
        self.assertIn("repo not told", txt)
        self.assertIn("NOT CHECKED", txt)
        self.assertNotIn("Traceback", txt)
        self.assertNotIn("crashed", txt)

    def test_unknown_row_on_default_repo_still_reads(self):
        rows = {"13": branch_row()}
        rc, lines, calls = self.go_bodies({(BIF, "row-13"): done(HEAD)}, rows, {"13": BODY})
        self.assertEqual(rc, 0, lines)      # a bifrost row with no Repo line is unchanged

    def test_explicit_repo_still_wins(self):
        r = build_results.live_head_reader(CLARK, source=lambda repo, b: (done(HEAD) if repo == CLARK else NOT_FOUND), bodies={"1": "Repo: bifrost-2.0\n"})
        self.assertEqual(r("1", branch_row()), HEAD)

    def test_two_repo_lines_is_not_told(self):
        self.assertEqual(build_results.repo_from_body({"1": "Repo: clark\nRepo: bifrost-2.0\n"}, "1"), (None, False))


if __name__ == "__main__":
    unittest.main()
