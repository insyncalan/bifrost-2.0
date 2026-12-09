"""Row 2210 (Bifrost 2.0 defect): the merged-PR linker (row 2196) needs a list of merged PRs and nothing wrote one.
tools/pr_merged_feed.py reads the closed PR list through Dum-E (injected reader here), keeps the merged PRs of the last 14 days and writes them atomically as one JSON object with written_at and window_from INSIDE the file; tools/pr_merged_cron.sh runs the feeder, the age check and the consumer (dry unless a flag file with content exists).
Shape (ruling WO-M51602): the reader and the writer use the Dum-E STATE form of pr.list (keys number, title, merged_at, merge_commit_sha, head_sha, base_ref, optional body and head_ref); the webhook shape (head.ref, head.sha, merge_commit) is gone. The sample dicts below are FIXTURE FROM THE RULING TEXT, built from its key list; real saved samples are NOT CHECKED (none on this box).
Fixtures only: fake readers, stub scripts, temp dirs; no network, no Dum-E, no crontab, nothing under ~/wo. APs claimed by this file: AP1 to AP7 (see the PR body)."""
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

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")
DOC = os.path.join(ROOT, "docs", "pr-merged-feed-install.md")
FEEDER = os.path.join(ROOT, "tools", "pr_merged_feed.py")
DAY = 86400


def feed():
    import pr_merged_feed
    return pr_merged_feed


def iso(t):
    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(n):
    return ("%040x" % (n * 7919 + 12345))


def pr(n, age_days=1.0, **over):
    """FIXTURE FROM THE RULING TEXT: one closed, merged PR in the Dum-E state form"""
    p = {"number": n, "title": "Row %d: t" % n, "state": "closed", "merged_at": iso(time.time() - age_days * DAY),
         "merge_commit_sha": sha(n), "head_sha": sha(n + 1), "base_ref": "main", "extra": "x"}
    p.update(over)
    return p


def good(*prs, **over):
    prs = [pr(p) if isinstance(p, int) else p for p in prs]
    d = {"state": "closed", "count": len(prs), "pages": 1, "complete": True, "prs": prs, "result_rows_cut": False}
    d.update(over)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name
        self.out = os.path.join(self.d, "merged.json")

    def run_feed(self, reader, extra=(), **kw):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = feed().main(["--out", self.out] + list(extra), reader=reader, **kw)
        return rc, o.getvalue(), e.getvalue()

    def seed(self, text='{"old": true}\n'):
        with open(self.out, "w") as fh:
            fh.write(text)
        return text

    def kept(self, old):
        with open(self.out) as fh:
            self.assertEqual(fh.read(), old)

    def data(self):
        with open(self.out) as fh:
            return json.load(fh)


class AP1(Base):
    def test_all_merged_prs_of_the_window_are_written_or_nothing(self):
        old = self.seed()
        short = good(1, 2, 3)
        short["prs"] = short["prs"][:2]                          # count 3, two entries read
        not_complete = good(1, 2, complete=False)
        for name, res in {"short read": short, "not complete": not_complete}.items():
            rc, o, e = self.run_feed(lambda repo, res=res: res)
            self.assertEqual(rc, 2, name)
            self.assertIn("NOT CHECKED", e, name)
            self.kept(old)
        # 1 full read: merged PRs of the last 3 days are written, an older merge and an unmerged close are not
        t0 = int(time.time())
        res = good(pr(9), pr(5, age_days=2.5), pr(4, age_days=20), pr(6, merged_at=None))
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        d = self.data()
        self.assertEqual([p["number"] for p in d["prs"]], [5, 9])
        self.assertIsInstance(d["window_from"], int)
        self.assertTrue(t0 - 7 * DAY - 5 <= d["window_from"] <= int(time.time()) - 7 * DAY + 5)
        self.assertEqual(d["prs"][0], {"number": 5, "title": "Row 5: t", "head_sha": sha(6), "base_ref": "main",
                                       "merged_at": res["prs"][1]["merged_at"], "merge_commit_sha": sha(5), "repo": "insyncalan/bifrost-2.0"})
        self.assertEqual(sorted(os.listdir(self.d)), ["merged.json"])      # no temp left behind


