"""Row 2297: merged PRs stop sitting at Build. The merged-PR feed reads a 7 day window and a second repo (clark); the mover reads both feeds; a missing `dume` on the cron PATH (the
FileNotFoundError of the checks read) is fixed in the wrapper; two merged PRs titled for one row are NOT CHECKED unless the earlier one is a recorded part of the row; the open PR list feed
(pr_link's prs.json) reads the Dum-E flat head_ref. Dry by default, no apply flag is created. Stub tools in a tmp dir; fake KV bucket; no live Dum-E, no GitHub."""
import contextlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_defect_2198 import HEAD, MSHA, WINDOW_FROM, feed_of, guarded, krow_ck, rec, APPROVE  # noqa: E402
from tests.test_defect_2249 import Base  # noqa: E402
import merged_gh_state as mg  # noqa: E402
import merged_to_5 as m5  # noqa: E402
import pr_list_feed as plf  # noqa: E402
import pr_merged_feed as feedmod  # noqa: E402

BIFROST, CLARK = "insyncalan/bifrost-2.0", "insyncalan/clark"
WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def closed_pr(n, title, merged_ago_days, **k):
    return dict({"number": n, "title": title, "state": "closed", "merged_at": iso(time.time() - merged_ago_days * 86400), "merge_commit_sha": "a" * 40, "head_sha": "b" * 40, "base_ref": "main"}, **k)


def closed_list(prs, **k):
    return dict({"state": "closed", "count": len(prs), "complete": True, "result_rows_cut": False, "pages": 1, "prs": prs}, **k)


def entry(n, title, repo, merged_at="2026-12-01T10:00:00Z"):
    return {"number": n, "title": title, "head_sha": HEAD, "merge_commit_sha": MSHA, "merged_at": merged_at, "repo": repo}


def feed_doc(entries):
    return {"written_at": int(time.time()) - 60, "window_from": WINDOW_FROM, "prs": entries}


class AP1(unittest.TestCase):
    def test_the_clark_feed_entries_carry_the_clark_repo(self):
        for repo in (CLARK, BIFROST):
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
                out = os.path.join(d, "m.json")
                rc = feedmod.main(["--out", out, "--repo", repo], reader=lambda r: closed_list([closed_pr(5, "Row 9: x", 1)]))
                self.assertEqual(rc, 0)
                doc = json.loads(Path(out).read_text())
                self.assertEqual([e.get("repo") for e in doc["prs"]], [repo])      # 1 entry, repo as asked

    def _run_two(self, k, docs):
        with tempfile.TemporaryDirectory() as d:
            files = []
            for i, doc in enumerate(docs):
                f = os.path.join(d, "f%d.json" % i)
                Path(f).write_text(json.dumps(doc))
                files += ["--prs", f]
            ks = os.path.join(d, "keeper.json")
            Path(ks).write_text(json.dumps({"reads": {"by_cid": APPROVE}, "closed_prs": {}}))
            buf = io.StringIO()
            with mock.patch.object(fk.ledger_guard, "KEEPER_STATE", ks), mock.patch.object(fk.ledger_guard, "wo_reads", lambda pr, path=None: []), \
                    mock.patch.object(fk.ledger_guard, "LOG", os.path.join(d, "l.log")), mock.patch.object(fk.ledger_guard, "KEYLOG", os.path.join(d, "k.log")), contextlib.redirect_stdout(buf):
                rc = m5.main(["--kv"] + files, opener=lambda by: k)
            return rc, buf.getvalue().splitlines()

    def test_a_clark_pr_titled_row_n_gets_would_move(self):
        for gs_repo in (CLARK, None):      # the writer keeps no repo key for a clark row, or names clark
            row = krow_ck(pr=7)
            if gs_repo:
                row["gh_state"]["repo"] = gs_repo
            else:
                del row["gh_state"]["repo"]
            k = guarded({"1": row})
            # PR 9 also exists in bifrost with another row's title: the numbers collide, the title and the repo decide
            docs = [feed_doc([entry(7, "Row 77: other", BIFROST)]), feed_doc([entry(7, "Row 1: clark work", CLARK)])]
            rc, out = self._run_two(k, docs if gs_repo else docs[::-1])      # either file order
            moves = [x for x in out if x.startswith("WOULD MOVE")]
            self.assertEqual(len(moves), 1, (gs_repo, out))      # 2 repos read, 1 WOULD MOVE
            self.assertIn("ticket 1", moves[0])
            self.assertEqual(k.bucket.updates, [])      # dry: nothing written
        self.assertEqual(rc, 0, out)

    def test_the_same_number_in_both_repos_titled_for_one_row_is_not_checked(self):
        row = krow_ck(pr=7)
        del row["gh_state"]["repo"]
        k = guarded({"1": row})
        rc, out = self._run_two(k, [feed_doc([entry(7, "Row 1: a", BIFROST)]), feed_doc([entry(7, "Row 1: b", CLARK)])])
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1") for x in out), out)
        self.assertFalse(any("WOULD MOVE" in x for x in out))

    def test_one_feed_still_works_unchanged(self):
        k = guarded({"1": krow_ck(pr=7)})
        rc, out = self._run_two(k, [feed_doc([entry(7, "Row 1: a", BIFROST)])])
        self.assertEqual(len([x for x in out if x.startswith("WOULD MOVE")]), 1, out)


