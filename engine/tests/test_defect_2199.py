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

    def seed(self, text='[{"number": 1, "title": "old", "head": {"ref": "row-1"}}]\n'):
        with open(self.out, "w") as fh:
            fh.write(text)
        return text

    def age(self, seconds):
        t = time.time() - seconds
        os.utime(self.out, (t, t))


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
            data = json.load(fh)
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
            self.assertEqual([p["number"] for p in json.load(fh)], [3])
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
            fh.write("import sys\nopen(%r, 'a').write('link ' + ' '.join(sys.argv[1:]) + '\\n')\n" % self.calls)
        self.feed_stub = os.path.join(self.d, "feed_stub.py")
        with open(self.feed_stub, "w") as fh:        # a feeder that reads nothing and writes nothing (rc 2), as a failed read does
            fh.write("import sys\nopen(%r, 'a').write('feed\\n')\nsys.exit(2)\n" % self.calls)
        with open(self.list, "w") as fh:
            fh.write("[]\n")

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
        self.assertEqual(self.link_calls(), ["link --prs %s" % self.list])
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
        self.assertEqual(self.link_calls()[-1], "link --prs %s --apply" % self.list)
        last = self.log_lines()[-1]
        self.assertIn("rc=0", last)
        self.assertIn("apply", last)
        self.assertIn("dry", self.log_lines()[0])


class AP4(Wrapper):
    def test_a_stale_list_is_not_checked(self):
        t = time.time() - 3 * 3600
        os.utime(self.list, (t, t))
        open(self.flag, "w").close()                     # even with the apply flag: never a link
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", o + e)
        self.assertEqual(self.link_calls(), [])
        self.assertEqual(len(self.log_lines()), 1)
        self.assertIn("rc=2", self.log_lines()[0])
        # the age is the list's own write time: a list whose write time is 1 hour old is used
        t = time.time() - 3600
        os.utime(self.list, (t, t))
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0, o + e)
        self.assertEqual(len(self.link_calls()), 1)
        # the check itself: a missing list and a list from the future are NOT CHECKED too
        F = feed()
        self.assertEqual(F.fresh_why(self.list, now=time.time() + 3 * 3600)[0], False)
        self.assertEqual(F.fresh_why(os.path.join(self.d, "absent.json"))[0], False)
        self.assertEqual(F.fresh_why(self.list, now=time.time() - 7200)[0], False)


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


if __name__ == "__main__":
    unittest.main()