class AP2(Base):
    def test_written_at_is_inside_the_file_and_stale_is_not_checked(self):
        F = feed()
        now = 1_800_000_000
        base = {"window_from": now - 14 * DAY, "prs": []}
        for name, val in {"missing": "MISSING", "string": str(now), "float": float(now), "bool": True,
                          "future": now + 600, "stale": now - 7201}.items():
            doc = dict(base)
            if val != "MISSING":
                doc["written_at"] = val
            with open(self.out, "w") as fh:
                json.dump(doc, fh)
            with self.assertRaises(F.NotChecked, msg=name):
                F.read_list(self.out, now=now)
        with open(self.out, "w") as fh:
            json.dump(dict(base, written_at=now - 3600), fh)
        self.assertEqual(F.read_list(self.out, now=now)["written_at"], now - 3600)
        # the time is the one inside the file: a fresh mtime does not rescue a stale value, an old mtime does not hurt a fresh one
        with open(self.out, "w") as fh:
            json.dump(dict(base, written_at=now - 7201), fh)
        os.utime(self.out, (now, now))
        with self.assertRaises(F.NotChecked):
            F.read_list(self.out, now=now)
        with open(self.out, "w") as fh:
            json.dump(dict(base, written_at=now - 10), fh)
        os.utime(self.out, (1, 1))
        self.assertEqual(F.read_list(self.out, now=now)["written_at"], now - 10)
        # a bare array (the old shape) and a missing window_from are NOT CHECKED too
        for doc in ([], {"written_at": now - 5, "prs": []}):
            with open(self.out, "w") as fh:
                json.dump(doc, fh)
            with self.assertRaises(F.NotChecked):
                F.read_list(self.out, now=now)
        # the writer puts an integer written_at into the file
        rc, o, e = self.run_feed(lambda repo: good(1))
        self.assertEqual(rc, 0, e)
        w = self.data()["written_at"]
        self.assertTrue(isinstance(w, int) and not isinstance(w, bool) and abs(w - time.time()) < 60)


class AP3(Base):
    def test_an_incomplete_entry_is_dropped_and_named(self):
        bad_ref = pr(12)
        del bad_ref["base_ref"]
        bad_sha = pr(13)
        del bad_sha["head_sha"]
        bad_title = pr(14)
        del bad_title["title"]
        bad_mc = pr(15, merge_commit_sha=None)
        res = good(pr(11), bad_ref, bad_sha, bad_title, bad_mc)
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [11])
        for n in (12, 13, 14, 15):
            self.assertIn("#%d" % n, o)
        self.assertIn("dropped 4", o)
        self.assertEqual(len(o.strip().splitlines()), 1)        # one run line

    def test_dropped_entries_count_in_the_window_count(self):
        # the count check: entries written + entries dropped = the source's entries of the window
        res = good(pr(21), pr(22, merge_commit_sha=None), pr(23, age_days=40))
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        self.assertIn("window 2", o)


