"""Row 2138 (Bifrost 2.0, headless pipeline, no UI): the ticket found NO code gap, so these tests pin what the audit read: the cut cron line, the cut.apply switch, the two real causes of a cutfail file, one clean dry cut and the release_exec no-send-file line.
Reuses the fakes of test_g11_cut_run.py, test_w9_4a_daily_cut_reads.py and test_g11_v1_release_exec_publish.py. Nothing here calls GitHub, Dum-E or a sender.
AP6 (the first live cut) is NOT built: cuts are paused by Alan, so there is no test for it."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_g11_cut_run as g11  # noqa: E402
import test_g11_v1_release_exec_publish as rxbase  # noqa: E402
import test_w9_4a_daily_cut_reads as w9  # noqa: E402
import cut_run  # noqa: E402
import release_exec  # noqa: E402

REPO, STATE, LOGS = "/r", "/s", "/l"


class Cron(unittest.TestCase):
    def test_cut_cron_matches_design(self):
        self.assertEqual(cut_run.cron_line(REPO, STATE, LOGS), "0 8,20 * * * python3 /r/tools/cut_run.py --min 1 >> /l/cut.out 2>&1")
        self.assertEqual(cut_run.check_cron_line(REPO, LOGS), "10 8,20 * * * python3 /r/tools/cut_run.py --check-slot >> /l/cut.out 2>&1")
        for ln in (cut_run.cron_line(REPO, STATE, LOGS), cut_run.check_cron_line(REPO, LOGS)):
            self.assertNotIn("--apply", ln)
            self.assertNotIn("flock", ln)
            self.assertEqual(ln.split()[2:5], ["*", "*", "*"])                       # every day
            self.assertEqual(ln.split()[1], "8,20")                                  # 08:00 and 20:00 UTC = 12:00 and 00:00 Dubai


class Switch(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name

    def test_cut_live_switched_only_by_apply_file(self):
        self.assertNotIn("--apply", cut_run.command(self.d, 1, version=None))
        self.assertIn("--no-send", cut_run.command(self.d, 1, version=None))
        self.assertFalse(cut_run.apply_flag(self.d))
        path = os.path.join(self.d, "cut.apply")
        with open(path, "w") as f:
            f.write("x")
        self.assertTrue(cut_run.apply_flag(self.d))
        live = cut_run.command(self.d, 1, version=None)
        self.assertIn("--apply", live)
        self.assertNotIn("--no-send", live)
        for make in (lambda p: open(p, "w").close(), os.mkdir, lambda p: os.symlink("/nonexistent-2138", p)):      # empty file, folder, link
            if os.path.isdir(path) and not os.path.islink(path):
                os.rmdir(path)
            elif os.path.lexists(path):
                os.remove(path)
            make(path)
            with self.assertRaises(cut_run.BadControl):
                cut_run.apply_flag(self.d)
        # no flag and no environment variable turns it live: main has no --apply option and a dry run ignores the environment
        out = []
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                cut_run.main(["--state", self.d, "--apply"])
        with open(cut_run.__file__) as f:
            self.assertEqual(re.findall(r'add_argument\("(--[a-z-]*apply[a-z-]*)"', f.read()), [])
        env = {"APPLY": "1", "CUT_APPLY": "1", "BIFROST_CUT_APPLY": "1", "BIFROST_APPLY": "1"}
        with mock.patch.dict(os.environ, env):
            self.assertNotIn("--apply", cut_run.command(self.d, 1, version=None))


class CutFail(unittest.TestCase):
    run_cut = w9.Cut.run_cut

    def cut_of(self, reader):
        return self.run_cut(reader)

    def test_cutfail_cause_named(self):
        # (a) the base release commit is not in commit.list main since its date
        cl = dict(w9.Fake().t[("commit.list", "")], commits=[c for c in w9.Fake().t[("commit.list", "")]["commits"] if c["sha"] != w9.L])
        a = self.cut_of(w9.Fake({("commit.list", ""): cl}))
        self.assertIn("NOT CHECKED: the last release commit %s (v1.3.14) is not in commit.list main" % w9.L[:8], a)      # the words before the date/parent part are the same with or without row 2294 (first parent as the base)
        self.assertNotIn("would cut", a)
        self.assertIn("DAILY CUT (no cut)", a)
        # (b) the release commit is found, commits follow it, none of the newest 60 is green
        shas = [("%x" % (0x1000 + i)).ljust(40, "0") for i in range(61)]
        commits = [{"sha": s, "date": "2026-11-28T08:00:00Z"} for s in shas] + [{"sha": w9.L, "date": w9.SINCE}]
        cl61 = {"commits": commits, "count": 62, "rows_shown": 62, "complete": True, "truncated": False, "ref": "main"}
        only61 = w9.runs({shas[60]: w9.GREEN})          # only the 61st newest commit is green: the cap is 60, it is not used
        b = self.cut_of(w9.Fake({("commit.list", ""): cl61, ("run.list", ""): only61}))
        self.assertIn("NO GREEN COMMIT in the newest 60 commits before the cutoff: no cut", b)
        self.assertNotIn("would cut", b)
        self.assertNotIn("candidate", b)
        # the 60th newest commit green is used
        ok = self.cut_of(w9.Fake({("commit.list", ""): cl61, ("run.list", ""): w9.runs({shas[59]: w9.GREEN}),
                                  ("pr.list", ""): {"complete": True, "count": 0, "rows_shown": 0, "prs": []}}))
        self.assertNotIn("NO GREEN COMMIT", ok)
        self.assertIn("candidate %s" % shas[59][:8], ok)
        # (c) both cutfail texts start with the no-cut head
        for text in (a, b):
            self.assertTrue(text.startswith("DAILY CUT (no cut)"), text)


class DryCut(unittest.TestCase):
    setUp = g11.Runner.setUp
    slot_alert = g11.Runner.slot_alert
    go = g11.Runner.go

    def test_dry_cut_readback_clean(self):
        rc, run, alerts = self.go()
        self.assertEqual((rc, alerts), (0, []))
        argv = run.calls[0]
        self.assertIn("--no-send", argv)
        self.assertNotIn("--apply", argv)
        rec = os.path.join(self.state, "cut-dry", "2026-12-02-00.json")
        with open(rec) as f:
            r = json.load(f)
        self.assertEqual((r["clean"], r["exit"], r["state"], r["alert"]), (True, 0, "cut", "no"))
        self.assertFalse(os.path.exists(os.path.join(self.state, "cut.json")))        # no cut file, no branch, tag or send
        self.assertEqual(self.slot_sent, [])
        self.assertTrue(self.lines[0].startswith("CUT RUN dry:"))
        self.assertNotIn("; alert=yes", self.lines[0])


class ReleaseExec(rxbase.Base):
    def test_release_exec_no_send_file_does_nothing(self):
        self.assertFalse(os.path.exists(self.p("release-send.jsonl")))
        rc, out, rd, assets, w = self.run_tool(())
        self.assertEqual((rc, out), (0, ["release-exec: no send file, nothing to do"]))
        self.assertEqual(w.calls, [])


if __name__ == "__main__":
    unittest.main()
