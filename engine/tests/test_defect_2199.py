"""Row 2199 (Bifrost 2.0 defect): pr_link needs a JSON list of open PRs and nothing produced it on a timer.
tools/pr_list_feed.py reads the open PR list through Dum-E (injected reader here) and writes it atomically; tools/pr_link_cron.sh runs the feeder, the age check and tools/pr_link.py (dry unless an apply flag file exists).
Fixtures only: fake readers, stub scripts, temp dirs; no network, no Dum-E, no crontab, nothing under ~/wo. APs claimed by this file: AP1 to AP5 (see the PR body)."""
import contextlib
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
WRAPPER = os.path.join(ROOT, "tools", "pr_link_cron.sh")
DOC = os.path.join(ROOT, "docs", "pr-link-install.md")


def feed():
    import pr_list_feed
    return pr_list_feed


def good(*numbers):
    prs = [{"number": n, "title": "Row %d: t" % n, "head": {"ref": "row-%d" % n}, "state": "open", "extra": "x"} for n in numbers]
    return {"state": "open", "count": len(prs), "pages": 1, "complete": True, "prs": prs, "result_rows_cut": False}


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name
        self.out = os.path.join(self.d, "prs.json")

    def run_feed(self, reader, extra=(), **kw):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            rc = feed().main(["--out", self.out] + list(extra), reader=reader, **kw)
        return rc, o.getvalue(), e.getvalue()

    def seed(self, text=None, path=None, written_at="now", **extra):
        """write a list file: an object with the written_at INSIDE it (the file time stays whatever it is)"""
        if text is None:
            body = {"written_at": int(time.time()) if written_at == "now" else written_at, "prs": [{"number": 1, "title": "old", "head": {"ref": "row-1"}}]}
            body.update(extra)
            text = json.dumps(body) + "\n"
        with open(path or self.out, "w") as fh:
            fh.write(text)
        return text


class AP1(Base):
    def test_a_failed_read_keeps_the_old_list(self):
        old = self.seed()
        short = good(1, 2, 3)
        short["prs"] = short["prs"][:2]                  # count 3, two entries read
        not_complete = good(1, 2)
        not_complete["complete"] = False
        bad_reads = {"read failed": None, "short read (count 3, 2 entries)": short, "not complete": not_complete}
        for name, res in bad_reads.items():
            rc, o, e = self.run_feed(lambda repo, res=res: res)
            self.assertEqual(rc, 2, name)
            self.assertIn("NOT CHECKED", e, name)
            with open(self.out) as fh:
                self.assertEqual(fh.read(), old, name)
        self.assertEqual(sorted(os.listdir(self.d)), ["prs.json"])       # no temp file left behind
        rc, o, e = self.run_feed(lambda repo: good(7, 5))                  # a whole read replaces it
        self.assertEqual(rc, 0)
        with open(self.out) as fh:
            doc = json.load(fh)
        self.assertEqual(sorted(doc), ["prs", "written_at"])
        self.assertIsInstance(doc["written_at"], int)
        self.assertLessEqual(abs(time.time() - doc["written_at"]), 60)
        data = doc["prs"]
        self.assertEqual([p["number"] for p in data], [5, 7])
        self.assertEqual(data[0], {"number": 5, "title": "Row 5: t", "head": {"ref": "row-5"}})