class AP4(Base):
    def test_the_write_is_atomic_and_a_failed_run_keeps_the_old_file(self):
        victim = os.path.join(self.d, "victim.txt")
        with open(victim, "w") as fh:
            fh.write("keep")
        # 1 symlink at the target
        os.symlink(victim, self.out)
        rc, o, e = self.run_feed(lambda repo: good(1))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        with open(victim) as fh:
            self.assertEqual(fh.read(), "keep")
        os.unlink(self.out)
        # 1 directory at the target
        os.mkdir(self.out)
        rc, o, e = self.run_feed(lambda repo: good(1))
        self.assertEqual((rc, "NOT CHECKED" in e), (2, True))
        os.rmdir(self.out)
        # 1 FIFO at the target and 1 at the temp path: no hang
        os.mkfifo(self.out)
        rc, o, e = self.run_feed(lambda repo: good(1))
        self.assertEqual((rc, "NOT CHECKED" in e), (2, True))
        os.unlink(self.out)
        fifo = os.path.join(self.d, ".merged.json.fifo.tmp")
        os.mkfifo(fifo)
        rc, o, e = self.run_feed(lambda repo: good(1), tmp_name=lambda target: fifo)
        self.assertEqual((rc, "NOT CHECKED" in e), (2, True))
        os.unlink(fifo)
        # 1 symlink planted at the temp path
        planted = os.path.join(self.d, ".merged.json.planted.tmp")
        os.symlink(victim, planted)
        rc, o, e = self.run_feed(lambda repo: good(1), tmp_name=lambda target: planted)
        self.assertEqual((rc, "NOT CHECKED" in e), (2, True))
        with open(victim) as fh:
            self.assertEqual(fh.read(), "keep")
        self.assertFalse(os.path.exists(self.out))
        os.unlink(planted)
        # 1 failed run (a read that is not whole) keeps the old file
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: None)
        self.assertEqual(rc, 2)
        self.kept(old)
        # 1 stale temp (regular file, older than 10 minutes) at the temp path does not block; a young one does
        stale = os.path.join(self.d, ".merged.json.dead.tmp")
        with open(stale, "w") as fh:
            fh.write("half")
        t = time.time() - 11 * 60
        os.utime(stale, (t, t))
        rc, o, e = self.run_feed(lambda repo: good(3), tmp_name=lambda target: stale)
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [3])
        young = os.path.join(self.d, ".merged.json.young.tmp")
        with open(young, "w") as fh:
            fh.write("half")
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: good(4), tmp_name=lambda target: young)
        self.assertEqual((rc, "NOT CHECKED" in e), (2, True))
        self.kept(old)
        # a stale temp with another name is swept on the next run, a young one is left alone
        left = os.path.join(self.d, ".merged.json.99999.dead.tmp")
        with open(left, "w") as fh:
            fh.write("half")
        os.utime(left, (t, t))
        rc, o, e = self.run_feed(lambda repo: good(5))
        self.assertEqual(rc, 0, e)
        self.assertFalse(os.path.exists(left))
        self.assertTrue(os.path.exists(young))
        with open(FEEDER) as fh:
            src = fh.read()
        for word in ("os.O_EXCL", "os.O_NOFOLLOW", "os.O_NONBLOCK", "os.replace"):
            self.assertIn(word, src)


