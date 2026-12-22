"""Row 2407 (Bifrost Defect): the merged-PR linker never read the clark merged list, so clark rows 2386 and 2387 sat at stage 2 with pr null although their PRs (#2925, #2923) merged on 18-12.
The cron links from the clark list too (second run of the linker, same apply flag, dry default); a PR links only a row of its own repo; a stage 2 row with pr null that no PR of the list names is
found by ONE search (Dum-E pr.search, at most 5 rows a run): exactly one merged PR whose title starts `Row N` links, 0 or 2+ or a failed search is NOT CHECKED, never guessed. The window stays 3 days.
Fixtures only: a fake KV, fake PR lists, a fake searcher and stub tools in a tmp dir; no network, no live KV, no Dum-E."""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import kvfake_merge as fk  # noqa: E402
from test_defect_2196 import _iso, feed, pr, row  # noqa: E402
from test_defect_2249 import Base as CronBase  # noqa: E402
import pr_link_merged as plm  # noqa: E402

BIFROST, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"
WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")


def found(n, title, merged=True):
    """a pr.search row: the search API gives no base_ref or head_sha (null)"""
    return {"number": n, "title": title, "state": "closed", "merged_at": _iso() if merged else None, "base_ref": None, "head_sha": None}


class Searcher:
    def __init__(self, by_row=None, boom=()):
        self.by_row, self.boom, self.asked = by_row or {}, set(boom), []

    def __call__(self, repo, t):
        self.asked.append((repo, t))
        if t in self.boom:
            raise RuntimeError("the search failed")
        return self.by_row.get(t, [])


def run_tool(kvl, prs, repo=None, apply=False, searcher=None, search=False):
    out, err = io.StringIO(), io.StringIO()
    argv = ["--prs", "/nonexistent/prs.json"] + (["--repo", repo] if repo else []) + (["--apply"] if apply else []) + (["--search"] if search else [])
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = plm.main(argv, kvl=kvl, prs=feed(prs), searcher=searcher)
    return rc, out.getvalue().splitlines(), err.getvalue()


def nc(out, err):
    return [x for x in out + err.splitlines() if x.startswith("NOT CHECKED")]


class Cron(CronBase):
    def fresh_clark(self, age=60):
        import json
        import time
        now = int(time.time())
        with open(os.path.join(self.pd, "merged-clark.json"), "w") as fh:
            json.dump({"written_at": now - age, "window_from": now - 3 * 86400, "prs": []}, fh)

    def test_the_cron_links_from_the_clark_list_too(self):      # AP1
        self.fresh_clark()
        rc, o, e = self.run_wrapper()
        links = [x for x in self.got() if x.startswith("link ")]
        clark = os.path.join(self.pd, "merged-clark.json")
        self.assertEqual(links, ["link --prs %s" % self.list, "link --prs %s --repo %s --search" % (clark, CLARK)], (links, o + e))
        self.assertFalse(any("--apply" in x for x in links))      # no apply flag: dry, as before
        self.go_live(move=False)
        self.run_wrapper()
        self.assertEqual(len([x for x in self.got() if x.startswith("link ") and x.endswith("--apply")]), 2)      # the one apply-link flag reaches both runs

    def test_a_clark_list_that_is_not_fresh_gets_no_second_linker_run(self):      # AP1b
        self.fresh_clark(age=3 * 3600)
        self.run_wrapper()
        self.assertEqual([x for x in self.got() if x.startswith("link ")], ["link --prs %s" % self.list])

    def test_the_window_and_the_bifrost_pass_are_unchanged(self):      # AP4
        text = open(WRAPPER).read()
        self.assertIn('CLARK_WINDOW_DAYS=${PR_MERGED_CLARK_WINDOW_DAYS:-3}', text)
        self.assertIn('step link "$PY" "$TOOL" --prs "$LIST" "${APPLYL[@]}"; L=$?', text)
        self.fresh_clark()
        self.run_wrapper(PR_MERGED_FEEDER=self.stub("feed_stub.py", "feed", rc=2))
        self.assertIn("feed --repo %s --window-days 3 --out %s" % (CLARK, os.path.join(self.pd, "merged-clark.json")), self.got())


class Guard(unittest.TestCase):
    def test_a_pr_never_links_a_row_of_the_other_repo(self):      # AP2
        k = fk.kvl({"9001": row(row=9001, gh_state={"repo": BIFROST}), "9002": row(row=9002, gh_state={"repo": CLARK}), "9003": row(row=9003)})
        rc, out, err = run_tool(k, [pr(901, "x", "Row 9001: a")], repo=CLARK, apply=True)      # a clark PR, a bifrost row
        self.assertEqual(k.bucket.row("9001").get("pr"), None)
        self.assertEqual(len([x for x in nc(out, err) if "row 9001" in x and BIFROST in x and CLARK in x]), 1, (out, err))
        rc, out, err = run_tool(k, [pr(902, "x", "Row 9002: a")], apply=True)      # a bifrost PR, a clark row
        self.assertEqual(k.bucket.row("9002").get("pr"), None)
        self.assertEqual(len([x for x in nc(out, err) if "row 9002" in x and BIFROST in x and CLARK in x]), 1, (out, err))
        rc, out, err = run_tool(k, [pr(903, "x", "Row 9003: a")], repo=CLARK, apply=True)      # a row that names no repo is the clark default (gh_state_writer.py:115-119)
        self.assertEqual((rc, k.bucket.row("9003").get("pr")), (0, 903), (out, err))
        self.assertEqual(k.bucket.updates and len(k.bucket.updates), 1)      # 3 runs, 1 write in all

    def test_the_bifrost_pass_without_repo_is_as_before(self):      # AP4b
        k = fk.kvl({"9001": row(row=9001), "9002": row(row=9002, gh_state={"repo": BIFROST})})
        rc, out, err = run_tool(k, [pr(901, "x", "Row 9001: a"), pr(902, "x", "Row 9002: a")])
        self.assertEqual([x for x in out if x.startswith("WOULD LINK")], ["WOULD LINK row 9001 -> PR 901", "WOULD LINK row 9002 -> PR 902"], (out, err))


