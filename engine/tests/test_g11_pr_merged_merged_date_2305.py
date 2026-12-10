"""Ticket 2305: the clark pass of the merged-PR feed asks Dum-E pr.list with merged_since (the merge-date lower bound, ISO) besides the updated-time `since`
(3600 s margin kept) and max_pages 24, so a bulk touch of ~2300 closed PRs does not hide the few merged ones. Dum-E then keeps only rows merged at or after merged_since
before its cut. The bifrost pass (no --repo) sends the same call as before, no merged_since. A cut read is still NOT CHECKED rc 2, 0 files written, old file kept.
A Dum-E that ignores merged_since keeps the old behaviour (a cut reply stays refused). Fake readers and a stub Dum-E; no live Dum-E, no GitHub, no crontab."""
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
ISO = "%Y-%m-%dT%H:%M:%SZ"


def iso(t):
    return time.strftime(ISO, time.gmtime(t))


def pr(n, merged_ago_days=None):
    """a closed PR, touched just now; merged_ago_days None = closed, not merged"""
    return {"number": n, "title": "Row %d: x" % n, "state": "closed", "updated_at": iso(time.time()),
            "merged_at": None if merged_ago_days is None else iso(time.time() - merged_ago_days * 86400),
            "merge_commit_sha": "a" * 40, "head_sha": "b" * 40, "base_ref": "main"}


def closed_list(prs, **k):
    return dict({"state": "closed", "count": len(prs), "complete": True, "result_rows_cut": False, "pages": 1, "prs": prs}, **k)


class StubDume:
    """a stand-in for dume_client. honours merged_since like the patched tower: it keeps rows with merged_at >= merged_since BEFORE the cut (300 rows). Without merged_since
    (or with honour=False) a read of more than 300 rows is cut."""
    def __init__(self, rows, honour=True):
        self.rows, self.honour, self.payloads = rows, honour, []

    def send(self, op, repo, target, payload, requester, key, wait=90):
        self.payloads.append(payload)
        rows = self.rows
        if self.honour and "merged_since" in payload:
            rows = [p for p in rows if p["merged_at"] is not None and p["merged_at"] >= payload["merged_since"]]
        if len(rows) > 300:
            return {"status": "done", "detail": closed_list(rows[:300], count=300, complete=False, result_rows_cut=True)}
        return {"status": "done", "detail": closed_list(rows)}

    @staticmethod
    def ok(res):
        return isinstance(res, dict) and res.get("status") == "done"


def run(argv, stub=None, reader=None):
    out, err = io.StringIO(), io.StringIO()
    real = feedmod.live_reader
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(
            feedmod, "live_reader", lambda **k: real(wo=ROOT, dume=stub, **k)):
        rc = feedmod.main(argv, reader=reader)
    return rc, out.getvalue(), err.getvalue()


def secs(s):
    return time.mktime(time.strptime(s, ISO)) - time.timezone


