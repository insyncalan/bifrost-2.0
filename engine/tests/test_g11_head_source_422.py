"""Row 2311: a branch row-<ticket> that Dum-E answers "not found" is told apart from a real read failure. Live read-only commit.get of a branch that does not exist (row-1423, 10-12, via
~/wo/dume_cli.py): status 'failed', detail {"error": "HTTP 422 No commit found for SHA: row-1423", "kind": "bad_payload", "call": "GET repos/insyncalan/clark/commits/row-1423"}.
Not found (422 'No commit found' or 404) -> "NOT CHECKED: ticket N: no branch row-N in <the repo asked> (Dum-E answered <code>)" (the live 422 came from insyncalan/clark: a not-found in one repo says nothing about another); any other failure -> "branch head not read: <the real reason>".
Both stay NOT CHECKED, never a sha, rc 2. A row with a PR or head is not read by branch. Fake readers only: no live Dum-E, GitHub or KV."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import test_g11_v1_n3a_build_results as n3a  # noqa: E402
from test_g11_v1_n3a_build_results import HEAD, SINCE, GOOD  # noqa: E402
from test_defect_2128 import branch_row  # noqa: E402
from bifrost import head_source as hs  # noqa: E402
import build_results  # noqa: E402

REPO = "insyncalan/bifrost-2.0"
LIVE_422 = {"status": "failed", "detail": {"error": "HTTP 422 No commit found for SHA: row-1423", "kind": "bad_payload", "call": "GET repos/insyncalan/clark/commits/row-1423"}}
NOT_FOUND_404 = {"status": "failed", "detail": {"error": "HTTP 404 Not Found", "kind": "not_found"}}
OTHER = [
    ({"status": "failed", "detail": {"error": "HTTP 403 API rate limit exceeded for user", "kind": "rate_limit"}}, "API rate limit exceeded for user"),
    ({"status": "error", "detail": {"error": "[Errno 104] Connection reset by peer"}}, "Connection reset by peer"),
    ({"status": "failed", "detail": {"error": "HTTP 422 Validation Failed: ref is malformed"}}, "Validation Failed: ref is malformed"),
]


def reader_of(reply, calls=None):
    def read(repo, branch):
        if calls is not None:
            calls.append((repo, branch))
        return reply
    return read


class Sweep(n3a.Base):
    def go(self, replies, rows, calls=None):
        """replies: {branch: Dum-E reply}; -> rc, lines of build_results --head-source"""
        def source(repo, branch):
            if calls is not None:
                calls.append((repo, branch))
            return replies[branch]
        argv = ["--events", self.events_path, "--bodies", self.bodies_path, "--runs", self.runs] + self.write_args() + ["--head-source"]
        self.junit(n3a.junit_text(GOOD, ref="row-10"), pr="row-10")
        self.junit(n3a.junit_text(GOOD))
        lines = []
        rc = build_results.main(argv, reader=lambda: (rows, []), clock=lambda: SINCE + 10, out=lines.append, head_reader=build_results.live_head_reader(source=source))
        return rc, lines


class HeadSource422(Sweep):
    def test_a_branch_not_found_names_the_answer_code(self):      # AP1
        for reply, code in ((LIVE_422, "422"), (NOT_FOUND_404, "404")):      # 2 codes, 2 notes
            got = hs.read_head("1423", reader_of(reply), REPO)
            self.assertIsNone(got["sha"])
            self.assertEqual(got["note"], "NOT CHECKED: no branch row-1423 in %s (Dum-E answered %s)" % (REPO, code))
        rows = {"10": branch_row(), "11": branch_row()}
        rc, lines = self.go({"row-10": {"status": "done", "detail": {"sha": HEAD}}, "row-11": LIVE_422}, rows)
        self.assertEqual(rc, 2, lines)
        self.assertEqual([l for l in lines if l.startswith("NOT CHECKED: ticket 11:")], ["NOT CHECKED: ticket 11: no branch row-11 in %s (Dum-E answered 422)" % REPO])
        self.assertEqual(sorted(self.made()), ["10"])      # the row with a branch is still built

    def test_another_failure_keeps_its_real_reason(self):      # AP2
        for reply, why in OTHER:      # 3 failures, 3 reasons
            got = hs.read_head("1423", reader_of(reply), REPO)
            self.assertIsNone(got["sha"])
            self.assertTrue(got["note"].startswith("NOT CHECKED: "), got)
            self.assertIn(why, got["note"])
            self.assertNotIn("may not exist", got["note"])
            self.assertNotIn("no branch row-1423", got["note"])
            rc, lines = self.go({"row-10": reply}, {"10": branch_row()})
            self.assertEqual(rc, 2, lines)
            nc = [l for l in lines if l.startswith("NOT CHECKED: ticket 10:")]
            self.assertEqual(len(nc), 1, lines)
            self.assertIn("branch head not read: ", nc[0])
            self.assertIn(why, nc[0])
            self.assertNotIn("may not exist", nc[0])
        long = {"status": "failed", "detail": {"error": "HTTP 500 " + "x" * 400}}      # the reason is cut to 200 characters in the line
        rc, lines = self.go({"row-10": long}, {"10": branch_row()})
        nc = [l for l in lines if l.startswith("NOT CHECKED: ticket 10:")][0]
        self.assertLessEqual(len(nc.split("branch head not read: ", 1)[1]), 200)
        for empty in ({"status": "failed", "detail": None}, {"status": "failed", "detail": {}}, {"status": "failed"}):      # no reason in the answer: said so, not invented
            got = hs.read_head("1423", reader_of(empty), REPO)
            self.assertIn("no reason", got["note"])

    def test_neither_case_gives_a_head_and_rc_stays_2(self):      # AP3
        for reply in [LIVE_422, NOT_FOUND_404] + [r for r, _w in OTHER]:
            got = hs.read_head("1423", reader_of(reply), REPO)
            self.assertIsNone(got["sha"], reply)      # 0 shas
            rc, lines = self.go({"row-10": reply}, {"10": branch_row()})
            self.assertEqual(rc, 2, (reply, lines))
            self.assertFalse(os.path.exists(self.out_path) and self.made(), reply)      # no result was made for the row
            self.assertFalse(any("PASS" in l for l in lines), lines)

    def test_a_row_with_a_pr_is_not_read_by_branch(self):      # AP4
        calls = []
        rc, lines = self.go({}, {"10": n3a.row()}, calls)
        self.assertEqual(calls, [], lines)      # 0 branch reads for that row
        self.assertEqual(rc, 0, lines)
        self.assertEqual(sorted(self.made()), ["10"])

    def test_the_not_found_line_names_the_repo_that_was_asked(self):
        for repo in ("insyncalan/clark", "insyncalan/bifrost-2.0"):
            got = hs.read_head("1423", reader_of(LIVE_422), repo)
            self.assertEqual(got["note"], "NOT CHECKED: no branch row-1423 in %s (Dum-E answered 422)" % repo)
        calls = []
        rc, lines = self.go({"row-10": LIVE_422}, {"10": branch_row()}, calls)
        self.assertEqual(calls, [(REPO, "row-10")])      # the sweep asks bifrost, and says so
        self.assertIn("in %s" % REPO, [l for l in lines if l.startswith("NOT CHECKED: ticket 10:")][0])

    def test_the_existing_head_source_rules_are_unchanged(self):
        self.assertEqual(hs.read_head("2082", reader_of({"status": "done", "detail": {"ref": "row-2082", "sha": HEAD}}), REPO), {"ticket": "2082", "branch": "row-2082", "sha": HEAD, "note": None})
        self.assertTrue(hs.read_head("20x", reader_of(LIVE_422), REPO)["note"].startswith("NOT CHECKED: ticket '20x' is not digits only"))      # nothing is sent for a bad name
        calls = []
        hs.read_head("20x", reader_of(LIVE_422, calls), REPO)
        self.assertEqual(calls, [])

        def boom(repo, branch):
            raise OSError("down")
        self.assertEqual(hs.read_head("2082", boom, REPO)["note"], "NOT CHECKED: the read of row-2082 raised OSError")
        self.assertEqual(hs.read_head("2082", reader_of({"status": "done", "detail": {"sha": "zz"}}), REPO)["note"], "NOT CHECKED: Dum-E answered for row-2082 without a 40-hex sha")
        self.assertEqual(hs.read_head("2082", reader_of({"status": "done", "detail": {"ref": "row-1", "sha": HEAD}}), REPO)["note"], "NOT CHECKED: Dum-E answered for ref 'row-1', not row-2082")


if __name__ == "__main__":
    unittest.main()
