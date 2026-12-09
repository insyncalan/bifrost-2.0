"""Row 2303: tools/pr_merged_feed.py takes an optional --window-days N (1 to 30, a whole number) that sets the window of that ONE run (the default stays WINDOW_DAYS 7, so the bifrost
pass is unchanged); the clark pass of tools/pr_merged_cron.sh passes its own smaller value and the bifrost pass passes none. A cut read (result_rows_cut not exactly False) is still NOT CHECKED
rc 2 with nothing written, MAX_PAGES stays 24. A bad value is refused before any read. window_from follows the window given.
Fake readers, a stub Dum-E module, the wrapper text read as a file; no live Dum-E, no GitHub, no crontab."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pr_merged_feed as feedmod  # noqa: E402

CLARK, BIFROST = "insyncalan/clark", "insyncalan/bifrost-2.0"
WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def closed_pr(n, merged_ago_days):
    return {"number": n, "title": "Row %d: x" % n, "state": "closed", "merged_at": iso(time.time() - merged_ago_days * 86400), "merge_commit_sha": "a" * 40, "head_sha": "b" * 40, "base_ref": "main"}


def closed_list(prs, **k):
    return dict({"state": "closed", "count": len(prs), "complete": True, "result_rows_cut": False, "pages": 1, "prs": prs}, **k)


def run(argv, reader):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = feedmod.main(argv, reader=reader)
    return rc, out.getvalue(), err.getvalue()


class StubDume:
    """a stand-in for dume_client: records the pr.list payload"""
    def __init__(self):
        self.payloads = []

    def send(self, op, repo, target, payload, requester, key, wait=90):
        self.payloads.append(payload)
        return {"status": "done", "detail": closed_list([])}

    @staticmethod
    def ok(res):
        return isinstance(res, dict) and res.get("status") == "done"


class Window(unittest.TestCase):
    def since_of(self, **k):
        stub = StubDume()
        feedmod.live_reader(wo=ROOT, dume=stub, **k)(CLARK)
        s = stub.payloads[0]["since"]
        self.assertEqual(stub.payloads[0]["max_pages"], 24)      # the cap is not raised
        return time.mktime(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")) - time.timezone

    def test_window_days_sets_the_window_and_the_default_stays_7(self):      # AP1
        now = time.time()
        self.assertEqual(feedmod.WINDOW_DAYS, 7)
        self.assertAlmostEqual(now - self.since_of(), 7 * 86400 + 3600, delta=30)      # no argument: 7 days and the hour of margin, as before
        self.assertAlmostEqual(now - self.since_of(window_days=3), 3 * 86400 + 3600, delta=30)      # 1 run with 3 days
        seen = []
        real = feedmod.live_reader

        def spy(*a, **k):
            seen.append(k.get("window_days", "default"))
            return lambda repo: closed_list([])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(feedmod, "live_reader", spy):
            run(["--out", os.path.join(d, "a.json")], None)
            run(["--out", os.path.join(d, "b.json"), "--window-days", "3"], None)
        self.assertEqual(seen, [7, 3])      # main passes the window it was given, 7 without the flag
        self.assertIs(feedmod.live_reader, real)

    def test_the_cron_passes_a_clark_window_and_none_for_bifrost(self):      # AP2
        text = Path(WRAPPER).read_text()
        clark = [x for x in text.splitlines() if x.startswith('"$PY" "$FEEDER"') and "--repo" in x]
        bifrost = [x for x in text.splitlines() if x.startswith('"$PY" "$FEEDER"') and "--repo" not in x]
        self.assertEqual((len(clark), len(bifrost)), (1, 1))      # 1 clark pass, 1 bifrost pass
        self.assertIn("--window-days", clark[0])
        self.assertNotIn("--window-days", bifrost[0])      # 0 on bifrost
        m = re.search(r"CLARK_WINDOW_DAYS=\$\{PR_MERGED_CLARK_WINDOW_DAYS:-([0-9]+)\}", text)
        self.assertIsNotNone(m)
        self.assertTrue(1 <= int(m.group(1)) < feedmod.WINDOW_DAYS, m.group(1))      # smaller than the 7 of the bifrost pass
        self.assertIn('--window-days "$CLARK_WINDOW_DAYS"', clark[0])

    def test_a_cut_read_at_the_clark_window_writes_nothing_rc_2(self):      # AP3
        self.assertEqual(feedmod.MAX_PAGES, 24)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "merged-clark.json")
            rc, o, e = run(["--out", out, "--repo", CLARK, "--window-days", "3"], lambda r: closed_list([closed_pr(5, 1)], result_rows_cut=True))
            self.assertEqual(rc, 2)
            self.assertIn("result_rows_cut", e)
            self.assertEqual(os.listdir(d), [])      # 0 files written
            Path(out).write_text('{"old": true}')      # an old list is kept, not replaced
            rc, o, e = run(["--out", out, "--repo", CLARK, "--window-days", "3"], lambda r: closed_list([closed_pr(5, 1)], result_rows_cut=None))
            self.assertEqual(rc, 2)
            self.assertEqual(Path(out).read_text(), '{"old": true}')

    def test_a_bad_window_days_is_refused_before_any_read(self):      # AP4
        def never(repo):
            raise AssertionError("a read was made")
        for bad in ("0", "31", "abc", "2.5", "-1", "٣", ""):
            with tempfile.TemporaryDirectory() as d:
                rc, o, e = run(["--out", os.path.join(d, "m.json"), "--window-days=%s" % bad], never)
                self.assertEqual(rc, 2, bad)
                self.assertIn("NOT CHECKED", e, bad)
                self.assertIn("--window-days", e, bad)
                self.assertEqual(os.listdir(d), [], bad)
        for good in ("1", "30"):
            with tempfile.TemporaryDirectory() as d:
                rc, o, e = run(["--out", os.path.join(d, "m.json"), "--window-days=%s" % good], lambda r: closed_list([closed_pr(5, 0.5)]))
                self.assertEqual(rc, 0, (good, e))

    def test_window_from_follows_the_window_days(self):      # AP5
        for flag, days in (([], 7), (["--window-days", "3"], 3), (["--window-days", "10"], 10)):
            with tempfile.TemporaryDirectory() as d:
                out = os.path.join(d, "m.json")
                rc, o, e = run(["--out", out, "--repo", CLARK, *flag], lambda r: closed_list([closed_pr(5, 1), closed_pr(6, 5), closed_pr(7, 8)]))
                self.assertEqual(rc, 0, e)
                doc = json.loads(Path(out).read_text())
                self.assertAlmostEqual(doc["window_from"], time.time() - days * 86400, delta=30)      # now minus N days
                self.assertEqual([p["number"] for p in doc["prs"]], [n for n, ago in ((5, 1), (6, 5), (7, 8)) if ago < days])      # a PR merged before the window is not in the file


if __name__ == "__main__":
    unittest.main()