class Wrapper(Base):
    """a wrapper run on a scratch state dir with stub scripts in place of the feeder and the consumer"""
    def setUp(self):
        super().setUp()
        self.st = os.path.join(self.d, "st")
        os.makedirs(os.path.join(self.st, "pr-merged"))
        self.list = os.path.join(self.st, "pr-merged", "merged.json")
        self.flag = os.path.join(self.st, "pr-merged", "apply-link")
        self.log = os.path.join(self.st, "pr-merged", "cron.log")
        self.calls = os.path.join(self.d, "calls.txt")
        self.tool = os.path.join(self.d, "tool_stub.py")
        with open(self.tool, "w") as fh:
            fh.write("import sys\nopen(%r, 'a').write('link ' + ' '.join(sys.argv[1:]) + '\\n')\n" % self.calls)
        self.mover_stub = os.path.join(self.d, "mover_stub.py")
        with open(self.mover_stub, "w") as fh:       # the 2-to-5 mover step (row 2249): it records "move ..." so link_calls() still counts the linker only
            fh.write("import sys\nopen(%r, 'a').write('move ' + ' '.join(sys.argv[1:]) + '\\n')\n" % self.calls)
        self.feed_stub = os.path.join(self.d, "feed_stub.py")
        with open(self.feed_stub, "w") as fh:        # a feeder that writes nothing (rc 2), as a failed read does
            fh.write("import sys\nsys.exit(2)\n")
        now = int(time.time())
        with open(self.list, "w") as fh:
            json.dump({"written_at": now - 60, "window_from": now - 14 * DAY, "prs": []}, fh)

    def run_wrapper(self):
        env = dict(os.environ, PR_MERGED_STATE=self.st, PR_MERGED_PYTHON=sys.executable, PR_MERGED_TOOL=self.tool,
                   PR_MERGED_FEEDER=self.feed_stub, PR_MERGED_FRESH=FEEDER, PR_MERGED_MOVER=self.mover_stub, PR_MERGED_GSTATE=self.mover_stub)
        r = subprocess.run(["bash", WRAPPER], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def link_calls(self):
        if not os.path.exists(self.calls):
            return []
        with open(self.calls) as fh:
            return [l for l in fh.read().splitlines() if l.startswith("link")]

    def log_lines(self):
        with open(self.log) as fh:
            return fh.read().splitlines()


class AP5(Wrapper):
    def test_the_wrapper_is_dry_by_default_and_logs_one_line(self):
        want = "link --prs %s" % self.list
        rc, o, e = self.run_wrapper()                      # no flag
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.link_calls(), [want])
        self.assertEqual(len(self.log_lines()), 1)
        self.assertIn("mode=dry", self.log_lines()[0])
        os.mkdir(self.flag)                                # a directory
        self.run_wrapper()
        os.rmdir(self.flag)
        os.symlink(self.list, self.flag)                   # a symlink (to a non-empty file)
        self.run_wrapper()
        os.unlink(self.flag)
        open(self.flag, "w").close()                       # an empty file
        self.run_wrapper()
        self.assertEqual(self.link_calls(), [want] * 4)
        self.assertEqual(len(self.log_lines()), 4)
        self.assertTrue(all("mode=dry" in l for l in self.log_lines()))
        with open(self.flag, "w") as fh:                   # a regular file with content: live
            fh.write("live\n")
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(self.link_calls()[-1], want + " --apply")
        self.assertEqual(len(self.log_lines()), 5)
        self.assertIn("mode=apply", self.log_lines()[-1])
        self.assertIn("rc=0", self.log_lines()[-1])
        # a stale list inside (written_at 3 h ago): NOT CHECKED rc 2, no consumer run, still one line
        with open(self.list, "w") as fh:
            json.dump({"written_at": int(time.time()) - 3 * 3600, "window_from": 1, "prs": []}, fh)
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertEqual(len(self.link_calls()), 5)
        self.assertEqual(len(self.log_lines()), 6)
        self.assertIn("rc=2", self.log_lines()[-1])
        # the docs name the cron line and the flag file; the tool prints the line and installs nothing
        with open(DOC) as fh:
            doc = fh.read()
        cron = [l for l in doc.splitlines() if l.lstrip().startswith("*/") and "pr_merged_cron.sh" in l]
        self.assertEqual(len(cron), 1)
        self.assertIn("flock -n", cron[0])
        self.assertIn("pr-merged/apply", doc)
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            rc = feed().main(["--print-cron", "--state-dir", self.d, "--checkout", "/ck"])
        self.assertEqual(rc, 0)
        self.assertTrue(any(l.startswith("*/") and "pr_merged_cron.sh" in l for l in o.getvalue().splitlines()))
        for p in (FEEDER, WRAPPER):
            with open(p) as fh:
                self.assertNotRegex(fh.read(), r"crontab\s+-|/var/spool/cron|/etc/cron", p)


class AP6(Base):
    def test_a_dume_refusal_is_not_checked_and_keeps_the_old_file(self):
        F = feed()
        old = self.seed()
        # the live reader on a refusal (status not done, text kept): NOT CHECKED with the refusal text
        class Dume:
            @staticmethod
            def send(op, repo, target, payload, requester, key, wait=0):
                self.sent = (op, repo, payload, requester)
                return {"status": "refused", "detail": "not allowed: requester pr_merged_feed has no allow rule for pr.list"}

            @staticmethod
            def ok(res):
                return (res or {}).get("status") == "done"
        refusal = F.live_reader(dume=Dume)
        rc, o, e = self.run_feed(refusal)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        self.assertIn("not allowed", e)
        self.kept(old)
        self.assertEqual(self.sent[0], "pr.list")
        self.assertEqual(self.sent[2]["state"], "closed")
        self.assertIn("since", self.sent[2])
        self.assertEqual(self.sent[3], "pr_merged_feed")
        self.assertEqual(F.REQUESTER, "pr_merged_feed")
        with open(DOC) as fh:
            doc = fh.read()
        self.assertIn("pr_merged_feed", doc)
        self.assertIn("allow rule", doc)


class AP7(Base):
    def test_hostile_source_values_are_never_written_as_valid(self):
        old = self.seed()
        future = pr(34, merged_at=iso(time.time() + 3 * DAY))
        res = good(dict(pr(30), number="30"), pr(31, head_sha="abc1234"),
                   pr(32, head_sha=sha(32).upper()), future, pr(35), pr(35), "not a pr", pr(36))
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [36])       # a repeated number is written for neither copy
        for needle in ("30", "#31", "#32", "#34", "#35", "entry 6"):
            self.assertIn(needle, o)
        self.assertNotIn("Traceback", o + e)
        for bad in ({"prs": "x", "complete": True, "result_rows_cut": False, "count": 1},
                    {"prs": None, "complete": True, "result_rows_cut": False}, [1, 2], "text", 7):
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, bad=bad: bad)
            self.assertEqual(rc, 2, bad)
            self.assertIn("NOT CHECKED", e)
            self.assertNotIn("Traceback", e)
            self.kept(old)


