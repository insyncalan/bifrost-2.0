"""Row 2208: issue-comments.json (tools/sweep_comments.py) and exit-bodies.json (tools/exit_facts_run.py) carry a written-at time, and their readers (tools/sweep_tick.py --comments, tools/exit_facts.py --state-bodies) treat a file older than the limit, with no marker or with a hostile marker, as NOT CHECKED, never as current.
Everything is injected: a stub KV, a fake Dum-E reader, temp folders, the clock passed in. No live KV, Dum-E, GitHub, cron or crontab. No test is skipped."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402
import sweep_tick  # noqa: E402
from test_defect_2144 import KV, Dume, doc, row, slurp, tool  # noqa: E402

NOW = 1796700000
MIN = 60
COMMENTS_LIMIT = 180 * MIN
BODIES_LIMIT = 180 * MIN
SAMPLE = {"version": 2, "comments": {"1": [{"author": "a", "created_at": "2026-12-06T10:00:00Z", "body": "x"}]}}


class Kv0:
    def rows(self):
        return {}

    def failed_lines(self):
        return []

    def get(self, t):
        return None

    def close(self):
        pass


def comments_read(d, name="issue-comments.json", mtime=None, **kw):
    """sweep_tick on an empty ledger with the default gather: -> (rc, lines) of the run that reads the file `d` (a dict or raw text)"""
    with tempfile.TemporaryDirectory() as sd:
        p = os.path.join(sd, name)
        with open(p, "w") as f:
            f.write(d if isinstance(d, str) else json.dumps(d))
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        with open(os.path.join(sd, "closed-by-hand.jsonl"), "w"):      # row 2166: the closed-by-hand file must be there (empty = none)
            pass
        lines = []
        rc = sweep_tick.main(["--state-dir", sd], opener=lambda by: Kv0(), out=lines.append, now=NOW, env={}, events={}, **kw)
        return rc, lines


def bodies_read(d, mtime=None):
    """exit_facts --state-bodies on an empty ledger and an empty facts folder: -> (rc, lines)"""
    with tempfile.TemporaryDirectory() as sd:
        p = os.path.join(sd, "exit-bodies.json")
        with open(p, "w") as f:
            f.write(d if isinstance(d, str) else json.dumps(d))
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        gh = os.path.join(sd, "gh")
        os.makedirs(gh)
        lines = []
        rc = exit_facts.main(["--gh-facts", gh, "--bodies", p, "--state-bodies", "--runlog", sd + "/r", "--db", sd + "/d", "--out", sd + "/o"], out=lines.append,
                             tickets_reader=lambda a, b: ({}, []), changed_reader=lambda *a: set(), now=NOW)
        return rc, lines


def age_lines(lines):
    return [x for x in lines if "NOT CHECKED" in x and ("old" in x or "marker" in x or "written" in x)]


class Defect2208(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "issue-comments.json")

    def test_each_writer_writes_a_written_at_time_and_a_kept_file_keeps_it(self):
        """AP1: sweep_comments and exit_facts_run write an int written-at (the clock passed in); a run that keeps the old file leaves its old time"""
        lines = []
        rc = tool().main(["--out", self.out, "--write"], out=lines.append, opener=lambda n: KV({"1": row(5)}), reader=Dume({"1": doc("one")}), now=NOW)
        self.assertEqual(rc, 0, lines)
        got = json.loads(slurp(self.out))
        self.assertEqual(got["written"], NOW)
        self.assertEqual(sorted(got), ["comments", "version", "written"])
        # a failed run (no ticket read) keeps the old file with its old time
        before = slurp(self.out)
        rc = tool().main(["--out", self.out, "--write"], out=lines.append, opener=lambda n: KV({}), reader=Dume({}), now=NOW + 7 * 3600)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(slurp(self.out), before)
        self.assertEqual(json.loads(slurp(self.out))["written"], NOW)
        # exit_facts_run
        d = self.tmp.name
        gh, wo = os.path.join(d, "gh"), os.path.join(d, "wo")
        os.makedirs(gh)
        os.makedirs(wo)
        with open(os.path.join(gh, "2208-aaaaaaaa.json"), "w") as f:
            f.write("{}")
        args = ["--state-dir", d, "--runlog", d + "/r", "--db", d + "/l", "--gh-facts-dir", gh, "--wo-dir", wo, "--apply"]
        calls = []

        def ok_run(argv, timeout, env):
            calls.append(argv)
            return 0, ""
        rc = exit_facts_run.main(args, run=ok_run, out=lines.append, read_body=lambda t: "Row body", now=NOW)
        self.assertEqual(rc, 0, lines)
        bp = os.path.join(d, "exit-bodies.json")
        got = json.loads(slurp(bp))
        self.assertEqual((got["written"], got["bodies"], got["version"]), (NOW, {"2208": "Row body"}, 2))
        self.assertTrue(any("--state-bodies" in c for c in calls[1:]), calls)      # the facts tool is told this is the writer's file, so it needs the marker
        # a run whose write fails keeps the old file and its old time
        before = slurp(bp)
        os.symlink(os.path.join(d, "victim"), bp + ".tmp")
        rc = exit_facts_run.main(args, run=ok_run, out=lines.append, read_body=lambda t: "New body", now=NOW + 7 * 3600)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(slurp(bp), before)
        self.assertEqual(json.loads(slurp(bp))["written"], NOW)

    def test_a_stale_file_is_not_checked_at_the_limit(self):
        """AP2: age = limit is read, limit + 1 minute is NOT CHECKED naming the file and its age; limit - 1 minute is read; both files"""
        for age, fresh in ((COMMENTS_LIMIT - MIN, True), (COMMENTS_LIMIT, True), (COMMENTS_LIMIT + MIN, False)):
            with self.subTest(file="issue-comments.json", age=age):
                rc, lines = comments_read(dict(SAMPLE, written=NOW - age))
                bad = [x for x in lines if "issue-comments.json" in x and "NOT CHECKED" in x]
                if fresh:
                    self.assertEqual((rc, bad), (0, []), lines)
                else:
                    self.assertEqual(rc, 2, lines)
                    self.assertEqual(len(bad), 1, lines)
                    self.assertIn("%d minutes old" % ((COMMENTS_LIMIT + MIN) // MIN), bad[0])
                    self.assertIn("limit %d" % (COMMENTS_LIMIT // MIN), bad[0])
        for age, fresh in ((BODIES_LIMIT - MIN, True), (BODIES_LIMIT, True), (BODIES_LIMIT + MIN, False)):
            with self.subTest(file="exit-bodies.json", age=age):
                rc, lines = bodies_read({"version": 2, "written": NOW - age, "bodies": {}})
                bad = [x for x in lines if "exit-bodies.json" in x and "NOT CHECKED" in x]
                if fresh:
                    self.assertEqual((rc, bad), (0, []), lines)
                else:
                    self.assertEqual(rc, 2, lines)
                    self.assertEqual(len(bad), 1, lines)
                    self.assertIn("%d minutes old" % ((BODIES_LIMIT + MIN) // MIN), bad[0])
                    self.assertTrue(lines[-1].startswith("exit_facts tickets=- "), lines)      # nothing is made from the stale file
        self.assertEqual(sweep_tick.COMMENTS_MAX_AGE, COMMENTS_LIMIT)
        self.assertEqual(exit_facts.BODIES_MAX_AGE, BODIES_LIMIT)

    def test_a_missing_or_unreadable_marker_is_not_checked(self):
        """AP3: no marker, an unreadable marker and an old unwrapped file are NOT CHECKED; the age comes from the marker, never from the file's mtime"""
        for name, d in (("no marker", SAMPLE), ("unreadable marker", dict(SAMPLE, written=[1])), ("old unwrapped file", {"1": ["a body"]})):
            with self.subTest(file="issue-comments.json", case=name):
                rc, lines = comments_read(d, mtime=NOW)      # a fresh mtime does not rescue it
                self.assertEqual(rc, 2, lines)
                self.assertEqual(len([x for x in lines if "issue-comments.json" in x and "NOT CHECKED" in x]), 1, lines)
        for name, d in (("no marker", {"version": 2, "bodies": {}}), ("unreadable marker", {"version": 2, "written": {}, "bodies": {}}), ("old unwrapped file", {"2208": "Row body"})):
            with self.subTest(file="exit-bodies.json", case=name):
                rc, lines = bodies_read(d, mtime=NOW)
                self.assertEqual(rc, 2, lines)
                self.assertEqual(len([x for x in lines if "exit-bodies.json" in x and "NOT CHECKED" in x]), 1, lines)
        rc, lines = bodies_read("not json {")
        self.assertEqual(rc, 2, lines)
        # 0 mtime reads: a good marker with a file mtime of 1970 is read; a stale marker with a fresh mtime is not
        self.assertEqual(comments_read(dict(SAMPLE, written=NOW), mtime=1)[0], 0)
        self.assertEqual(bodies_read({"version": 2, "written": NOW, "bodies": {}}, mtime=1)[0], 0)
        self.assertEqual(comments_read(dict(SAMPLE, written=NOW - COMMENTS_LIMIT - MIN), mtime=NOW)[0], 2)
        self.assertEqual(bodies_read({"version": 2, "written": NOW - BODIES_LIMIT - MIN, "bodies": {}}, mtime=NOW)[0], 2)

    def test_hostile_marker_values_are_not_checked(self):
        """AP4: '', None, a time in the future, a non-integer, a negative number and a bool are NOT CHECKED in both readers"""
        hostile = {"empty string": "", "None": None, "future": NOW + 1, "float": 1.5e9, "ISO text": "2026-12-08T03:52:01Z", "negative": -5, "bool": True, "zero": 0}
        for name, v in hostile.items():
            with self.subTest(file="issue-comments.json", value=name):
                rc, lines = comments_read(dict(SAMPLE, written=v))
                self.assertEqual(rc, 2, lines)
                self.assertEqual(len([x for x in lines if "issue-comments.json" in x and "NOT CHECKED" in x]), 1, lines)
            with self.subTest(file="exit-bodies.json", value=name):
                rc, lines = bodies_read({"version": 2, "written": v, "bodies": {}})
                self.assertEqual(rc, 2, lines)
                self.assertEqual(len([x for x in lines if "exit-bodies.json" in x and "NOT CHECKED" in x]), 1, lines)
        rc, lines = comments_read(dict(SAMPLE, written=NOW))      # the same files with a good marker are read
        self.assertEqual((rc, [x for x in lines if "NOT CHECKED" in x]), (0, []), lines)

    def test_the_body_format_and_schedule_are_unchanged(self):
        """AP5: the comments format version stays 2 and its readers still take the file; the cron lines of both writers are as before; the new key is the only addition"""
        sc = tool()
        self.assertEqual(sc.FORMAT_VERSION, 2)
        self.assertEqual(sc.CRON_MINUTE, 41)
        lines = []
        sc.main(["--print-cron", "--state-dir", "/s", "--python", "py", "--checkout", "/c"], out=lines.append)
        self.assertTrue(lines[-1].startswith("41 * * * * timeout -k 10 300 flock -n /s/sweep-comments.cron.lock py /c/tools/sweep_comments.py --out /s/issue-comments.json --write"), lines)
        from bifrost import sweep_readers
        text = dict(SAMPLE, written=NOW)
        self.assertEqual(set(text) - {"written"}, set(SAMPLE))
        self.assertIsNotNone(sweep_readers.donecheck_data("1", {"version": 2, "comments": {"1": []}, "written": NOW}))      # the done-check reader ignores the new key
        self.assertEqual(exit_facts_run.STALE_TMP_SECONDS, 600)
        self.assertFalse(hasattr(exit_facts_run, "cron_lines"))      # exit_facts_run has no schedule text of its own to change


if __name__ == "__main__":
    unittest.main()
