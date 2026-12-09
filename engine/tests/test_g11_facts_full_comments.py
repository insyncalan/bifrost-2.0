"""Row 1902: the collector reads the full comment list from the store the reply names (Full), and the read tick skips a facts file of an old head (Old). Fakes only: no dume, no store process, no GitHub."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import byeye  # noqa: E402
import gh_facts_collect as c  # noqa: E402
import kvfake_merge  # noqa: E402
import queue_tick  # noqa: E402
import read_tick as cli  # noqa: E402
import test_g11_read_tick as rt  # noqa: E402
from test_gh_facts import PR, CHECKS, H  # noqa: E402

NOW = datetime.datetime(2026, 12, 1, 10, 0, tzinfo=datetime.timezone.utc)
EPOCH = int(NOW.timestamp())
READ = "READ 7 %s APPROVE (reader1, ok)" % H[:8]
CHANGES = "READ 7 %s CHANGES (reader1, no)" % H[:8]
BYEYE = "BYEYE 7 %s OK (Looker, widths 1400 900)" % H[:8]
KEY = "comments.clark.7"


def items(first, n=5):
    return [{"id": i + 1, "user": "poster", "body": first if i == 0 else "talk %d" % i, "created_at": "2026-12-01T08:%02d:00Z" % i} for i in range(n)]


def reply(its, count=None, **kw):
    d = {"issue": 7, "count": len(its) if count is None else count, "pages": 1, "complete": True, "store": KEY, "last": its[-3:]}
    d.update(kw)
    return {"status": "done", "detail": d}


class Fake:
    def __init__(self, comments, store=None, with_store=True):
        self.comments_res, self.store, self.reads, self.calls = comments, store, [], []
        if with_store:
            self.store_get = self._get

    def _get(self, key):
        self.reads.append(key)
        if isinstance(self.store, Exception):
            raise self.store
        return self.store

    def pr(self, n):
        self.calls.append("pr")
        return PR

    def checks(self, sha):
        self.calls.append("checks")
        return CHECKS

    def comments(self, n):
        self.calls.append("comments")
        return self.comments_res

    def merge(self, *a):
        raise AssertionError("write op called")


def doc(its, **kw):
    return dict({"complete": True, "fetched_at": str(EPOCH), "comments": its}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.d = self.tmp.name

    def collect(self, fk, write=True):
        lines = []
        rc = c.main(["--prs", "7", "--out-dir", self.d, "--repo", "code"] + (["--write"] if write else []), client=fk, now=lambda: NOW, out=lines.append, rows=lambda: {"1881": {"stage": 3, "stage_numbering": 2, "pr": 7}}, clock=lambda: EPOCH)
        return rc, lines

    def facts(self):
        p = sorted(Path(self.d).glob("1881-*.json"))
        return json.loads(p[0].read_text())["1881"], str(p[0])

    def tick(self, paths, rows=None):
        k = kvfake_merge.kvl({"1881": dict(stage=3, stage_numbering=2, pr=7, owner="Owner-x", gh_state={"head_sha": H})} if rows is None else rows)
        self.addCleanup(k.loop.close)
        out, rc = cli.run(k, paths, apply=True)
        return k, out, rc


class Full(Base):
    def test_a_read_older_than_the_last_three_is_written(self):
        its = items(READ)
        fk = Fake(reply(its), doc(its))
        self.assertEqual(self.collect(fk)[0], 0)
        f, path = self.facts()
        self.assertEqual((fk.reads, len(f["reads"]), "reads" in f["not_checked"]), ([KEY], 1, False))
        k, out, rc = self.tick([path])
        self.assertEqual((rc, len(k.bucket.updates)), (0, 1), out)

    def test_a_changes_older_than_the_last_three_counts(self):
        its = items(CHANGES)
        self.collect(Fake(reply(its), doc(its)))
        f, path = self.facts()
        self.assertEqual(f["approvals"]["read_approve_head"], "CHANGES")
        k, out, rc = self.tick([path])
        self.assertEqual(k.bucket.row("1881")["read_record"]["verdict"], "CHANGES", out)

    def test_a_byeye_older_than_the_last_three_is_kept(self):
        its = items(BYEYE)
        self.collect(Fake(reply(its), doc(its)))
        f, _ = self.facts()
        oks, notes = byeye.oks_of("1881", f, owner="Owner-x")
        self.assertEqual((len(f["byeyes"]), len(oks), notes), (1, 1, []))

    def test_an_unproven_full_list_is_not_checked(self):
        its = items(READ)
        cases = [(dict(complete=False), doc(its)), (dict(next_page=2), doc(its)), (dict(store=None), doc(its)), (None, RuntimeError("x")), (None, ["not", "an", "object"]),
                 (None, doc(its, complete=False)), (None, doc([its[0], "x"] + its[2:])), (None, doc(its[:4])), (None, doc(its, fetched_at="soon")), (None, doc(its, fetched_at=str(EPOCH - 1)))]
        for i, (rmut, store) in enumerate(cases):
            with self.subTest(i):
                for p in Path(self.d).glob("*"):
                    p.unlink()
                self.collect(Fake(reply(its, **(rmut or {})), store))
                f, path = self.facts()
                self.assertEqual((f["reads"], f["byeyes"]), ("not checked", "not checked"))
                if i >= 2:
                    self.assertTrue(f["not_checked_why"]["reads"].startswith("only the last 3 of 5 comments were read; full list not read: "), f["not_checked_why"])
                k, out, rc = self.tick([path])
                self.assertEqual((rc, len(k.bucket.updates)), (2, 0), out)

    def test_a_client_without_a_store_reader_keeps_the_text(self):
        its = items(READ, 4)
        with mock.patch.object(queue_tick.subprocess, "run", side_effect=AssertionError("no process")):
            self.collect(Fake(reply(its), with_store=False))
        self.assertEqual(self.facts()[0]["not_checked_why"]["reads"], "only the last 3 of 4 comments were read")

    def test_three_or_fewer_comments_read_no_store(self):
        its = items(READ, 3)
        fk = Fake(reply(its), doc(its))
        self.collect(fk)
        f, _ = self.facts()
        self.assertEqual((fk.reads, len(f["reads"]), f["byeyes"]), ([], 1, []))

    def test_the_store_read_is_a_read_only(self):
        its = items(READ)
        fk = Fake(reply(its), doc(its))
        self.assertEqual(self.collect(fk, write=False)[0], 0)
        self.assertEqual((fk.reads, os.listdir(self.d), len(c.READ_OPS), fk.calls), ([KEY], [], 4, ["pr", "checks", "comments"]))


H2 = "b" * 40
T0, T1 = "2020-01-01T00:00:00Z", "2020-01-01T00:10:00Z"


def good(head=rt.HEAD, **kw):
    return rt.facts(head_sha=head, head8=head[:8], read_at=T1, reads=[rt.comment(body="READ 12 %s APPROVE (Reader, ok)" % head[:8])], **kw)


def unread(head=rt.HEAD, read_at=T0):
    return rt.facts(head_sha=head, head8=head[:8], read_at=read_at, reads="not checked", byeyes="not checked", not_checked=["reads"], not_checked_why={"reads": "only the last 3 of 5 comments were read"})


class Old(rt.Base):
    def go(self, files, row_head=H2, runs=1):
        paths = [self.file({"7": f}, name="7-%s.json" % f["head8"]) for f in files]
        k = self.kvl({"7": rt.row(**({"gh_state": {"head_sha": row_head}} if row_head else {"gh_state": {}}))})
        res = []
        for _ in range(runs):
            before = len(k.bucket.updates)
            out, rc = cli.run(k, paths, apply=True)
            res.append((rc, len(k.bucket.updates) - before, out))
        return res

    SKIP = "7: skipped: facts file for head aaaaaaaa is older than the file for head bbbbbbbb"

    def test_an_old_head_file_not_read_does_not_fail_the_tick(self):
        for files in ([unread(), good(H2)], [good(H2), unread()]):
            r = self.go(files, runs=2)
            self.assertEqual([(x[0], x[1]) for x in r], [(0, 1), (0, 0)], r)
            self.assertEqual([x[2].count(self.SKIP) for x in r], [1, 1])

    def test_an_old_head_file_with_a_refused_read_does_not_fail_the_tick(self):
        old = rt.facts(pr_author="Builder", read_at=T0, reads=[rt.comment(body="READ 12 %s APPROVE (Builder, x)" % rt.H8)])
        (rc, n, out), = self.go([old, good(H2)])
        self.assertEqual((rc, n, [x for x in out if "REFUSED" in x]), (0, 1, []), out)

    def test_a_file_that_is_not_superseded_still_counts(self):
        cases = {"only an old-head file": ([unread()], H2, None),
                 "newer file not read, row on the older head": ([good(), unread(H2, T1)], rt.HEAD, 1),
                 "row head not recorded": ([unread(), good(H2)], None, None),
                 "equal read_at": ([unread(read_at=T1), good(H2)], H2, None),
                 "unreadable read_at": ([unread(read_at="soon"), good(H2)], H2, None),
                 "file on the row head not read": ([unread(), good(H2)], rt.HEAD, None)}
        for name, (files, head, writes) in cases.items():
            with self.subTest(name):
                (rc, n, out), = self.go(files, row_head=head)
                self.assertEqual(rc, 2, out)
                self.assertFalse([x for x in out if "is older than the file" in x], out)
                if writes:
                    self.assertEqual(n, writes)