class AP2(Base):
    def test_the_list_is_written_atomically_and_safely(self):
        F = feed()
        victim = os.path.join(self.d, "victim.txt")
        with open(victim, "w") as fh:
            fh.write("keep")
        # 1 symlink at the target path
        os.symlink(victim, self.out)
        rc, o, e = self.run_feed(lambda repo: good(1))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        with open(victim) as fh:
            self.assertEqual(fh.read(), "keep")
        os.unlink(self.out)
        # 1 directory at the target path
        os.mkdir(self.out)
        rc, o, e = self.run_feed(lambda repo: good(1))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        os.rmdir(self.out)
        # 1 symlink planted at the temp path: O_EXCL and O_NOFOLLOW refuse it, the victim is untouched
        planted = os.path.join(self.d, ".prs.json.planted.tmp")
        os.symlink(victim, planted)
        rc, o, e = self.run_feed(lambda repo: good(1), tmp_name=lambda target: planted)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        with open(victim) as fh:
            self.assertEqual(fh.read(), "keep")
        self.assertFalse(os.path.exists(self.out))
        os.unlink(planted)
        # 1 stale temp from a killed run does not block the next run
        stale = os.path.join(self.d, ".prs.json.99999.dead.tmp")
        with open(stale, "w") as fh:
            fh.write("half")
        rc, o, e = self.run_feed(lambda repo: good(3))
        self.assertEqual(rc, 0, e)
        with open(self.out) as fh:
            self.assertEqual([p["number"] for p in json.load(fh)["prs"]], [3])
        with open(stale) as fh:
            self.assertEqual(fh.read(), "half")
        # the code opens the temp with O_EXCL and O_NOFOLLOW and renames it
        with open(os.path.join(ROOT, "tools", "pr_list_feed.py")) as fh:
            src = fh.read()
        for word in ("os.O_EXCL", "os.O_NOFOLLOW", "os.replace"):
            self.assertIn(word, src)


class Wrapper(Base):
    """a wrapper run on a scratch state dir with stub scripts in place of the feeder and the linker"""
    def setUp(self):
        super().setUp()
        self.st = os.path.join(self.d, "st")
        os.makedirs(os.path.join(self.st, "pr-link"))
        self.list = os.path.join(self.st, "pr-link", "prs.json")
        self.flag = os.path.join(self.st, "pr-link", "apply")
        self.log = os.path.join(self.st, "pr-link", "cron.log")
        self.calls = os.path.join(self.d, "calls.txt")
        self.link_stub = os.path.join(self.d, "link_stub.py")
        with open(self.link_stub, "w") as fh:
            fh.write("import sys, json\na = sys.argv[1:]\nf = open(%r, 'a')\nf.write('link ' + ' '.join('FILE' if x == a[a.index('--prs') + 1] else x for x in a) + '\\n')\nf.write('arr ' + json.dumps(json.load(open(a[a.index('--prs') + 1]))) + '\\n')\n" % self.calls)
        self.feed_stub = os.path.join(self.d, "feed_stub.py")
        with open(self.feed_stub, "w") as fh:        # a feeder that reads nothing and writes nothing (rc 2), as a failed read does
            fh.write("import sys\nopen(%r, 'a').write('feed\\n')\nsys.exit(2)\n" % self.calls)
        self.seed(path=self.list, written_at=int(time.time()) - 60)

    def run_wrapper(self, use_real_feeder=False):
        env = dict(os.environ, PR_LINK_STATE=self.st, PR_LINK_PYTHON=sys.executable,
                   PR_LINK_TOOL=self.link_stub, PR_LINK_FEEDER=os.path.join(ROOT, "tools", "pr_list_feed.py") if use_real_feeder else self.feed_stub,
                   PR_LINK_FEEDER_FRESH=os.path.join(ROOT, "tools", "pr_list_feed.py"))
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


class AP3(Wrapper):
    def test_the_wrapper_is_dry_by_default_and_logs_one_line(self):
        # state 1: no flag file; 2: a directory as the flag; 3: a regular file as the flag
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, e)
        self.assertEqual(len(self.log_lines()), 1)
        self.assertEqual(self.link_calls(), ["link --prs FILE"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.st, "pr-link"))), ["cron.log", "prs.json"])     # the temp array file is gone
        os.mkdir(self.flag)
        self.run_wrapper()
        self.assertEqual(len(self.log_lines()), 2)
        self.assertNotIn("--apply", self.link_calls()[-1])
        os.rmdir(self.flag)
        os.symlink(self.list, self.flag)                 # a symlink is not a regular file: dry
        self.run_wrapper()
        self.assertEqual(len(self.log_lines()), 3)
        self.assertNotIn("--apply", self.link_calls()[-1])
        os.unlink(self.flag)
        open(self.flag, "w").close()
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, e)
        self.assertEqual(len(self.log_lines()), 4)
        self.assertEqual(self.link_calls()[-1], "link --prs FILE --apply")
        last = self.log_lines()[-1]
        self.assertIn("rc=0", last)
        self.assertIn("apply", last)
        self.assertIn("dry", self.log_lines()[0])