class Fix2210Round2(Wrapper):
    def test_a_reply_without_complete_and_cut_keys_is_not_checked(self):
        for bad in ({"prs": []}, {"prs": [], "count": 0}, {"prs": [pr(40)], "count": 1}, {"prs": [], "complete": True},
                    {"prs": [], "result_rows_cut": False}, {"prs": [], "complete": True, "result_rows_cut": None},
                    {"prs": [], "complete": 1, "result_rows_cut": False}):
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, bad=bad: bad)
            self.assertEqual(rc, 2, bad)
            self.assertIn("NOT CHECKED", e)
            self.assertNotIn("Traceback", e)
            self.kept(old)
        rc, o, e = self.run_feed(lambda repo: good())        # an explicit complete empty window is still written
        self.assertEqual(rc, 0, e)
        self.assertEqual(self.data()["prs"], [])

    def test_huge_and_hostile_numbers_are_dropped(self):
        big = [10 ** 30, 99999999 + 1, 2 ** 63, 0, -5, True, 1.5, float("inf")]
        res = good(*[pr(1, number=n) for n in big], pr(99999999), pr(37))
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [37, 99999999])
        self.assertIn("dropped %d" % len(big), o)
        self.assertNotIn("Traceback", o + e)

    def test_a_masked_feed_failure_is_logged_plainly_and_documented(self):
        rc, o, e = self.run_wrapper()                     # feed stub rc 2, list 60 s old
        self.assertEqual(rc, 0, o + e)
        line = self.log_lines()[-1]
        self.assertIn("feed=2", line)
        self.assertIn("fresh=0", line)
        self.assertIn("feed-failed-old-list-kept-under-2h", line)
        self.assertIn("rc=0", line)
        with open(self.list, "w") as fh:                  # a stale list: not masked, no masked note
            json.dump({"written_at": int(time.time()) - 3 * 3600, "window_from": 1, "prs": []}, fh)
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertNotIn("feed-failed-old-list-kept", self.log_lines()[-1])
        with open(DOC) as fh:
            doc = fh.read()
        self.assertIn("feed-failed-old-list-kept-under-2h", doc)
        self.assertIn("masks", doc)

    def test_the_feed_writes_prs_only_and_merged_to_5_shape_is_open(self):
        rc, o, e = self.run_feed(lambda repo: good(41))
        self.assertEqual(rc, 0, e)
        self.assertEqual(sorted(self.data()), ["prs", "window_from", "written_at"])
        with open(DOC) as fh:
            self.assertIn("merged_to_5", fh.read())

class Fix2210Round3(Base):
    def test_an_all_dropped_window_is_not_checked_and_keeps_the_old_file(self):
        hostile = [pr(1, number=10 ** 30), pr(2, number=0), pr(3, merge_commit_sha=None), pr(4, number=True)]
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: good(*hostile))
        self.assertEqual(rc, 2, o + e)
        self.assertIn("NOT CHECKED", e)
        self.assertIn("dropped", e)
        self.assertNotIn("Traceback", e)
        self.kept(old)
        rc, o, e = self.run_feed(lambda repo: good(pr(5, age_days=40), pr(6, state="closed", merged_at=None)))   # none in the window: the source has none, an empty file is right
        self.assertEqual(rc, 0, e)
        self.assertEqual(self.data()["prs"], [])
        rc, o, e = self.run_feed(lambda repo: good())
        self.assertEqual(rc, 0, e)

    def test_no_allow_rule_is_needed_for_pr_list_and_the_text_says_so(self):
        with open(DOC) as fh:
            doc = fh.read()
        with open(FEEDER) as fh:
            head = fh.read().split('"""')[1]
        self.assertIn("OPEN_READS", doc)
        self.assertIn("OPEN_READS", head)
        self.assertNotIn("needs a Dum-E allow rule", head)
        self.assertNotIn("1. Add the Dum-E allow rule", doc)


