"""Row 2184: tools/ready_tick_run.py and tools/queue_tick_run.py. Runners, clocks and state folders are injected stubs; nothing real is started, no KV, no GitHub."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import queue_tick_run  # noqa: E402
import ready_tick_run  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 7, 12, 0, tzinfo=DUBAI)
SUMMARY = "ready_fix_tick dry-run fix=on jobs=1 moves=0 fixes=0 writes=0 held=0 not_checked=0 kv_not_checked=0"
BAD_SUMMARY = "NOT CHECKED: x"
TICK_LAST = "queue tick labelled=0 would=1 not_ready=0 not_checked=0 refused=0"
APPLY = ["--apply", "--requester", "jarvis"]


class Ready(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.out = []
        self.calls = []

    def runner(self, cmd):
        self.calls.append(list(cmd))
        return 0, SUMMARY

    def go(self, args):
        return ready_tick_run.main(["--state-dir", self.sd] + args, runner=self.runner, now=lambda: NOW, out=self.out.append)

    def seed(self, entries):
        Path(self.sd, "ready-tick-runs.jsonl").write_text("".join(json.dumps(e) + "\n" for e in entries))

    def line(self, minutes_ago=1, **kw):
        e = {"ts": (NOW - datetime.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M"), "mode": "dry", "rc": 0, "summary": SUMMARY}
        e.update(kw)
        return e

    def test_apply_moves_a_ticket_or_refuses_before_any_work(self):
        self.seed([self.line()] * 3)
        # nothing in the run's config: refused, NOT CHECKED, the missing flags named, nothing run, no lock taken
        rc = self.go(APPLY)
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.exists(os.path.join(self.sd, "ready-tick.lock")))
        self.assertTrue(self.out[0].startswith("NOT CHECKED"), self.out)
        for name in ("--status-field", "--board-json", "--options"):
            self.assertIn(name, self.out[0])
        # the status field given, the two files still missing: both files named, the field not
        self.out.clear()
        rc = self.go(APPLY + ["--status-field", "7"])
        self.assertEqual(rc, 2)
        self.assertEqual(self.calls, [])
        self.assertNotIn("--status-field", self.out[0])
        self.assertIn("--board-json", self.out[0])
        self.assertIn("--options", self.out[0])
        # all three held by the run's config: the one command carries them
        Path(self.sd, "items.json").write_text("[]")
        Path(self.sd, "board-options.json").write_text("{}")
        self.out.clear()
        rc = self.go(APPLY + ["--status-field", "7"])
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(len(self.calls), 1)
        c = self.calls[0]
        self.assertEqual(c[c.index("--status-field") + 1], "7")
        self.assertEqual(c[c.index("--board-json") + 1], os.path.join(self.sd, "items.json"))
        self.assertEqual(c[c.index("--options") + 1], os.path.join(self.sd, "board-options.json"))

    def test_summary_must_start_with_the_tick_name_and_every_not_checked_count_be_zero(self):
        for summary in ("NOT CHECKED: x not_checked=0", "ready_fix_tick a not_checked=1 not_checked=0", "ready_fix_tick a not_checked=2", "ready_fix_tick dry-run fix=on jobs=1 moves=0"):      # the last one has no not_checked= at all: not clean
            self.seed([self.line(summary=summary)] * 3)
            self.out.clear()
            self.assertEqual(self.go(APPLY + ["--status-field", "7"]), 2, summary)
            self.assertTrue(self.out[0].startswith("REFUSED"), self.out)

    def test_a_stale_or_unclean_dry_line_keeps_apply_locked(self):
        cases = {
            "2019 ts": [self.line(ts="2019-01-01 00:00")] * 3,
            "no ts": [{k: v for k, v in self.line().items() if k != "ts"}] * 3,
            "NOT CHECKED summary": [self.line(summary=BAD_SUMMARY)] * 3,
            "no summary": [{k: v for k, v in self.line().items() if k != "summary"}] * 3,
            "31 minutes old": [self.line(31)] * 3,
            "one stale of three": [self.line(), self.line(), self.line(ts="2019-01-01 00:00")],
            "future ts": [self.line(-10)] * 3,
        }
        for name, entries in cases.items():
            self.out.clear()
            self.calls.clear()      # row 2346: each case counts its own dry run
            self.seed(entries)
            rc = self.go(APPLY)
            self.assertEqual(rc, 2, name)
            self.assertEqual(len(self.calls), 1, name)      # row 2346: a refused apply runs the DRY command once (it was: nothing run)
            self.assertNotIn("--apply", self.calls[0], name)
            self.assertTrue(self.out[0].startswith("REFUSED: --apply needs 3 clean dry runs"), (name, self.out))

    def test_fresh_clean_dry_lines_still_unlock_apply_2184(self):
        Path(self.sd, "items.json").write_text("[]")
        Path(self.sd, "board-options.json").write_text("{}")
        self.seed([self.line(25), self.line(10), self.line(0)])
        rc = self.go(APPLY + ["--status-field", "7"])
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("--apply", self.calls[0])


class Queue(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        Path(self.sd, "queue").mkdir()
        self.out = []
        self.argvs = []

    def go(self, rc, text, extra=()):
        def run(argv, timeout):
            self.argvs.append(list(argv))
            return rc, text
        return queue_tick_run.main(["--state-dir", self.sd] + list(extra), run=run, clock=lambda: NOW, out=self.out.append)

    def test_queue_tick_run_maps_rc_to_0_1_2(self):
        for rc, text in ((0, TICK_LAST), (1, "queue tick refused=1")):
            self.out.clear()
            self.assertEqual(self.go(rc, text), rc)
        # unknown rc, empty output with rc 0, a NOT CHECKED text with rc 0: rc 2 and a NOT CHECKED line
        for name, rc, text in (("rc 5", 5, TICK_LAST), ("rc -9", -9, ""), ("empty", 0, ""), ("blank", 0, "\n  \n"),
                               ("NOT CHECKED kv", 0, "NOT CHECKED: kv down\n" + TICK_LAST)):
            self.out.clear()
            self.assertEqual(self.go(rc, text), 2, name)
            self.assertTrue(any(x.startswith("NOT CHECKED") for x in self.out), (name, self.out))
            self.assertRegex(self.out[-1], r"exit=2 mode=dry not run$", name)

    def test_repo_must_be_known_and_check_name_follows(self):
        self.assertEqual(self.go(0, TICK_LAST), 0)
        a = self.argvs[-1]
        self.assertEqual((a[a.index("--repo") + 1], a[a.index("--check-name") + 1]), ("insyncalan/bifrost-2.0", "engine"))
        self.assertEqual(self.go(0, TICK_LAST, ["--repo", "code"]), 0)
        a = self.argvs[-1]
        self.assertEqual((a[a.index("--repo") + 1], a[a.index("--check-name") + 1]), ("code", "Tests passed"))
        n = len(self.argvs)
        self.out.clear()
        self.assertEqual(self.go(0, TICK_LAST, ["--repo", "someone/else"]), 2)
        self.assertEqual(len(self.argvs), n)
        self.assertTrue(any("REFUSED" in x and "--repo" in x for x in self.out), self.out)


if __name__ == "__main__":
    unittest.main()
