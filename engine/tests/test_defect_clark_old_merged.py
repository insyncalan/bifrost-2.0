"""Clark-plan #2413 (Wanda WO-M74047 / WO-M74344): the clark merged list is a 3 day window, so a stage 4 clark row whose PR merged earlier was NOT CHECKED forever ("merged before window_from") and never reached 5. merged_to_5 --read-old N proves such a row by ONE read of its own PR (`pr get`, at most N a run); the record it builds (by_read) passes the same plan_row checks (title Row <row>, head = row head, repo, Tests and Scan on the row) without the feed window. A read that fails, is for another PR or says not merged leaves the row NOT CHECKED. Fakes only: no KV, no GitHub."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
from tests.test_defect_2198 import HEAD, MSHA, feed_of  # noqa: E402
from tests.test_defect_merged_to_5_repo import CLARK, row  # noqa: E402
import merged_to_5 as m5  # noqa: E402

OLD_AT = "2026-11-10T10:00:00Z"      # before the window start of feed_of (about 2026-11-18)


def detail(n=7, merged=True, merged_at=OLD_AT, title="Row 1: x", head=HEAD, msha=MSHA):
    """the shape the live DumeClient.pr returns: the dume envelope, the PR under detail"""
    return {"status": "done", "detail": {"pr": {"number": n, "title": title, "state": "closed", "merged": merged, "merged_at": merged_at if merged else None, "merge_commit_sha": msha, "head_sha": head}}}


def old_row():
    r = row(repo=CLARK)
    r["gh_state"]["merged_at"] = OLD_AT
    return r


def feeds():
    return m5.feed_to_prs(feed_of({}))      # an empty clark feed: PR 7 is outside the window


class Getter:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, n, repo):
        self.calls.append((n, repo))
        a = self.answers.get(n)
        if isinstance(a, Exception):
            raise a
        return a


class ReadOld(unittest.TestCase):
    def test_ap1_an_old_merged_clark_row_is_proved_by_its_own_pr_and_is_a_candidate(self):
        prs, wf = feeds()
        r = old_row()
        self.assertEqual(m5.plan_row("1", r, prs, window_from=wf)[0], "not_checked")      # today: stuck
        g = Getter({7: detail()})
        more, lines = m5.read_old({"1": r}, prs, g, 5)
        self.assertEqual((lines, g.calls), ([], [(7, CLARK)]))
        prs.update(more)
        kind, env, line = m5.plan_row("1", r, prs, window_from=wf)
        self.assertEqual((kind, line), ("candidate", "stage 4 -> 5, PR 7 MERGED on head %s" % HEAD))

    def test_ap2_a_failed_wrong_or_unmerged_read_adds_nothing_and_says_so(self):
        prs, wf = feeds()
        r = old_row()
        for name, ans in {"raises": RuntimeError("x"), "none": None, "not merged": detail(merged=False), "other PR": detail(n=8), "no merged_at": detail(merged_at=None),
                     "queued": {"status": "queued"}, "failed": {"status": "failed"}, "the bare pr object without the envelope": detail()["detail"]}.items():
            more, lines = m5.read_old({"1": r}, prs, Getter({7: ans}), 5)
            self.assertEqual(more, {}, name)
            self.assertEqual(len(lines), 1, name)
            self.assertTrue(lines[0].startswith("NOT CHECKED: ticket 1: "), lines)
            self.assertEqual(m5.plan_row("1", r, prs, window_from=wf)[0], "not_checked", name)

    def test_ap2b_a_read_for_another_row_or_head_still_refuses_in_plan_row(self):
        prs, wf = feeds()
        r = old_row()
        more, _ = m5.read_old({"1": r}, prs, Getter({7: detail(title="Row 2: x")}), 5)
        self.assertEqual(m5.plan_row("1", r, dict(prs, **more), window_from=wf)[0], "not_checked")      # title of another row
        more, _ = m5.read_old({"1": r}, prs, Getter({7: detail(head="d" * 40)}), 5)
        self.assertEqual(m5.plan_row("1", r, dict(prs, **more), window_from=wf)[0], "refused")      # merged on another head than the row head

    def test_ap3_at_most_n_reads_a_run_and_the_rest_are_named(self):
        prs, _ = feeds()
        rows = {str(i): dict(row(repo=CLARK), pr=100 + i) for i in range(1, 5)}
        g = Getter({})
        more, lines = m5.read_old(rows, prs, g, 2)
        self.assertEqual(len(g.calls), 2)
        self.assertEqual([x.split(":")[1] for x in lines if "was not read" in x], [" ticket 3", " ticket 4"])

    def test_ap4_rows_the_feed_has_or_that_are_not_stage_4_or_have_no_repo_are_not_read(self):
        one, _ = m5.feed_to_prs(feed_of({"7": {"state": "MERGED", "pr": 7, "head_sha": HEAD, "merged_at": "2026-12-20T10:00:00Z", "merge_sha": MSHA, "repo": CLARK, "title": "Row 1"}}))
        prs = {m5.repo_key(CLARK, 7): one["7"]}      # as _load_many keys a clark record
        g = Getter({})
        rows = {"1": row(repo=CLARK), "2": dict(row(repo=CLARK), stage=3, pr=9), "3": dict(row(), pr=10), "4": dict(row(repo="insyncalan/other"), pr=11)}
        more, lines = m5.read_old(rows, prs, g, 5)
        self.assertEqual((more, lines, g.calls), ({}, [], []))      # 1 is in the feed, 2 is stage 3, 3 names no repo, 4 an unknown repo

    def test_ap5_without_the_option_nothing_changes(self):
        prs, wf = feeds()
        kind, _e, line = m5.plan_row("1", row(repo=CLARK), prs, window_from=wf)
        self.assertEqual(kind, "not_checked")
        self.assertIn("not in the merged feed", line)

    def test_ap6_the_cron_mover_step_reads_at_most_5_old_prs_and_the_cli_bounds_n(self):
        with open(os.path.join(HERE, "..", "..", "tools", "pr_merged_cron.sh")) as f:
            self.assertIn('--flag-stuck "$D/stuck-seen.json" --read-old 5 "${APPLYM[@]}"', f.read())
        self.assertEqual(m5.main(["--kv", "--prs", "x.json", "--read-old", "99"], opener=lambda by: None), 2)      # a bad feed file or a bad N: refused before anything is written


if __name__ == "__main__":
    unittest.main()