class Fix2210Round4(Base):
    def test_a_merged_at_in_non_ascii_digits_is_dropped_not_written(self):
        ascii_iso = iso(time.time() - DAY)
        wide = "".join(chr(0xFF10 + int(c)) for c in ascii_iso[:4]) + ascii_iso[4:]
        rc, o, e = self.run_feed(lambda repo: good(pr(1), pr(2, merged_at=wide)))
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [1])
        with open(self.out) as fh:
            self.assertTrue(fh.read().isascii())
        self.assertEqual(feed()._secs(wide), None)


class Fix2210Round5(Base):
    def test_a_repeated_key_in_the_list_file_is_not_checked(self):
        now = int(time.time())
        text = '{"written_at": %d, "window_from": %d, "prs": [], "prs": [{"number": 1}]}' % (now, now - DAY)
        with open(self.out, "w") as fh:
            fh.write(text)
        with self.assertRaises(feed().NotChecked) as cm:
            feed().read_list(self.out, now=now)
        self.assertIn("prs", str(cm.exception))
        nested = '{"written_at": %d, "window_from": %d, "prs": [{"number": 1, "number": 2}]}' % (now, now - DAY)
        with open(self.out, "w") as fh:
            fh.write(nested)
        with self.assertRaises(feed().NotChecked) as cm:
            feed().read_list(self.out, now=now)
        self.assertIn("number", str(cm.exception))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = feed().main(["--out", self.out, "--check-fresh"])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_a_deeply_nested_list_file_is_not_checked_not_a_traceback(self):
        with open(self.out, "w") as fh:
            fh.write("[" * 100000 + "]" * 100000)
        with self.assertRaises(feed().NotChecked):
            feed().read_list(self.out)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = feed().main(["--out", self.out, "--check-fresh"])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_a_reply_with_the_count_key_missing_writes_nothing_and_is_not_checked(self):
        old = self.seed()
        d = good(pr(1), pr(2))
        del d["count"]
        rc, o, e = self.run_feed(lambda repo: d)
        self.assertEqual(rc, 2, o + e)
        self.assertIn("NOT CHECKED", e)
        self.assertIn("count", e)
        self.assertNotIn("Traceback", e)
        self.kept(old)


class Fix2210StateForm(Base):
    """ruling WO-M51602: the feed reads the Dum-E state form; FIXTURE FROM THE RULING TEXT"""
    def test_the_state_form_is_read_and_written_with_its_own_keys(self):
        full = pr(51, body="Row 51: body text", head_ref="lead-51x")
        rc, o, e = self.run_feed(lambda repo: good(full, pr(52)))
        self.assertEqual(rc, 0, e)
        a, b = self.data()["prs"]
        self.assertEqual(sorted(a), ["base_ref", "body", "head_ref", "head_sha", "merge_commit_sha", "merged_at", "number", "repo", "title"])
        self.assertEqual((a["body"], a["head_ref"], a["base_ref"]), ("Row 51: body text", "lead-51x", "main"))
        self.assertEqual(sorted(b), ["base_ref", "head_sha", "merge_commit_sha", "merged_at", "number", "repo", "title"])   # optional keys absent stay absent
        for k in ("head", "merge_commit", "extra", "state"):
            self.assertNotIn(k, a)

    def test_the_webhook_shape_is_removed_not_accepted(self):
        hook = pr(53)
        del hook["head_sha"]
        hook["head"] = {"ref": "row-53", "sha": sha(54)}
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: good(hook))
        self.assertEqual(rc, 2, o + e)                       # the only entry has no head_sha: all dropped
        self.assertIn("NOT CHECKED", e)
        self.assertIn("#53", e)
        self.kept(old)
        with open(FEEDER) as fh:
            src = fh.read()
        for word in ('"merge_commit"', 'get("head")', '"head": {'):
            self.assertNotIn(word, src)

    def test_a_missing_or_non_str_required_key_or_a_base_other_than_main_is_dropped_and_named(self):
        cases = {61: pr(61, base_ref="develop"), 62: pr(62, base_ref=None), 63: pr(63, title=5), 64: pr(64, head_sha=7),
                 65: pr(65, merge_commit_sha=["x"]), 66: pr(66, body=3), 67: pr(67, head_ref=9)}
        gone = pr(68)
        del gone["merged_at"]                                # no merged_at = closed, not merged: not in the window, not counted
        rc, o, e = self.run_feed(lambda repo: good(pr(60), gone, *cases.values()))
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [60])
        for n in cases:
            self.assertIn("#%d" % n, o)
        self.assertIn("dropped 7", o)
        self.assertIn("base_ref", o)
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: good(*cases.values()))      # all dropped, source count above 0: rc 2, old file kept
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        self.kept(old)

    def test_the_feed_never_parses_a_row_number(self):
        with open(FEEDER) as fh:
            src = fh.read()
        self.assertNotRegex(src.split('"""', 2)[2], r"(?i)\brow\b|branch")      # the code after the docstring has no row parsing and never reads a branch
        rc, o, e = self.run_feed(lambda repo: good(pr(71, title="no row here", head_ref="team-t6-everyday")))
        self.assertEqual(rc, 0, e)
        self.assertEqual(sorted(self.data()["prs"][0]), ["base_ref", "head_ref", "head_sha", "merge_commit_sha", "merged_at", "number", "repo", "title"])