class AP4(Wrapper):
    def test_a_stale_list_is_not_checked(self):
        self.seed(path=self.list, written_at=int(time.time()) - 3 * 3600)
        open(self.flag, "w").close()                     # even with the apply flag: never a link
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", o + e)
        self.assertEqual(self.link_calls(), [])
        self.assertEqual(len(self.log_lines()), 1)
        self.assertIn("rc=2", self.log_lines()[0])
        # the age is the written_at inside the list: a list written 1 hour ago is used
        self.seed(path=self.list, written_at=int(time.time()) - 3600)
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(len(self.link_calls()), 1)
        # the check itself: a missing list and a list from the future are NOT CHECKED too
        F = feed()
        self.assertEqual(F.fresh_why(self.list, now=time.time() + 3 * 3600)[0], False)
        self.assertEqual(F.fresh_why(os.path.join(self.d, "absent.json"))[0], False)
        self.assertEqual(F.fresh_why(self.list, now=time.time() - 7200)[0], False)
        self.assertEqual(F.fresh_why(self.list, now=time.time() + 600)[0], True)


class AP6(Wrapper):
    """row ruling: the age comes from written_at inside the file only; the file mtime is never a fallback"""
    HOSTILE = {"empty": "", "none": None, "future": None, "non-integer": 12.5, "text number": "123", "bool": True}

    def test_a_hostile_written_at_is_not_checked(self):
        F = feed()
        now = int(time.time())
        cases = dict(self.HOSTILE)
        cases["future"] = now + 3600
        cases["float whole"] = float(now)
        cases["zero"] = 0
        for name, w in cases.items():
            self.seed(path=self.list, written_at=w)
            ok, why = F.fresh_why(self.list)
            self.assertFalse(ok, name)
            self.assertIn("written_at" if name != "future" else "future", why, name)
            open(self.flag, "w").close()
            rc, o, e = self.run_wrapper()
            self.assertEqual(rc, 2, name + o + e)
            self.assertEqual(self.link_calls(), [], name)
            self.assertIn("rc=2", self.log_lines()[-1], name)
        # a missing key, a bare list (the old shape) and a prs that is not a list
        for name, text in {"missing key": json.dumps({"prs": []}), "bare list": "[]\n", "prs not a list": json.dumps({"written_at": now, "prs": "x"}), "not json": "{"}.items():
            self.seed(text=text, path=self.list)
            self.assertFalse(F.fresh_why(self.list)[0], name)
        self.assertEqual(self.link_calls(), [])

    def test_a_fresh_file_time_does_not_make_a_stale_list_fresh(self):
        F = feed()
        self.seed(path=self.list, written_at=int(time.time()) - 3 * 3600)
        t = time.time()
        os.utime(self.list, (t, t))                      # touched: the file time is now
        self.assertFalse(F.fresh_why(self.list)[0])
        open(self.flag, "w").close()
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2, o + e)
        self.assertEqual(self.link_calls(), [])
        # and the other way: an old file time does not make a fresh list stale
        self.seed(path=self.list, written_at=int(time.time()) - 60)
        os.utime(self.list, (t - 9 * 3600, t - 9 * 3600))
        self.assertTrue(F.fresh_why(self.list)[0])
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(len(self.link_calls()), 1)
        # no code line reads a file time
        for rel in ("tools/pr_list_feed.py", "tools/pr_link_cron.sh"):
            with open(os.path.join(ROOT, rel)) as fh:
                code = [l for l in fh.read().splitlines() if not l.lstrip().startswith("#")]
            self.assertFalse([l for l in code if "mtime" in l.replace("the file mtime is never", "") and "never" not in l], rel)
            self.assertFalse([l for l in code if "os.stat" in l or "getmtime" in l or "stat -c" in l or "find " in l and "-newer" in l], rel)

    def test_the_wrapper_end_to_end_with_the_real_feeder(self):
        """a stub reader is not reachable from the shell, so the real feeder runs with a failed read (no Dum-E here) and a seeded list; then a list the feeder wrote is read back"""
        # the feeder's own file is accepted by the age check and its prs reach the linker as a bare array
        F = feed()
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            rc = F.main(["--out", self.list], reader=lambda repo: good(7, 5))
        self.assertEqual(rc, 0)
        rc, o, e = self.run_wrapper()                    # feeder stub fails (rc 2), the list just written is fresh
        self.assertEqual(rc, 0, o + e)
        with open(self.calls) as fh:
            lines = fh.read().splitlines()
        arr = [json.loads(l[4:]) for l in lines if l.startswith("arr ")]
        self.assertEqual(len(arr), 1)
        self.assertEqual([p["number"] for p in arr[0]], [5, 7])
        self.assertIsInstance(arr[0], list)
        self.assertIn("feed=2 fresh=0 link=0 rc=0", self.log_lines()[-1])
        # the real feeder in the wrapper: no ~/wo here, so the read is NOT CHECKED and the seeded list decides
        self.seed(path=self.list, written_at=int(time.time()) - 3 * 3600)
        env_wo = os.path.join(self.d, "nowo")
        os.makedirs(env_wo)
        env = dict(os.environ, PR_LINK_STATE=self.st, PR_LINK_PYTHON=sys.executable, PR_LINK_TOOL=self.link_stub,
                   PR_LINK_FEEDER=os.path.join(ROOT, "tools", "pr_list_feed.py"), BIFROST_WO=env_wo)
        before = len(self.link_calls())
        r = subprocess.run(["bash", WRAPPER], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("NOT CHECKED", r.stdout + r.stderr)
        self.assertEqual(len(self.link_calls()), before)
        self.assertIn("feed=2 fresh=2 link=skipped rc=2", self.log_lines()[-1])


class AP5(Base):
    def test_the_docs_name_the_cron_line_and_nothing_is_installed(self):
        with open(DOC) as fh:
            doc = fh.read()
        self.assertIn("pr_link_cron.sh", doc)
        cron = [l for l in doc.splitlines() if l.lstrip().startswith("*/") and "pr_link_cron.sh" in l]
        self.assertEqual(len(cron), 1)
        self.assertIn("flock -n", cron[0])
        self.assertIn("timeout", cron[0])
        self.assertIn("apply", doc)                      # the apply flag file is named
        # the tool prints the same kind of line and installs nothing
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            rc = feed().main(["--print-cron", "--state-dir", self.d, "--checkout", "/ck"])
        self.assertEqual(rc, 0)
        lines = o.getvalue().splitlines()
        self.assertTrue(any(l.startswith("*/") and "pr_link_cron.sh" in l for l in lines))
        self.assertEqual(os.listdir(self.d), [])         # wrote nothing
        for rel in ("tools/pr_list_feed.py", "tools/pr_link_cron.sh"):
            with open(os.path.join(ROOT, rel)) as fh:
                text = fh.read()
            self.assertNotRegex(text, r"crontab\s+-|/var/spool/cron|/etc/cron", rel)      # no line that edits a crontab


class AP7(Base):
    def test_a_reply_without_the_complete_keys_is_not_checked_and_keeps_the_old_list(self):
        old = self.seed()
        for name, res in {"no keys": {"prs": [], "count": 0},
                          "no result_rows_cut": {"prs": [], "count": 0, "complete": True},
                          "no complete": {"prs": [], "count": 0, "result_rows_cut": False},
                          "complete 1": dict(good(1), complete=1),
                          "cut None": dict(good(1), result_rows_cut=None)}.items():
            rc, o, e = self.run_feed(lambda repo, res=res: res)
            self.assertEqual(rc, 2, name)
            self.assertIn("NOT CHECKED", e, name)
            with open(self.out) as fh:
                self.assertEqual(fh.read(), old, name)

    def test_a_bad_number_is_not_checked_and_named(self):
        for bad in (10 ** 30, 100000000, 0, True, 7.0, "7", float("nan"), -3):
            res = good(1, 2)
            res["prs"][1]["number"] = bad
            old = self.seed()
            rc, o, e = self.run_feed(lambda repo, res=res: res)
            self.assertEqual(rc, 2, repr(bad))
            self.assertIn("NOT CHECKED", e, repr(bad))
            self.assertIn("entry 1", e, repr(bad))
            with open(self.out) as fh:
                self.assertEqual(fh.read(), old, repr(bad))
        rc, o, e = self.run_feed(lambda repo: good(1, 99999999))
        self.assertEqual(rc, 0)

    def test_a_reader_that_raises_is_not_checked(self):
        old = self.seed()
        for exc in (TimeoutError("t"), OSError("o"), ValueError("v")):
            def rd(repo, exc=exc):
                raise exc
            rc, o, e = self.run_feed(rd)
            self.assertEqual(rc, 2, type(exc).__name__)
            self.assertIn("NOT CHECKED", e)
            self.assertNotIn("Traceback", e)
            with open(self.out) as fh:
                self.assertEqual(fh.read(), old)

    def test_no_text_says_an_allow_rule_is_needed_and_the_docs_name_the_merged_job(self):
        with open(DOC) as fh:
            doc = fh.read()
        with open(os.path.join(ROOT, "tools", "pr_list_feed.py")) as fh:
            src = fh.read()
        for name, text in (("doc", doc), ("tool", src)):
            self.assertNotIn("needs a Dum-E allow rule", text, name)
            self.assertNotIn("needs an allow rule", text, name)
        self.assertIn("OPEN_READS", doc)
        self.assertIn("pr_merged_feed", doc)             # the merged list comes from row 2210 (PR 1032)

    def test_the_state_writers_allow_list_names_the_feeder(self):
        with open(os.path.join(HERE, "test_g11_row_state_stores.py")) as fh:
            self.assertIn('"tools/pr_list_feed.py":', fh.read())


class Round3(Base):
    def test_an_empty_window_does_not_overwrite_a_good_list(self):
        old = self.seed()
        empty = {"state": "open", "count": 0, "pages": 1, "complete": True, "prs": [], "result_rows_cut": False}
        rc, o, e = self.run_feed(lambda repo: empty)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        self.assertNotIn("Traceback", e)
        with open(self.out) as fh:
            self.assertEqual(fh.read(), old)

    def test_a_fifo_at_the_list_path_does_not_hang_the_reader(self):
        os.mkfifo(self.out)
        code = "import sys; sys.path.insert(0, %r); import pr_list_feed as f\ntry:\n    f.read_list(%r)\nexcept f.NotChecked:\n    print('NC')\n" % (os.path.join(ROOT, "tools"), self.out)
        try:
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            self.fail("read_list hung on a FIFO")
        self.assertEqual(r.stdout.strip(), "NC", r.stderr)
        try:
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "pr_list_feed.py"), "--out", self.out, "--check-fresh"], capture_output=True, text=True, timeout=10)
        except subprocess.TimeoutExpired:
            self.fail("--check-fresh hung on a FIFO")
        self.assertEqual(r.returncode, 2)
        self.assertIn("NOT CHECKED", r.stderr)

    def test_deep_json_is_not_checked_never_a_traceback(self):
        with open(self.out, "w") as fh:
            fh.write("[" * 100000 + "]" * 100000)
        rc, o, e = self.run_feed(lambda repo: good(1), extra=["--check-fresh"])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", e)
        self.assertNotIn("Traceback", e)
        with open(self.out, "w") as fh:
            fh.write('{"written_at": ' + "[" * 100000 + "]" * 100000 + "}")
        rc, o, e = self.run_feed(lambda repo: good(1), extra=["--check-fresh"])
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", e)


if __name__ == "__main__":
    unittest.main()