class AP2(unittest.TestCase):
    def test_the_window_is_seven_days_and_a_cut_read_is_not_checked(self):
        self.assertEqual(feedmod.WINDOW_DAYS, 7)
        now = int(time.time())
        five, nine = closed_pr(11, "Row 1: a", 5), closed_pr(12, "Row 2: b", 9)
        out, wf, dropped, counted = feedmod.entries_of(closed_list([five, nine]), now)
        self.assertEqual([e["number"] for e in out], [11])      # 5 days old is inside, 9 days old is outside
        self.assertEqual(wf, now - 7 * 86400)
        rows = [closed_pr(1000 + i, "Row %d: x" % i, 1) for i in range(1001)]
        with self.assertRaises(feedmod.NotChecked) as cm:      # a cut read of 1001 rows is never a partial list
            feedmod.entries_of(closed_list(rows, result_rows_cut=True), now)
        self.assertIn("result_rows_cut", str(cm.exception))
        with tempfile.TemporaryDirectory() as d:
            target = os.path.join(d, "m.json")
            Path(target).write_text("old")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = feedmod.main(["--out", target], reader=lambda r: closed_list(rows, result_rows_cut=True))
            self.assertEqual((rc, Path(target).read_text()), (2, "old"))      # 1 NOT CHECKED line, the old list kept
            self.assertEqual(err.getvalue().count("NOT CHECKED"), 1)


class AP6(unittest.TestCase):
    """clark: ~2000 closed PRs share one updated_at minute, so a 7 day read is ~2100 rows over 21 pages (read live 09-12). The read asks for 24 pages and accepts a complete 2100 row reply."""
    def test_the_feed_asks_for_24_pages_and_accepts_a_complete_2100_row_read(self):
        self.assertEqual(feedmod.MAX_PAGES, 24)
        sent = []

        class Mod:
            @staticmethod
            def send(op, repo, n, payload, requester, key, wait=0):
                sent.append(payload)
                return {"status": "done", "detail": {}}

            @staticmethod
            def ok(res):
                return True
        Mod.send = staticmethod(lambda op, repo, n, payload, requester, key, wait=0: (sent.append(payload), {"status": "done", "detail": closed_list([], pages=21)})[1])
        feedmod.live_reader(wo=tempfile.gettempdir(), dume=Mod)(CLARK)
        self.assertEqual(sent[0]["max_pages"], 24)
        rows = [closed_pr(3000 + i, "Row %d: x" % i, 1) for i in range(2100)]
        out, wf, dropped, counted = feedmod.entries_of(closed_list(rows, pages=21), int(time.time()))
        self.assertEqual(len(out), 2100)
        with self.assertRaises(feedmod.NotChecked):      # 25 pages is out of range, never a partial list
            feedmod.entries_of(closed_list(rows, pages=25), int(time.time()))
        with self.assertRaises(feedmod.NotChecked):      # a reply cut for size is refused even when 2100 rows came back
            feedmod.entries_of(closed_list(rows, pages=21, result_rows_cut=True), int(time.time()))


class Wrapper(Base):
    def setUp(self):
        super().setUp()
        self.clark = os.path.join(self.pd, "merged-clark.json")
        self.feed = self.stub("feed_stub.py", "feed", rc=2)      # a feeder that writes nothing, and says what it was asked
        self.gstate = self.stub("gstate_stub.py", "gstate")

    def fresh_clark(self, age=60):
        now = int(time.time())
        Path(self.clark).write_text(json.dumps({"written_at": now - age, "window_from": now - 7 * 86400, "prs": []}))