def real_entry(n, title, merged_age_days, **over):
    """FIXTURE FROM THE REAL KEY LIST (Wanda 14:07), real files NOT CHECKED: one closed entry with every listed key, flat, body_len and no body"""
    ts = iso(time.time() - merged_age_days * DAY)
    e = {"number": n, "title": title, "state": "closed", "draft": False, "head_sha": sha(n + 1), "head_ref": "lead-%d" % n, "base_ref": "main",
         "mergeable": None, "mergeable_state": "unknown", "created_at": ts, "labels": [], "updated_at": ts, "closed_at": ts,
         "merged_at": ts, "merge_commit_sha": sha(n), "html_url": "https://example.invalid/pull/%d" % n, "body_len": 120}
    e.update(over)
    return e


def real_reply(*prs, **over):
    """FIXTURE FROM THE REAL KEY LIST (Wanda 14:07): complete FALSE as the real closed reply says"""
    prs = list(prs)
    d = {"state": "closed", "count": len(prs), "pages": 1, "complete": False, "mergeable_state_note": "n", "store": "s", "truncated_bodies": 0,
         "fields_trimmed": False, "trimmed_fields_kept": [], "rows_shown": len(prs), "result_rows_cut": False, "prs": prs}
    d.update(over)
    return d


class Fix2210ClosedForm(Base):
    """FIXTURE FROM THE REAL KEY LIST (Wanda 14:07), real files NOT CHECKED. The acceptance rule for complete false is a conservative proof, an open question for the PM."""
    def two(self, **over):
        return real_reply(real_entry(2702, "Row 1626: a", 1.0), real_entry(2741, "Row 2122: b", 3.0), **over)

    def deep(self, **over):
        r = self.two()
        r["prs"].append(real_entry(2600, "Row 9: old", 20.0))      # merged before window_from: proves the window is covered, is not written
        r["count"] = r["rows_shown"] = 3
        r.update(over)
        return r

    def test_a_complete_false_reply_even_one_that_reaches_back_past_the_window_is_not_checked(self):
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: self.deep())     # the old entry used to prove coverage: no coverage route exists now
        self.assertEqual(rc, 2, o + e)
        self.assertIn("the closed PR list is not complete (complete False)", e)
        self.assertNotIn("Traceback", e)
        self.kept(old)

    def test_a_complete_false_reply_without_an_old_entry_is_not_checked(self):
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: self.two())
        self.assertEqual(rc, 2, o + e)
        self.assertIn("the closed PR list is not complete (complete False)", e)
        self.assertNotIn("open PR list", e)
        self.kept(old)

    def test_complete_false_with_a_cut_or_a_bad_count_is_not_checked(self):
        cases = {"cut true": self.deep(result_rows_cut=True), "cut missing": {k: v for k, v in self.deep().items() if k != "result_rows_cut"},
                 "cut none": self.deep(result_rows_cut=None), "count bool": self.deep(count=True), "count short": self.deep(count=2, rows_shown=2),
                 "count missing": {k: v for k, v in self.deep().items() if k != "count"}, "count text": self.deep(count="3"),
                 "count off": self.deep(count=9)}
        for name, res in cases.items():
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, res=res: res)
            self.assertEqual(rc, 2, name)
            self.assertIn("NOT CHECKED", e, name)
            self.assertNotIn("Traceback", e, name)
            self.assertNotIn("open PR list", e, name)
            self.kept(old)

    def test_an_old_unmerged_close_does_not_make_complete_false_pass(self):
        res = self.two()
        res["prs"].append(real_entry(2601, "Row 8: x", 20.0, merged_at=None, closed_at=iso(time.time() - 20 * DAY)))
        res["count"] = res["rows_shown"] = 3
        old = self.seed()
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 2, o + e)
        self.assertIn("not complete (complete False)", e)
        self.kept(old)

    def test_any_other_complete_value_is_not_checked_and_true_stays_strict(self):
        for v in (None, 1, "true", 0, "false"):
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, v=v: self.deep(complete=v))
            self.assertEqual(rc, 2, repr(v))
            self.assertNotIn("Traceback", e)
            self.kept(old)
        rc, o, e = self.run_feed(lambda repo: self.two(complete=True))      # complete true: the strict path, no look-back needed
        self.assertEqual(rc, 0, e)
        rc, o, e = self.run_feed(lambda repo: self.two(complete=True, result_rows_cut=True))
        self.assertEqual(rc, 2)

    def test_a_closed_unmerged_entry_is_not_in_the_window_and_body_is_written_only_as_text(self):
        res = self.two(complete=True)
        res["prs"].append(real_entry(2800, "Row 7: z", 1.0, merged_at=None))
        res["prs"].append(real_entry(2801, "Row 6: y", 1.0, body="text body"))
        res["count"] = res["rows_shown"] = 4
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        got = {p["number"]: p for p in self.data()["prs"]}
        self.assertEqual(sorted(got), [2702, 2741, 2801])
        self.assertEqual(got[2801]["body"], "text body")
        self.assertNotIn("body", got[2702])
        self.assertIn("dropped 0", o)

    def test_the_refusal_wording_never_says_open_pr_list(self):
        with open(FEEDER) as fh:
            src = fh.read()
        self.assertNotIn("gh_facts.pr_list_why", src)
        self.assertNotRegex(src, r"(?i)open PR list")
        rc, o, e = self.run_feed(lambda repo: None)
        self.assertEqual(rc, 2)
        self.assertIn("closed PR list", e)

    def test_pages_other_than_exactly_one_is_not_checked(self):
        for v in (13, 0, True, 1.0, "1", None):      # 2258: pages 2 to 12 is a complete read now, 13 is the first value over the cap (R4 YES Romanoff 23:05)
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, v=v: self.two(complete=True, pages=v))
            self.assertEqual(rc, 2, repr(v))
            self.assertIn("pages is not a whole number from 1 to 12", e, repr(v))
            self.assertNotIn("Traceback", e)
            self.kept(old)

    def test_rows_shown_that_is_not_the_entry_count_is_not_checked(self):
        for v in (1, 3, True, "2", None, 2.0):
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, v=v: self.two(complete=True, rows_shown=v))
            self.assertEqual(rc, 2, repr(v))
            self.assertIn("rows_shown", e, repr(v))
            self.kept(old)

    def test_pages_and_rows_shown_absent_are_not_required(self):
        res = self.two(complete=True)
        del res["pages"], res["rows_shown"]
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)

    def test_an_entry_whose_state_is_not_closed_is_dropped_and_named(self):
        res = self.two(complete=True)
        res["prs"].append(real_entry(2900, "Row 5: o", 1.0, state="open"))      # state open with merged_at set
        res["count"] = res["rows_shown"] = 3
        rc, o, e = self.run_feed(lambda repo: res)
        self.assertEqual(rc, 0, e)
        self.assertEqual([p["number"] for p in self.data()["prs"]], [2702, 2741])
        self.assertIn("#2900", o + e)
        self.assertIn("dropped 1", o)

    def test_trimmed_fields_and_truncated_bodies_are_not_refused(self):
        rc, o, e = self.run_feed(lambda repo: self.two(complete=True, truncated_bodies=True, fields_trimmed=True))
        self.assertEqual(rc, 0, e)
        for p in self.data()["prs"]:
            self.assertNotIn("body", p)


if __name__ == "__main__":
    unittest.main()
