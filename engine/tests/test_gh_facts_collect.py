"""gh_facts_collect: the CLI with a fake client (no dume, no GitHub): dry by default, atomic write, stale head refused, rate limit = NOT CHECKED, reads only."""
import copy
import datetime
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
import gh_facts_collect as c  # noqa: E402
from test_gh_facts import PR, CHECKS, COMMENTS, LIMITED, H  # noqa: E402

H2 = "c" * 40


class Fake:
    def __init__(self, pr=PR, checks=CHECKS, comments=COMMENTS, boom=False):
        self.pr_res, self.checks_res, self.comments_res, self.boom, self.calls = pr, checks, comments, boom, []

    def pr(self, n):
        self.calls.append(("pr", n))
        if self.boom:
            raise RuntimeError("no dume")
        return self.pr_res

    def checks(self, sha):
        self.calls.append(("checks", sha))
        return self.checks_res

    def comments(self, n):
        self.calls.append(("comments", n))
        return self.comments_res

    def open_prs(self):
        self.calls.append(("open",))
        return {"status": "done", "detail": [{"number": 7}]}

    def merge(self, *a):       # a write op would be here: it is never called
        raise AssertionError("write op called")


def at(h, m=0):
    return lambda: datetime.datetime(2026, 12, 1, h, m, tzinfo=datetime.timezone.utc)


def run(args, client, now=at(10), **kw):
    lines = []
    rc = c.main(args, client=client, now=now, out=lines.append, **kw)
    return rc, lines


class Collect(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def files(self):
        return sorted(os.listdir(self.d))

    def test_ap4_dry_by_default_writes_nothing_and_only_reads(self):
        fk = Fake()
        rc, lines = run(["--prs", "7", "--out-dir", self.d], fk)
        self.assertEqual((rc, self.files()), (0, []))
        self.assertIn("dry run, nothing written", lines[0])
        self.assertEqual(json.loads(lines[1])["head_sha"], H)
        self.assertEqual([x[0] for x in fk.calls], ["pr", "checks", "comments"])
        rc, _ = run(["--prs", "7", "--out-dir", os.path.join(self.d, "new")], fk)
        self.assertFalse(os.path.exists(os.path.join(self.d, "new")))     # dry: not even the folder

    def test_ap4_real_client_only_builds_read_commands(self):
        seen = []

        class R:
            returncode, stdout = 0, '{"status": "done", "detail": {}}'
        cl = c.DumeClient(run=lambda cmd, **kw: seen.append(cmd) or R())
        cl.pr(7), cl.checks(H), cl.comments(7), cl.open_prs()
        self.assertEqual([" ".join(x[1:3]) for x in seen], ["pr get", "commit checks", "comments list", "pr list"])
        self.assertTrue(all(x[0] == "dume" for x in seen))
        self.assertTrue(all(" ".join(x[1:3]) in c.READ_OPS for x in seen))
        with self.assertRaises(AssertionError):
            cl._call(["pr", "merge", "7"])

        class Q:
            returncode, stdout = 3, "QUEUED key=x"
        self.assertEqual(c.DumeClient(run=lambda cmd, **kw: Q()).pr(7)["status"], "queued")

    def test_write_makes_the_named_file(self):
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake())
        self.assertEqual((rc, self.files()), (0, ["1881-%s.json" % H[:8]]))
        f = json.load(open(os.path.join(self.d, self.files()[0])))
        self.assertEqual((f["ticket"], f["read_at"]), ("1881", "2026-12-01T10:00:00Z"))
        self.assertEqual(run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(11))[0], 0)     # same head: replaced

    def test_ap2_stale_head_refused_never_overwrites_a_newer_head(self):
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(12))
        old = copy.deepcopy(PR)
        old["detail"]["head"]["sha"] = H2
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(pr=old), now=at(10))
        self.assertEqual(rc, 1)
        self.assertIn("REFUSED", lines[0])
        self.assertEqual(self.files(), ["1881-%s.json" % H[:8]])
        self.assertEqual(json.load(open(os.path.join(self.d, self.files()[0])))["read_at"], "2026-12-01T12:00:00Z")
        rc, _ = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(pr=old), now=at(13))     # a later read of another head is newer
        self.assertEqual((rc, len(self.files())), (0, 2))
        open(os.path.join(self.d, "1881-deadbeef.json"), "w").write("{broken")
        self.assertEqual(run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(14))[0], 1)   # unreadable neighbour: refused

    def test_ap2_failed_write_leaves_no_partial_file_and_keeps_the_old_one(self):
        def boom(a, b):
            raise OSError("disk")
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), replace=boom)
        self.assertEqual((rc, self.files()), (1, []))
        self.assertIn("not written", lines[0])
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(10))
        before = open(os.path.join(self.d, self.files()[0])).read()
        run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(), now=at(11), replace=boom)
        self.assertEqual((len(self.files()), open(os.path.join(self.d, self.files()[0])).read()), (1, before))

    def test_ap2_temp_is_in_the_same_dir_then_replaced(self):
        seen = []
        c.write_atomic(os.path.join(self.d, "x.json"), "{}", replace=lambda a, b: seen.append((a, b)) or os.replace(a, b))
        self.assertEqual(os.path.dirname(seen[0][0]), self.d)
        self.assertNotEqual(seen[0][0], seen[0][1])
        self.assertEqual(self.files(), ["x.json"])

    def test_ap3_rate_limited_read_marks_the_key_and_still_writes(self):
        rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], Fake(checks=LIMITED, comments=None))
        self.assertEqual(rc, 0)
        self.assertIn("not checked: approvals.read_approve_head", lines[0])
        f = json.load(open(os.path.join(self.d, self.files()[0])))
        self.assertEqual((f["checks"], f["reads"], f["approvals"]["tests"]), ("not checked",) * 3)

    def test_ap3_pr_read_failed_or_raising_is_listed_not_written(self):
        for fk in (Fake(pr=LIMITED), Fake(boom=True)):
            rc, lines = run(["--prs", "7", "--out-dir", self.d, "--write"], fk)
            self.assertEqual((rc, self.files()), (1, []))
            self.assertIn("NOT CHECKED", lines[0])

    def test_open_lists_prs_and_bad_usage_exits_2(self):
        fk = Fake()
        self.assertEqual(run(["--open", "--out-dir", self.d], fk)[0], 0)
        self.assertEqual(fk.calls[0], ("open",))

        class NoList(Fake):
            def open_prs(self):
                return LIMITED
        self.assertEqual(run(["--open", "--out-dir", self.d], NoList())[0], 2)
        self.assertEqual(run(["--out-dir", self.d], Fake())[0], 2)
        self.assertEqual(run(["--prs", "7", "--open"], Fake())[0], 2)

    def test_default_out_dir_is_expanded_at_run_time(self):
        self.assertTrue(c.DEFAULT_DIR.startswith("~"))
        old = os.environ.get("HOME")
        os.environ["HOME"] = self.d
        try:
            run(["--prs", "7", "--write"], Fake())
        finally:
            os.environ["HOME"] = old
        self.assertEqual(os.listdir(os.path.join(self.d, "wo", "state", "gh-facts")), ["1881-%s.json" % H[:8]])


if __name__ == "__main__":
    unittest.main()