class AP4(unittest.TestCase):
    def plan(self, row, entries):
        prs, wf = m5.feed_to_prs(feed_of({str(n): rec(pr=n, title="Row 5", merged_at=at) for n, at in entries}))
        return m5.plan_row("5", row, prs, window_from=wf)

    def row(self, pr, **k):
        r = krow_ck(pr=pr)
        r.update(k)
        return r

    EARLY, LATE = "2026-12-01T10:00:00Z", "2026-12-02T10:00:00Z"

    def test_two_prs_titled_for_one_row_are_not_checked_unless_a_part(self):
        two = [(10, self.EARLY), (11, self.LATE)]
        kind, _e, line = self.plan(self.row(11), two)      # no recorded part: NOT CHECKED, both numbers listed
        self.assertEqual(kind, "not_checked")
        self.assertIn("10", line)
        self.assertIn("11", line)
        kind, _e, line = self.plan(self.row(11, parts=[10]), two)      # the earlier one is a recorded part: the later merged_at PR is the row's PR
        self.assertEqual(kind, "candidate", line)
        kind, _e, line = self.plan(self.row(10, parts=[10]), two)      # the row pr is the earlier one: not the later merged_at PR
        self.assertEqual(kind, "not_checked", line)
        kind, _e, line = self.plan(self.row(11, parts=[99]), two)      # a part list that does not name the earlier PR
        self.assertEqual(kind, "not_checked", line)
        kind, _e, line = self.plan(self.row(12, parts=[10, 11]), two + [(12, "2026-12-03T10:00:00Z")])      # three PRs, both earlier ones recorded
        self.assertEqual(kind, "candidate", line)
        kind, _e, line = self.plan(self.row(12, parts=[10]), two + [(12, "2026-12-03T10:00:00Z")])      # three PRs, one earlier one not recorded
        self.assertEqual(kind, "not_checked", line)
        kind, _e, line = self.plan(self.row(11, parts=[10]), [(10, self.LATE), (11, self.LATE)])      # same merged_at: the later one is not known
        self.assertEqual(kind, "not_checked", line)
        kind, _e, line = self.plan(self.row(11, parts="10"), two)      # a parts value that is not a list
        self.assertEqual(kind, "not_checked", line)


class AP5(Wrapper):
    def test_the_cron_wrapper_runs_both_repos_in_dry_mode(self):
        self.mover = self.stub("mover_stub.py", "move")
        self.fresh_clark()
        rc, o, e = self.run_wrapper(PR_MERGED_MOVER=self.mover)
        self.assertEqual(rc, 0, o + e)
        got = self.got()
        self.assertIn("gstate --kv --prs %s" % self.list, got)      # bifrost step, as before
        self.assertIn("gstate --kv --repo %s --prs %s --state %s" % (CLARK, self.clark, os.path.join(self.pd, "gstate-failed-clark.json")), got)
        self.assertIn("move --kv --prs %s --prs %s --flag-stuck %s" % (self.list, self.clark, os.path.join(self.pd, "stuck-seen.json") + " --read-old 5"), got)      # clark-plan #2413: the mover step also reads at most 5 old PRs by their own read
        self.assertEqual([x for x in got if x.startswith("feed")], ["feed --out %s" % self.list, "feed --repo %s --window-days 3 --out %s" % (CLARK, self.clark)])
        self.assertEqual([x for x in got if "--apply" in x], [])      # no apply file: every step stays dry
        self.assertEqual(len(self.log_lines()), 1)
        self.assertIn("clark=ran", self.log_lines()[0])

    def test_a_clark_list_that_is_not_fresh_leaves_the_bifrost_steps_unchanged(self):
        self.mover = self.stub("mover_stub.py", "move")
        self.fresh_clark(age=3 * 3600)
        rc, o, e = self.run_wrapper(PR_MERGED_MOVER=self.mover)
        got = self.got()
        self.assertIn("move --kv --prs %s --flag-stuck %s" % (self.list, os.path.join(os.path.dirname(self.list), "stuck-seen.json") + " --read-old 5"), got)
        self.assertFalse(any("clark" in x and not x.startswith("feed") for x in got), got)
        self.assertIn("clark=skipped", self.log_lines()[0])

    def test_the_apply_flags_stay_the_only_way_to_write(self):
        self.mover = self.stub("mover_stub.py", "move")
        self.fresh_clark()
        Path(os.path.join(self.pd, "apply-gstate")).write_text("live\n")
        rc, o, e = self.run_wrapper(PR_MERGED_MOVER=self.mover)
        self.assertEqual(sorted(x.split()[0] for x in self.got() if "--apply" in x), ["gstate", "gstate"])      # the gstate flag reaches both repo passes, nothing else
        self.assertFalse(os.path.exists(os.path.join(self.pd, "apply-link")))
        self.assertFalse(os.path.exists(os.path.join(self.pd, "apply-move")))


class OpenListFeed(unittest.TestCase):
    def test_pr_list_feed_reads_the_dume_flat_head_ref(self):
        d = {"state": "open", "count": 2, "complete": True, "result_rows_cut": False, "pages": 1,
             "prs": [{"number": 1227, "title": "Row 2298: x", "state": "open", "head_sha": "c" * 40, "head_ref": "parker-2298-guard", "base_ref": "main"},
                     {"number": 1228, "title": "Row 1: y", "state": "open", "head": {"ref": "old-shape"}}]}
        out = plf.entries_of(d)
        self.assertEqual([(x["number"], x["head"]["ref"]) for x in out], [(1227, "parker-2298-guard"), (1228, "old-shape")])
        bad = dict(d, prs=[{"number": 1, "title": "t", "state": "open"}, d["prs"][1]], count=2)      # no head branch at all stays NOT CHECKED
        with self.assertRaises(plf.NotChecked):
            plf.entries_of(bad)


if __name__ == "__main__":
    unittest.main()
