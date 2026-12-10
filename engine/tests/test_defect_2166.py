"""Defect 2166: tools/sweep_tick.py skips the plan issues closed by hand. The state dir's closed-by-hand.jsonl (one JSON object per line, the feed's list) is read; a ticket in it gets no rung and one line naming the file. closed_by_hand on a row counts only when it is exactly True; any other non-empty value is NOT CHECKED with a line and the ticket is swept. A missing or unreadable file is NOT CHECKED and skips nothing."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from tests.test_g11_sweep_tick import Stub, row, read, good, NOW, H  # noqa: E402

FILE = "closed-by-hand.jsonl"
CLOCK = {"BUILD_ENTRY_CHECKED": NOW - 2 * H}


def events_for(*tickets):
    return {t: [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}] for t in tickets}


class Closed(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        self.addCleanup(self.td.cleanup)
        self.lines = []

    def write_file(self, *objs):
        with open(os.path.join(self.sd, FILE), "w") as f:
            for o in objs:
                f.write(json.dumps(o) + "\n")

    def go(self, rows, tickets):
        kv = Stub(rows)
        rc = sweep_tick.main(["--state-dir", self.sd], opener=lambda by: kv, out=self.lines.append, now=NOW, env={}, gather=read, verify=good, events=events_for(*tickets))
        return rc

    def test_a_closed_by_hand_ticket_is_skipped_with_a_line(self):
        self.write_file({"ticket": 1, "actor": "x", "time": "t", "event_id": "e", "seen_ts": 1})
        rc = self.go({"1": row(2)}, ["1"])
        self.assertEqual(rc, 0)
        self.assertEqual([x for x in self.lines if x.startswith("sweep skipped")], ["sweep skipped 1: closed by hand (%s)" % FILE])
        self.assertFalse([x for x in self.lines if x.startswith("sweep 1 ")])
        self.assertEqual(self.lines[-1], "sweep tick visits=0 waiting=0 pass=0 fail=0 not_checked=0 would_write=0 shadow=True")

    def test_closed_by_hand_must_be_exactly_true(self):
        self.write_file()
        rows = {"1": row(2, closed_by_hand=False), "2": row(2, closed_by_hand=0), "3": row(2, closed_by_hand="no"), "4": row(2, closed_by_hand=True)}
        rc = self.go(rows, ["1", "2", "3", "4"])
        self.assertEqual(rc, 2)
        nc = [x for x in self.lines if x.startswith("NOT CHECKED") and "closed_by_hand" in x]
        self.assertEqual(len(nc), 3)
        for t, ty in (("1", "bool"), ("2", "int"), ("3", "str")):
            self.assertIn("NOT CHECKED: ticket %s: closed_by_hand is not exactly True (%s), the ticket is swept" % (t, ty), nc)
        for t in ("1", "2", "3"):      # swept, with its own line
            self.assertIn("sweep %s stage 2 hour 2 rung build_progress pass" % t, self.lines)
        self.assertFalse([x for x in self.lines if x.startswith("sweep 4 ")])
        self.assertIn("sweep skipped 4: closed by hand (row field closed_by_hand)", self.lines)
        self.assertTrue(self.lines[-1].startswith("sweep tick visits=3 "))

    def test_a_missing_closed_by_hand_file_skips_nothing(self):
        rc = self.go({"1": row(2)}, ["1"])
        self.assertEqual(rc, 2)
        nc = [x for x in self.lines if FILE in x and x.startswith("NOT CHECKED")]
        self.assertEqual(nc, ["NOT CHECKED: %s: missing, nothing is skipped from it" % FILE])
        self.assertIn("sweep 1 stage 2 hour 2 rung build_progress pass", self.lines)
        self.assertFalse([x for x in self.lines if x.startswith("sweep skipped")])
        self.assertTrue(self.lines[-1].startswith("sweep tick visits=1 "))

    def test_an_unreadable_closed_by_hand_file_skips_nothing(self):
        os.mkdir(os.path.join(self.sd, FILE))      # not a regular file
        rc = self.go({"1": row(2)}, ["1"])
        self.assertEqual(rc, 2)
        self.assertEqual([x for x in self.lines if FILE in x and x.startswith("NOT CHECKED")], ["NOT CHECKED: %s: not a regular file, nothing is skipped from it" % FILE])
        self.assertIn("sweep 1 stage 2 hour 2 rung build_progress pass", self.lines)

    def test_an_open_ticket_is_still_swept(self):
        self.write_file({"ticket": "9"})
        rc = self.go({"1": row(2), "9": row(2)}, ["1", "9"])
        self.assertEqual(rc, 0)
        self.assertEqual([x for x in self.lines if x.startswith("sweep 1 ")], ["sweep 1 stage 2 hour 2 rung build_progress pass"])
        self.assertEqual([x for x in self.lines if x.startswith("sweep skipped")], ["sweep skipped 9: closed by hand (%s)" % FILE])
        self.assertEqual(self.lines[-1], "sweep tick visits=1 waiting=0 pass=1 fail=0 not_checked=0 would_write=2 shadow=True")

    def test_only_whole_ticket_numbers_count(self):
        self.write_file({"ticket": "12.5"}, {"ticket": "012"}, {"ticket": "\u0661\u0662"}, {"ticket": 0}, {"ticket": -3}, {"ticket": True}, {"ticket": " 7 "}, {"ticket": 8})
        rows = {t: row(2) for t in ("12", "7", "8")}
        rc = self.go(rows, list(rows))
        self.assertEqual(rc, 2)
        self.assertEqual([x for x in self.lines if x.startswith("sweep skipped")], ["sweep skipped 7: closed by hand (%s)" % FILE, "sweep skipped 8: closed by hand (%s)" % FILE])
        self.assertIn("sweep 12 stage 2 hour 2 rung build_progress pass", self.lines)
        self.assertIn("NOT CHECKED: %s: 6 lines are not a json object with a ticket and were skipped" % FILE, self.lines)

    def test_the_run_leaves_the_file_unchanged_and_never_makes_it(self):
        self.write_file({"ticket": 1}, {"ticket": "2"})
        path = os.path.join(self.sd, FILE)
        before, st = Path(path).read_bytes(), os.stat(path)
        self.go({"1": row(2)}, ["1"])
        after = os.stat(path)
        self.assertEqual((Path(path).read_bytes(), after.st_size, after.st_mtime_ns), (before, st.st_size, st.st_mtime_ns))
        os.remove(path)
        self.assertEqual(self.go({"1": row(2)}, ["1"]), 2)
        self.assertFalse(os.path.exists(path))

    def test_the_heartbeat_file_map_does_not_count_the_sweep_as_a_writer(self):
        from bifrost import heartbeat
        w = heartbeat.writes()
        self.assertNotIn(FILE, w["sweep_tick"])
        self.assertIn(FILE, w["feed_events"])
        self.assertEqual([c for c in __import__("tests.test_g11_heartbeat_schedules", fromlist=["x"]).clashes(heartbeat.JOBS, w) if c[0] == FILE], [])

    def test_the_fix_touches_only_sweep_tick_closed(self):
        env = dict(os.environ, GIT_CONFIG_COUNT="0")
        r = subprocess.run(["git", "diff", "--name-only", "origin/main"], cwd=ROOT, env=env, capture_output=True, text=True)
        have = r.returncode == 0      # no origin/main ref (CI checkout): nothing to compare
        names = [n for n in r.stdout.split() if not n.startswith("engine/tests/") and not n.startswith("engine/xstate/node_modules")] if have else []
        self.assertTrue(set(names) <= {"tools/sweep_tick.py", "engine/bifrost/sweep_readers.py", "engine/bifrost/sweep_runner.py", "engine/rules/sweep.json", "docs/sweep-tick-install.md", "docs/bifrost-go-live.md", "docs/build-progress-install.md", "docs/drift-install.md", "docs/event-writers-tick-install.md", "docs/merge-tick-install.md", "docs/qa-tick-install.md", "engine/bifrost/heartbeat.py", "tools/board_tick.py", "tools/build_progress_tick.py", "tools/event_writers_tick.py", "tools/exit_tick_run.py", "tools/merge_tick_run.py", "tools/qa_tick_run.py", "tools/sweep_events.py", "engine/bifrost/release_driver.py", "tools/exit_facts_run.py", "tools/sweep_comments.py", "docs/owner-switch-table.md", "tools/honesty_check.py", "docs/backlog-ready-install.md", "tools/backlog_ready_tick.py"}, names)      # row 2190: the files its ticket lists


if __name__ == "__main__":
    unittest.main()
