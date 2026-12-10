"""Row 2312: build_results --head-source reads the head of row-<ticket> from the repo EACH ROW names (the pickup_inputs repos.json: {ticket: "insyncalan/bifrost-2.0" | "code"}, "code" = insyncalan/clark),
not from one repo for the whole sweep. A row whose repo is not told is NOT CHECKED "repo not told" and nothing is read for it; --repo, when given, still wins for every row; a sha is read only from the row's own repo.
Fake readers only: no live Dum-E, GitHub or KV."""
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import HEAD, SINCE, GOOD, BODY  # noqa: E402
from test_defect_2128 import branch_row  # noqa: E402
import build_results  # noqa: E402
import head_source as tool  # noqa: E402

BIF, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"
OTHER_HEAD = "b" * 40
NOT_FOUND = {"status": "failed", "detail": {"error": "HTTP 422 No commit found for SHA: row-11", "kind": "bad_payload"}}


def done(sha):
    return {"status": "done", "detail": {"sha": sha}}


class PerRow(n3a.Base):
    def go(self, answers, rows, repos, extra=()):
        """answers: {(repo, branch): reply}; repos: dict written as repos.json or None; -> rc, lines, calls of build_results --head-source [--repos FILE]"""
        calls = []

        def source(repo, branch):
            calls.append((repo, branch))
            return answers.get((repo, branch), NOT_FOUND)
        self.bodies({t: BODY for t in rows})
        self.events([{"ticket": t, "event": "BUILD_ENTRY_CHECKED", "ts": SINCE, "entered": SINCE, "written": SINCE} for t in rows])
        for t in rows:
            self.junit(n3a.junit_text(GOOD, ref="row-%s" % t), pr="row-%s" % t)
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args() + ["--head-source"] + list(extra)
        if repos is not None:
            rp = os.path.join(self.dir, "repos.json")
            with open(rp, "w") as f:
                json.dump(repos, f)
            argv += ["--repos", rp]
        lines = []
        with mock.patch.object(tool, "live_reader", return_value=source):
            rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: SINCE + 10, out=lines.append)
        return rc, lines, calls


class RepoPerRow2312(PerRow):
    def test_each_row_is_read_from_its_own_repo(self):      # AP1
        rows = {"10": branch_row(), "11": branch_row()}
        answers = {(BIF, "row-10"): done(HEAD), (CLARK, "row-11"): done(HEAD)}
        rc, lines, calls = self.go(answers, rows, {"10": BIF, "11": "code"})
        self.assertEqual(sorted(calls), [(BIF, "row-10"), (CLARK, "row-11")], lines)      # 2 rows, 2 repos
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(self.made()), ["10", "11"])

    def test_a_row_with_no_repo_is_not_read(self):      # AP2
        rows = {"10": branch_row(), "11": branch_row()}
        rc, lines, calls = self.go({(BIF, "row-10"): done(HEAD), (BIF, "row-11"): done(HEAD)}, rows, {"10": BIF})
        self.assertEqual(calls, [(BIF, "row-10")], lines)      # 0 reads for row 11
        self.assertEqual(rc, 2, lines)
        self.assertEqual([l for l in lines if l.startswith("NOT CHECKED: ticket 11:")], ["NOT CHECKED: ticket 11: branch head not read: repo not told"])
        self.assertEqual(sorted(self.made()), ["10"])
        for bad in ("bifrost", "bifrost-2.0", "", None, 7, "insyncalan/other"):      # a name Dum-E would refuse or that is unknown is not told either
            rc, lines, calls = self.go({}, {"11": branch_row()}, {"11": bad})
            self.assertEqual(calls, [], bad)
            self.assertIn("NOT CHECKED: ticket 11: branch head not read: repo not told", lines)

    def test_repo_flag_still_wins_for_the_whole_sweep(self):      # AP3
        rows = {"10": branch_row(), "11": branch_row(), "12": branch_row()}
        answers = {(CLARK, "row-%s" % t): done(HEAD) for t in rows}
        rc, lines, calls = self.go(answers, rows, {"10": BIF, "11": "code"}, extra=["--repo", CLARK])
        self.assertEqual(sorted(calls), [(CLARK, "row-10"), (CLARK, "row-11"), (CLARK, "row-12")], lines)      # 3 rows, 1 repo, row 12 has no repos entry and is still read
        self.assertEqual(rc, 0, lines)

    def test_a_sha_from_the_wrong_repo_is_never_used(self):      # AP4
        rows = {"10": branch_row(), "11": branch_row()}
        answers = {(BIF, "row-10"): done(HEAD), (BIF, "row-11"): done(OTHER_HEAD)}      # row 11 is a clark row: only the bifrost repo answers
        rc, lines, calls = self.go(answers, rows, {"10": BIF, "11": "code"})
        self.assertEqual(sorted(calls), [(BIF, "row-10"), (CLARK, "row-11")], lines)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(sorted(self.made()), ["10"])      # 0 shas for row 11
        self.assertTrue([l for l in lines if l.startswith("NOT CHECKED: ticket 11:") and CLARK in l], lines)      # the line names the repo that was asked

    def test_the_existing_head_source_rules_are_unchanged(self):
        calls = []
        rd = build_results.live_head_reader(source=lambda repo, branch: calls.append((repo, branch)) or done(HEAD))
        self.assertEqual(rd("10", branch_row()), HEAD)
        self.assertEqual(calls, [(BIF, "row-10")])      # no repos map: the one default repo, as before
        calls.clear()
        rd = build_results.live_head_reader(repo=CLARK, source=lambda repo, branch: calls.append((repo, branch)) or done(HEAD), repos={"10": BIF})
        self.assertEqual(rd("10", branch_row()), HEAD)
        self.assertEqual(calls, [(CLARK, "row-10")])


if __name__ == "__main__":
    unittest.main()
