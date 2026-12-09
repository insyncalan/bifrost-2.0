"""Row 2292: tools/merged_to_5.py (the mover, row 2198) accepts a PR of insyncalan/clark when the row's gh_state names no other repo (the clark default: the writer keeps no repo key
for clark) or names clark; a bifrost PR is accepted as before. A record whose repo differs from the row's gh_state repo, an empty repo and a third repo stay NOT CHECKED. A record that
carries checks needs the last success of 'Tests passed' and 'Scan' for clark ('Bifrost CI' and 'Scan' for bifrost, unchanged). The guard (merge_gate, ledger_guard) is NOT touched.
Pure plan_row calls on the plan of the one-row feed; no KV, no GitHub."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests.test_defect_2198 import HEAD, MSHA, feed_of, rec  # noqa: E402
import merged_to_5 as m5  # noqa: E402

BIFROST, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"
CLARK_RUNS = [["Tests passed", "success", 1], ["Scan", "success", 2]]
BIFROST_RUNS = [["Bifrost CI", "success", 1], ["Scan", "success", 2]]


def row(repo=None, **k):
    g = dict(pr=7, head_sha=HEAD, merged_at="2026-12-01T10:00:00Z", merge_sha=MSHA, pr_state="merged", checks={"runs": [r + [HEAD] for r in CLARK_RUNS]})
    if repo is not None:
        g["repo"] = repo
    return dict(dict(row=1, stage=2, pr=7, title="t", owner="o", stage_numbering=2, gh_state=g), **k)


def plan(r, **recs):
    prs, wf = m5.feed_to_prs(feed_of({"7": rec(**recs)}))
    return m5.plan_row("1", r, prs, window_from=wf)


class Repo2292(unittest.TestCase):
    def test_a_clark_row_merged_on_its_head_is_a_candidate(self):
        for r in (row(), row(repo=CLARK)):      # the writer keeps no repo key for clark; an explicit clark repo is the same
            kind, env, line = plan(r, repo=CLARK, checks=None)
            self.assertEqual((kind, line), ("candidate", "stage 2 -> 5, PR 7 MERGED on head %s" % HEAD))      # 1 clark row = 1 candidate
            self.assertEqual(env["event"]["gh_state_facts"]["repo"], CLARK)
        kind, env, line = plan(row(), repo=CLARK, checks=CLARK_RUNS)      # the record carries its own checks: Tests passed and Scan
        self.assertEqual(kind, "candidate", line)

    def test_a_record_for_the_other_repo_is_not_checked_naming_both(self):
        kind, env, line = plan(row(repo=BIFROST), repo=CLARK, checks=None)      # a clark record, a bifrost row
        self.assertEqual((kind, env), ("not_checked", None))
        self.assertIn(CLARK, line)
        self.assertIn(BIFROST, line)
        kind, env, line = plan(row(repo=CLARK), repo=BIFROST, checks=None)      # a bifrost record, a clark row
        self.assertEqual((kind, env), ("not_checked", None))
        self.assertIn(CLARK, line)
        self.assertIn(BIFROST, line)

    def test_an_unknown_repo_stays_not_checked(self):
        for bad in ("", "insyncalan/other"):
            kind, env, line = plan(row(), repo=bad, checks=None)
            self.assertEqual((kind, env), ("not_checked", None), bad)
            self.assertIn(repr(bad), line)
        kind, env, line = plan(row(repo="insyncalan/other"), repo=CLARK, checks=None)      # the row names a third repo
        self.assertEqual(kind, "not_checked")

    def test_clark_checks_need_tests_passed_and_scan(self):
        kind, _e, line = plan(row(), repo=CLARK, checks=CLARK_RUNS)
        self.assertEqual(kind, "candidate", line)      # 1 clark pass
        for name, runs in (("scan failing", [["Tests passed", "success", 1], ["Scan", "failure", 2]]), ("scan missing", [["Tests passed", "success", 1]]),
                           ("tests failing", [["Tests passed", "failure", 1], ["Scan", "success", 2]]), ("bifrost name only", BIFROST_RUNS)):
            kind, env, line = plan(row(), repo=CLARK, checks=runs)
            self.assertEqual((kind, env), ("not_checked", None), name)      # 1 clark fail (4 shapes)
            self.assertIn("Tests passed", line, name)
        kind, _e, line = plan(row(repo=BIFROST), repo=BIFROST, checks=BIFROST_RUNS)      # bifrost unchanged
        self.assertEqual(kind, "candidate", line)
        kind, _e, line = plan(row(repo=BIFROST), repo=BIFROST, checks=CLARK_RUNS)      # a bifrost record still needs 'Bifrost CI'
        self.assertEqual(kind, "not_checked")
        self.assertIn("Bifrost CI", line)


if __name__ == "__main__":
    unittest.main()
