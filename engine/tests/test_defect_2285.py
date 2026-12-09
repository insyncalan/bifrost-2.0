"""Row 2285: the merged-PR cron log line says what each step did, so a healthy run (only standing NOT CHECKED rows) is told
apart from a new problem. Words only: no exit code changes, no apply flag is touched. Stub tools in a tmp dir."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
WRAPPER = os.path.join(ROOT, "tools", "pr_merged_cron.sh")
FEEDER = os.path.join(ROOT, "tools", "pr_merged_feed.py")

NOW = int(time.time())
WINDOW_FROM = NOW - 3 * 86400


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name
        self.st = os.path.join(self.d, "st")
        self.pd = os.path.join(self.st, "pr-merged")
        os.makedirs(self.pd)
        self.list = os.path.join(self.pd, "merged.json")
        self.log = os.path.join(self.pd, "cron.log")
        self.stubs = os.path.join(self.d, "stubs")
        os.makedirs(self.stubs)
        self.feed = self.stub("feed_stub.py", "", "", 2)       # a feeder that writes nothing; the list on disk is kept
        self.write_list(age=300, n=182)

    def stub(self, name, out, err, rc):
        p = os.path.join(self.stubs, name)
        with open(p, "w") as fh:
            fh.write("import sys\nsys.stdout.write(%r)\nsys.stderr.write(%r)\nsys.exit(%d)\n" % (out, err, rc))
        return p

    def write_list(self, age=300, n=3):
        with open(self.list, "w") as fh:
            json.dump({"written_at": int(time.time()) - age, "window_from": int(time.time()) - 3 * 86400, "prs": [{"number": i + 1} for i in range(n)]}, fh)

    def run_wrapper(self, link=("", "", 0), gstate=("", "", 0), mover=("", "", 0)):
        env = dict(os.environ, PR_MERGED_STATE=self.st, PR_MERGED_PYTHON=sys.executable, PR_MERGED_FEEDER=self.feed, PR_MERGED_FRESH=FEEDER,
                   PR_MERGED_TOOL=self.stub("link.py", *link), PR_MERGED_GSTATE=self.stub("gstate.py", *gstate), PR_MERGED_MOVER=self.stub("mover.py", *mover))
        r = subprocess.run(["bash", WRAPPER], env=env, capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def line(self):
        with open(self.log) as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 1, lines)
        return lines[0]


LINK = ("read 3 PRs, 3 merged (feed written_at 1, window_from 2)\nWOULD LINK row 5 -> PR 9\n", "NOT CHECKED: PR 3: row 7 not linked: the row pr is 4\nNOT CHECKED: a planned link would be refused (--apply would not write it)\n", 2)
GSTATE = ("WOULD WRITE ticket 1: gh_state pr 4 head abcd1234 merged_at x\n"
          "NOT CHECKED: ticket 2: PR 5 is not in the merged feed, no gh_state written\n"
          "NOT CHECKED: ticket 3: PR 6 is not in the merged feed, no gh_state written\n"
          "NOT CHECKED: ticket 4: PR 7 merged before the feed window (2026-12-06), no gh_state written\n"
          "merged-gh-state dry-run written=1 not_checked=3 feed written_at=1 window_from=2 read=0 would_write=1 left_over_cap=0\n", "", 2)
MOVER = ("WOULD MOVE ticket 8: stage 2 -> 5, PR 12 MERGED on head " + "a" * 40 + "\n"
         "NOT CHECKED: ticket 9: PR 13 is not in the merged feed (open, closed, or merged before window_from 5: the feed cannot say which), never MERGED\n"
         "merged-to-5 dry-run moved=1 not_checked=1 feed written_at=1 window_from=2\n", "", 2)


class AP1(Base):
    def test_the_log_line_names_written_and_not_checked_per_step(self):
        rc, o, e = self.run_wrapper(link=LINK, gstate=GSTATE, mover=MOVER)
        self.assertEqual(rc, 2)
        s = self.line()
        self.assertIn("link_written=1 link_not_checked=1", s)
        self.assertIn("gstate_written=1 gstate_not_checked=3", s)
        self.assertIn("mover_written=1 mover_not_checked=1", s)
        self.assertIn('gstate_reasons="not in the feed=2;merged before the feed window=1"', s)
        self.assertIn('mover_reasons="not in the feed=1"', s)
        self.assertIn('link_reasons="', s)
        self.assertIn("fresh=0 link=2 mover=2 gstate=2 rc=2", s)       # the old part of the line is as it was

    def test_a_step_with_nothing_to_report_says_zero_and_no_reasons(self):
        rc, o, e = self.run_wrapper()
        self.assertEqual(rc, 0)
        s = self.line()
        self.assertIn("link_written=0 link_not_checked=0", s)
        self.assertIn('gstate_reasons=""', s)

    def test_the_step_output_still_reaches_stdout_and_stderr(self):
        rc, o, e = self.run_wrapper(link=LINK, gstate=GSTATE, mover=MOVER)
        self.assertIn("WOULD LINK row 5 -> PR 9", o)
        self.assertIn("NOT CHECKED: PR 3: row 7 not linked", e)
        self.assertIn("merged-to-5 dry-run moved=1", o)

    def test_a_skipped_step_is_named_skipped(self):
        self.write_list(age=99999)
        rc, o, e = self.run_wrapper(link=LINK)
        self.assertEqual(rc, 2)
        self.assertIn("link=skipped", self.line())
        self.assertIn("link_written=skipped", self.line())


class AP2(unittest.TestCase):
    def rows(self, merged_at=None, where="gh_state"):
        row = dict(row=5, stage=2, pr=77, title="t", owner="o", stage_numbering=2)
        if merged_at:
            row[where] = {"merged_at": merged_at} if where == "gh_state" else {"pr": 77, "merged_at": merged_at}
        return row

    def plan(self, row):
        import merged_gh_state as g
        return g.plan_row("5", row, {}, None, window_from=WINDOW_FROM)

    def test_a_pr_older_than_the_window_is_named_not_just_missing(self):
        kind, _f, line = self.plan(self.rows(iso(WINDOW_FROM - 86400)))
        self.assertEqual(kind, "not_checked")
        self.assertIn("merged before the feed window (%s)" % iso(WINDOW_FROM)[:10], line)
        self.assertNotIn("not in the merged feed", line)
        kind, _f, line = self.plan(self.rows(iso(WINDOW_FROM - 86400), where="merge_event"))
        self.assertIn("merged before the feed window", line)

    def test_a_pr_inside_the_window_and_missing_keeps_not_in_the_feed(self):
        _k, _f, line = self.plan(self.rows(iso(WINDOW_FROM + 3600)))
        self.assertIn("is not in the merged feed", line)
        _k, _f, line = self.plan(self.rows(None))          # no date on the row: it cannot be said, so the old words stay
        self.assertIn("is not in the merged feed", line)

    def test_the_mover_names_the_old_pr_with_the_same_words(self):
        import merged_to_5 as m
        row = self.rows(iso(WINDOW_FROM - 86400))
        row["gh_state"].update(pr=77)
        kind, _e, line = m.plan_row("5", row, {}, window_from=WINDOW_FROM)
        self.assertEqual(kind, "not_checked")
        self.assertIn("merged before the feed window (%s)" % iso(WINDOW_FROM)[:10], line)


class AP3(unittest.TestCase):
    def test_a_missing_checks_file_is_named_with_its_path(self):
        import merged_gh_state as g

        class C:
            def checks(self, head):
                raise FileNotFoundError(2, "No such file or directory", "/tower/state/dume/missing-checks.json")
        why = g.dume_checks_reader(C())("a" * 40)[1]
        self.assertIn("FileNotFoundError", why)
        self.assertIn("/tower/state/dume/missing-checks.json", why)

    def test_an_error_without_a_path_keeps_its_old_words(self):
        import merged_gh_state as g

        class C:
            def checks(self, head):
                raise ValueError("x")
        self.assertEqual(g.dume_checks_reader(C())("a" * 40)[1], "the checks read failed (ValueError)")


class AP4(Base):
    def test_the_exit_code_is_unchanged(self):
        for link, gs, mv, want in ((("", "", 0), ("", "", 0), ("", "", 0), 0), (LINK, GSTATE, MOVER, 2), (("", "", 0), ("", "", 2), ("", "", 0), 2)):
            if os.path.exists(self.log):
                os.unlink(self.log)
            rc, o, e = self.run_wrapper(link=link, gstate=gs, mover=mv)
            self.assertEqual(rc, want)
            self.assertIn("rc=%d" % want, self.line())

    def test_no_apply_flag_is_created_or_touched(self):
        self.run_wrapper(link=LINK, gstate=GSTATE, mover=MOVER)
        self.assertEqual(sorted(f for f in os.listdir(self.pd) if f.startswith("apply")), [])
        self.assertIn("mode=dry mover_mode=dry", self.line())

    def test_the_helper_never_writes_a_flag_or_a_file_of_its_own(self):
        before = set(os.listdir(self.pd))
        self.run_wrapper(link=LINK, gstate=GSTATE, mover=MOVER)
        left = set(os.listdir(self.pd)) - before
        self.assertEqual(left, {"cron.log"}, left)


class AP5(Base):
    def test_the_log_line_has_feed_age_and_count(self):
        self.write_list(age=300, n=182)
        self.run_wrapper()
        s = self.line()
        self.assertIn("feed_prs=182", s)
        age = int(s.split("feed_age=")[1].split("s")[0])
        self.assertTrue(299 <= age <= 400, s)

    def test_an_unreadable_list_says_not_checked_never_a_zero(self):
        with open(self.list, "w") as fh:
            fh.write("{not json")
        self.run_wrapper()
        s = self.line()
        self.assertIn("feed_age=NOT_CHECKED", s)
        self.assertIn("feed_prs=NOT_CHECKED", s)


if __name__ == "__main__":
    unittest.main()