class Search(unittest.TestCase):
    def test_a_row_older_than_the_window_is_found_by_one_search(self):      # AP3
        rows = {str(n): row(row=n) for n in (9001, 9002, 9003, 9004, 9005, 9006, 9007)}
        by_row = {"9001": [found(11, "Row 9001: the change")],
                  "9002": [],
                  "9003": [found(13, "Row 9003: a"), found(14, "Row 9003: b")],
                  "9004": [found(15, "Row 9004: x", merged=False)],
                  "9005": [found(16, "Rows 9005: x")],
                  "9006": [found(17, "Row 9006: y")],
                  "9007": [found(18, "Row 9007: z")]}
        k = fk.kvl(rows)
        s = Searcher(by_row)
        rc, out, err = run_tool(k, [], repo=CLARK, apply=True, searcher=s, search=True)
        self.assertEqual(s.asked, [(CLARK, t) for t in ("9001", "9002", "9003", "9004", "9005")], "5 rows a run, in row order")
        self.assertEqual({t: k.bucket.row(t).get("pr") for t in rows}, {"9001": 11, "9002": None, "9003": None, "9004": None, "9005": None, "9006": None, "9007": None})
        for t in ("9002", "9003", "9004", "9005"):
            self.assertEqual(len([x for x in nc(out, err) if "row %s" % t in x]), 1, (t, out, err))
        self.assertTrue([x for x in nc(out, err) if "2 row" in x and "not searched" in x], (out, err))      # the 2 rows over the cap are named
        self.assertEqual(rc, 0, (out, err))      # one link written: the skipped cases are named on stderr and make rc 2 only when nothing else came out (row 2400)

    def test_a_failed_search_is_not_checked_and_the_others_go_on(self):      # AP3b
        k = fk.kvl({"9001": row(row=9001), "9002": row(row=9002)})
        s = Searcher({"9002": [found(12, "Row 9002: a")]}, boom=("9001",))
        rc, out, err = run_tool(k, [], repo=CLARK, apply=True, searcher=s, search=True)
        self.assertEqual((k.bucket.row("9001").get("pr"), k.bucket.row("9002").get("pr")), (None, 12), (out, err))
        self.assertEqual(len([x for x in nc(out, err) if "row 9001" in x]), 1, (out, err))

    def test_no_search_without_the_flag_and_none_for_rows_the_list_names(self):      # AP3c
        k = fk.kvl({"9001": row(row=9001), "9002": row(row=9002), "9003": row(row=9003, stage=3), "9004": row(row=9004, pr=5)})
        s = Searcher()
        run_tool(k, [pr(902, "x", "Row 9002: a")], repo=CLARK, searcher=s)
        self.assertEqual(s.asked, [])      # no --search: no search
        run_tool(k, [pr(902, "x", "Row 9002: a")], repo=CLARK, searcher=s, search=True)
        self.assertEqual(s.asked, [(CLARK, "9001")], "row 9002 is named by the list, 9003 is stage 3, 9004 holds a pr")

    def test_the_logged_rows_2386_and_2387_are_linked(self):      # AP5
        k = fk.kvl({"2386": row(row=2386), "2387": row(row=2387)})
        s = Searcher({"2386": [found(2925, "Row 2386: the Critical banner leaves room for the switch")], "2387": [found(2923, "Row 2387: x")]})
        rc, out, err = run_tool(k, [], repo=CLARK, searcher=s, search=True)
        self.assertEqual([x for x in out if x.startswith("WOULD LINK")], ["WOULD LINK row 2386 -> PR 2925", "WOULD LINK row 2387 -> PR 2923"], (out, err))
        self.assertEqual((rc, k.bucket.updates), (0, []))
        rc, out, err = run_tool(k, [], repo=CLARK, apply=True, searcher=s, search=True)
        self.assertEqual((k.bucket.row("2386")["pr"], k.bucket.row("2387")["pr"]), (2925, 2923))


class RealSearcher(unittest.TestCase):
    def run_with(self, stdout, rc=0):
        import json
        seen = []

        def run(cmd, **kw):
            seen.append(cmd)
            return type("R", (), {"stdout": stdout if isinstance(stdout, str) else json.dumps(stdout), "returncode": rc})()
        return seen, run

    def test_the_search_is_one_read_op_for_row_n_and_a_cut_or_final_less_answer_raises(self):      # AP3d
        seen, run = self.run_with({"status": "done", "detail": {"prs": [found(5, "Row 9: x")], "complete": True}})
        self.assertEqual([x["number"] for x in plm.dume_searcher(CLARK, "9", run=run)], [5])
        self.assertEqual(seen[0][1:], ["pr", "search", "--repo", CLARK, "--state", "closed", "--merged", "true", "--n", "20", "Row 9", "--by", "tower", "--json"])      # row 2412: the cron has no DUME_BY and its hostname is no requester, so the search names its requester
        import gh_facts_collect
        self.assertEqual(gh_facts_collect.DUME_BY, "tower")
        for bad in ({"status": "done", "detail": {"prs": [], "complete": False}}, {"status": "failed"}, "not json", {"status": "queued", "detail": {"prs": [], "complete": True}}):
            with self.assertRaises(RuntimeError, msg=repr(bad)):
                plm.dume_searcher(CLARK, "9", run=self.run_with(bad)[1])


if __name__ == "__main__":
    unittest.main()
