"""Row 2258: the merged-PR feeder accepts a closed list that Dum-E read in several pages (pages 2 up to MAX_PAGES) when Dum-E says it is complete, and still writes nothing when the list is cut, incomplete or its counts do not match.
Everything is injected: a fake reader, a temp folder; any subprocess call fails the test. No live Dum-E, no GitHub. No test is skipped."""
import contextlib
import datetime
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
DAY = 86400
OLD = '{"old": true}\n'


def feed():
    import pr_merged_feed
    return pr_merged_feed


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(n):
    return "%040x" % (n * 7919 + 12345)


def pr(n, age_days=1.0):
    return {"number": n, "title": "Row %d: t" % n, "state": "closed", "merged_at": iso(time.time() - age_days * DAY),
            "merge_commit_sha": sha(n), "head_sha": sha(n + 1), "base_ref": "main"}


def reply(n=130, **over):
    prs = [pr(i) for i in range(1, n + 1)]
    d = {"state": "closed", "count": n, "pages": 2, "complete": True, "prs": prs, "result_rows_cut": False}
    d.update(over)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name
        self.out = os.path.join(t.name, "merged.json")
        with open(self.out, "w") as fh:
            fh.write(OLD)

    def run_feed(self, res):
        o, e, calls = io.StringIO(), io.StringIO(), []

        def reader(repo):
            calls.append(repo)
            return res
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("a subprocess was started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a subprocess was started")):
            rc = feed().main(["--out", self.out], reader=reader)
        return rc, o.getvalue(), e.getvalue(), calls

    def kept(self):
        with open(self.out) as fh:
            self.assertEqual(fh.read(), OLD)
        self.assertEqual(os.listdir(self.dir), ["merged.json"])      # no temp left behind

    def data(self):
        with open(self.out) as fh:
            return json.load(fh)


class Pages(Base):
    def test_a_complete_reply_with_two_pages_is_written(self):      # AP1
        res = reply(130, pages=2, rows_shown=130)
        rc, o, e, _ = self.run_feed(res)
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], list(range(1, 131)))
        self.assertIn("wrote 130 merged PRs", o)
        self.assertEqual(os.listdir(self.dir), ["merged.json"])
        rc, o, e, _ = self.run_feed(reply(5, pages=10))      # the cap itself is a whole read
        self.assertEqual(rc, 0, e)

    def test_a_bad_or_too_big_pages_value_keeps_the_old_file(self):      # AP2
        for v in (11, 0, -1, "x", 2.5, True, 100000):
            self.setUp()
            rc, o, e, _ = self.run_feed(reply(3, pages=v))
            self.assertEqual(rc, 2, repr(v))
            self.assertIn("NOT CHECKED", e, repr(v))
            self.assertIn("pages=%r" % (v,), e, repr(v))
            self.assertNotIn("Traceback", e)
            self.kept()

    def test_an_incomplete_reply_with_two_pages_is_still_not_checked(self):      # AP3
        short = reply(3)
        short["prs"] = short["prs"][:2]                          # count 3, two entries
        cases = {"not complete": reply(3, complete=False), "complete missing": {k: v for k, v in reply(3).items() if k != "complete"},
                 "rows cut": reply(3, result_rows_cut=True), "count differs": short, "rows_shown differs": reply(3, rows_shown=2),
                 "more pages marker": reply(3, has_more=True)}
        for name, res in cases.items():
            self.setUp()
            rc, o, e, _ = self.run_feed(res)
            self.assertEqual(rc, 2, name)
            self.assertIn("NOT CHECKED", e, name)
            self.kept()

    def test_a_one_page_reply_is_unchanged(self):      # AP4
        runs = []
        for res in (reply(4, pages=1), {k: v for k, v in reply(4).items() if k != "pages"}):
            self.setUp()
            rc, o, e, _ = self.run_feed(res)
            self.assertEqual(rc, 0, e)
            d = self.data()
            d.pop("written_at")
            runs.append(d)
            self.assertEqual(os.listdir(self.dir), ["merged.json"])
        self.assertEqual(runs[0], runs[1])
        self.assertEqual([p["number"] for p in runs[0]["prs"]], [1, 2, 3, 4])

    def test_the_feed_still_makes_one_dume_read_and_nothing_else(self):      # AP5
        rc, o, e, calls = self.run_feed(reply(3, pages=2))
        self.assertEqual((rc, len(calls)), (0, 1))      # the stub fails on any subprocess
        self.assertIn("pages 2", o)
        self.assertIn("wrote 3 merged PRs", o)


if __name__ == "__main__":
    unittest.main()