class MergedDate(unittest.TestCase):
    def test_a_bulk_touch_does_not_hide_the_merged_prs(self):      # AP1
        rows = [pr(1000 + i, None) for i in range(2288)] + [pr(5000 + i, 0.5 + i * 0.1) for i in range(12)]
        self.assertEqual(len(rows), 2300)
        stub = StubDume(rows)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "merged-clark.json")
            rc, o, e = run(["--out", out, "--repo", CLARK, "--window-days", "3"], stub)
            self.assertEqual(rc, 0, e)
            self.assertNotIn("NOT CHECKED", e)
            doc = json.loads(Path(out).read_text())
            self.assertEqual(len(doc["prs"]), 12)
            self.assertEqual([p["number"] for p in doc["prs"]], list(range(5000, 5012)))

    def test_the_window_is_the_merge_date_not_the_update_date(self):      # AP2
        rows = [pr(10, 40), pr(11, 1)]      # 10: touched now, merged 40 days ago; 11: merged 1 day ago
        stub = StubDume(rows)
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "m.json")
            rc, o, e = run(["--out", out, "--repo", CLARK, "--window-days", "3"], stub)
            self.assertEqual(rc, 0, e)
            self.assertEqual([p["number"] for p in json.loads(Path(out).read_text())["prs"]], [11])
        p = stub.payloads[0]
        self.assertAlmostEqual(time.time() - secs(p["merged_since"]), 3 * 86400, delta=30)      # merged_since = now - window
        self.assertAlmostEqual(time.time() - secs(p["since"]), 3 * 86400 + 3600, delta=30)      # since keeps its hour of margin
        self.assertRegex(p["merged_since"], r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
        self.assertEqual(p["state"], "closed")
        # membership is by merged_at, not updated: a reply that ignores the filter still leaves the 40 day PR out
        out2, wf, dropped, counted = feedmod.entries_of(closed_list(rows), int(time.time()), CLARK, 3)
        self.assertEqual([e["number"] for e in out2], [11])

    def test_a_cut_read_is_still_refused_on_the_new_path(self):      # AP3
        self.assertEqual(feedmod.MAX_PAGES, 24)
        for cut in (True, None, "missing", 0, "false"):
            det = closed_list([pr(5, 1)], result_rows_cut=cut)
            if cut == "missing":
                del det["result_rows_cut"]
            stub = mock.Mock()
            stub.send.return_value = {"status": "done", "detail": det}
            stub.ok = StubDume.ok
            with tempfile.TemporaryDirectory() as d:
                out = os.path.join(d, "m.json")
                rc, o, e = run(["--out", out, "--repo", CLARK, "--window-days", "3"], stub)
                self.assertEqual(rc, 2, cut)
                self.assertIn("NOT CHECKED", e)
                self.assertEqual(os.listdir(d), [], cut)      # 0 files written
                self.assertEqual(stub.send.call_args[0][3]["max_pages"], 24)
                self.assertIn("merged_since", stub.send.call_args[0][3])
                Path(out).write_text('{"old": true}')
                rc, o, e = run(["--out", out, "--repo", CLARK, "--window-days", "3"], stub)
                self.assertEqual((rc, Path(out).read_text()), (2, '{"old": true}'))
        # a Dum-E that ignores merged_since: the old behaviour, the cut reply stays refused
        with tempfile.TemporaryDirectory() as d:
            rc, o, e = run(["--out", os.path.join(d, "m.json"), "--repo", CLARK, "--window-days", "3"], StubDume([pr(1000 + i, None) for i in range(2300)], honour=False))
            self.assertEqual((rc, os.listdir(d)), (2, []))

    def test_the_bifrost_pass_keeps_its_read_and_window(self):      # AP4
        stub = StubDume([pr(7, 1)])
        with tempfile.TemporaryDirectory() as d:
            rc, o, e = run(["--out", os.path.join(d, "m.json")], stub)
            self.assertEqual(rc, 0, e)
        p = stub.payloads[0]
        self.assertNotIn("merged_since", p)
        self.assertEqual(sorted(p), ["max_pages", "since", "state"])
        self.assertAlmostEqual(time.time() - secs(p["since"]), 7 * 86400 + 3600, delta=30)      # the 7 day window and its margin
        self.assertEqual((p["state"], p["max_pages"]), ("closed", 24))
        stub2 = StubDume([pr(7, 1)])
        feedmod.live_reader(wo=ROOT, dume=stub2)(BIFROST)      # the repo named in full: still no merged_since
        self.assertNotIn("merged_since", stub2.payloads[0])

    def test_the_cron_clark_pass_uses_the_merged_date_read(self):      # AP5
        text = Path(WRAPPER).read_text()
        clark = [x for x in text.splitlines() if x.startswith('"$PY" "$FEEDER"') and "--repo" in x]
        self.assertEqual(len(clark), 1)
        self.assertIn('--repo "$CLARK_REPO"', clark[0])
        self.assertIn('--window-days "$CLARK_WINDOW_DAYS"', clark[0])
        self.assertEqual(len([x for x in text.splitlines() if x.startswith('"$PY" "$FEEDER"') and "--repo" not in x]), 1)
        self.assertIsNotNone(re.search(r"CLARK_WINDOW_DAYS=\$\{PR_MERGED_CLARK_WINDOW_DAYS:-[0-9]+\}", text))
        # the args the wrapper gives the clark pass, run through main with the stub: the payload carries merged_since
        stub = StubDume([pr(9, 1)])
        with tempfile.TemporaryDirectory() as d:
            rc, o, e = run(["--repo", CLARK, "--window-days", "3", "--out", os.path.join(d, "merged-clark.json")], stub)
            self.assertEqual(rc, 0, e)
        self.assertIn("merged_since", stub.payloads[0])


if __name__ == "__main__":
    unittest.main()
