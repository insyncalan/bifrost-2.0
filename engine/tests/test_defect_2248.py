"""Row 2248: the merged-PR feeder reads a window that fits under the Dum-E cut (1000 rows, max_pages 10), so the list is written; a cut reply is still refused.
Everything is injected: a fake reader, a fake Dum-E module, a temp folder. No live Dum-E, no GitHub, no crontab. No test is skipped."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
DAY = 86400
NEW_DAYS = 7        # ticket 2297: 7 days of closed PRs (a live read was 1075 updated rows, 11 pages, complete, under the 12 page ask); the tests below name the number, never the module constant


def feed():
    import pr_merged_feed
    return pr_merged_feed


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(n):
    return "%040x" % (n * 7919 + 12345)


def pr(n, age_days=1.0, **over):
    p = {"number": n, "title": "Row %d: t" % n, "state": "closed", "merged_at": iso(time.time() - age_days * DAY),
         "merge_commit_sha": sha(n), "head_sha": sha(n + 1), "base_ref": "main"}
    p.update(over)
    return p


def reply(*prs, **over):
    d = {"state": "closed", "count": len(prs), "pages": 1, "complete": True, "prs": list(prs), "result_rows_cut": False}
    d.update(over)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.out = os.path.join(t.name, "merged.json")

    def run_feed(self, reader):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = feed().main(["--out", self.out], reader=reader)
        return rc, o.getvalue(), e.getvalue()

    def data(self):
        with open(self.out) as fh:
            return json.load(fh)


class Dume:
    """a fake Dum-E module that records the request it is sent and answers with `answer`"""
    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def send(self, op, repo, target, payload, requester, key, wait=0):
        self.sent.append((op, repo, payload, requester))
        return {"status": "done", "detail": self.answer}

    @staticmethod
    def ok(res):
        return (res or {}).get("status") == "done"


class AP1(Base):
    def test_the_new_window_writes_the_list(self):
        t0 = int(time.time())
        rc, o, e = self.run_feed(lambda repo: reply(pr(9, 0.5), pr(5, 6.5), pr(4, 7.5), pr(6, merged_at=None)))
        self.assertEqual(rc, 0, e)
        d = self.data()
        self.assertEqual([p["number"] for p in d["prs"]], [5, 9])                       # 6.5 days in, 7.5 days out, the unmerged close out
        self.assertTrue(t0 - NEW_DAYS * DAY - 5 <= d["window_from"] <= int(time.time()) - NEW_DAYS * DAY + 5)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.out))), ["merged.json"])


class AP2(Base):
    def test_a_cut_reply_is_still_refused(self):
        os.makedirs(os.path.dirname(self.out), exist_ok=True)
        old = '{"old": true}\n'
        with open(self.out, "w") as fh:
            fh.write(old)
        rc, o, e = self.run_feed(lambda repo: reply(pr(9, 0.5), result_rows_cut=True))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        self.assertIn("result_rows_cut", e)
        with open(self.out) as fh:
            self.assertEqual(fh.read(), old)
        for name, val in (("missing", "MISSING"), ("0", 0), ("None", None), ("text false", "false"), ("1", 1)):
            res = reply(pr(9, 0.5))
            if val == "MISSING":
                del res["result_rows_cut"]
            else:
                res["result_rows_cut"] = val
            rc, o, e = self.run_feed(lambda repo, res=res: res)                          # only the value False itself is accepted
            self.assertEqual(rc, 2, name)
            self.assertIn("result_rows_cut", e, name)
            with open(self.out) as fh:
                self.assertEqual(fh.read(), old, name)


class AP3(Base):
    def test_the_request_carries_the_new_window(self):
        F = feed()
        dm = Dume(reply(pr(9, 0.5)))
        t0 = time.time()
        rc, o, e = self.run_feed(F.live_reader(dume=dm))
        self.assertEqual(rc, 0, e)
        self.assertEqual(len(dm.sent), 1)
        op, repo, payload, requester = dm.sent[0]
        self.assertEqual((op, requester), ("pr.list", "pr_merged_feed"))
        self.assertEqual(payload["state"], "closed")
        since = datetime.datetime.strptime(payload["since"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
        # since = window start less one hour of margin (the filter is on updated_at): the number of days is checked in seconds, not read from the module
        self.assertTrue(abs((t0 - since) - (NEW_DAYS * DAY + 3600)) <= 5, (t0 - since) / DAY)
        self.assertEqual(payload["max_pages"], 12)                                       # the page count sent
        self.assertLess(NEW_DAYS * 74, payload["max_pages"] * 100 // 2)                  # 74 closed PRs a day (1042 in 14 days) fills under half of the 1000 rows


class AP4(unittest.TestCase):
    def test_the_2210_window_asserts_follow_the_new_number(self):
        with open(os.path.join(HERE, "test_defect_2210.py")) as fh:
            text = fh.read()
        self.assertNotIn("t0 - 14 * DAY", text)                                          # the window bound is the new number
        self.assertIn("t0 - %d * DAY" % NEW_DAYS, text)
        self.assertNotIn("age_days=13.5", text)


class AP5(Base):
    def test_an_older_pr_is_not_checked_in_the_mover(self):
        import merged_to_5 as m5
        import pr_merged_feed as F
        rc, o, e = self.run_feed(lambda repo: reply(pr(702, 9.0, title="Row 1908: x"), pr(9, 0.5, title="Row 7: y")))
        self.assertEqual(rc, 0, e)
        prs, wf = m5.feed_to_prs(F.read_list(self.out))
        self.assertEqual(sorted(prs), ["9"])                                             # PR 702 (merged 9 days ago) is not in the feed
        row = {"stage": 2, "stage_numbering": 2, "sub_state": None, "pr": 702}
        kind, env, line = m5.plan_row("1908", row, prs, window_from=wf)
        self.assertEqual(kind, "not_checked")
        self.assertIsNone(env)
        self.assertIn("NOT CHECKED", line)
        self.assertIn("702", line)
        self.assertIn("window_from %d" % wf, line)
        # a PR that IS in the feed but merged before its window_from (a hand-made feed) is NOT CHECKED too, never moved
        feedpr = {"state": "MERGED", "pr": 702, "head_sha": sha(703), "merged_at": iso(time.time() - 9 * DAY), "merge_sha": sha(702),
                  "repo": "insyncalan/bifrost-2.0", "checks": None, "title_row": ("1908", None)}
        kind, env, line = m5.plan_row("1908", row, {"702": feedpr}, window_from=wf)
        self.assertEqual((kind, env), ("not_checked", None))
        self.assertIn("merged before window_from %d" % wf, line)


class Docs(unittest.TestCase):
    def test_the_docstrings_name_the_window(self):
        F = feed()
        self.assertIn("last %d days" % NEW_DAYS, F.__doc__)
        self.assertNotIn("last 14 days", F.__doc__)
        import merged_to_5 as m5
        self.assertIn("%d days" % NEW_DAYS, m5.__doc__)
        self.assertEqual(F.WINDOW_DAYS, NEW_DAYS)


if __name__ == "__main__":
    unittest.main()
