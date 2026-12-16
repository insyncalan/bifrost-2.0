"""Row 2342: tools/build_progress_tick.py `--kv --apply` needs 3 clean dry runs in its run log (the rule of exit_tick_run.clean_dry_runs and its 30 minutes, one copy),
and every run with --runlog appends one json line {ts, mode, rc} and prints one `build_progress <ticket> step=<step>` line per stage 2 row.
Premise correction (ticket 2342, Romanoff PM 15-12): the apply path already exists (rows 2314 and 2328); the gap is the gate, the run log line and the per-row line.
Fakes only: no live KV, no GitHub, no Dum-E, no crontab. AP6 (the live cron flip) is Jarvis's paste after the merge, not a test."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_progress_tick  # noqa: E402
import exit_tick_run  # noqa: E402

NAMED = ["tests/t.py::A", "tests/t.py::B", "tests/t.py::C"]
ROWS = {"10": {"stage": 2, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}, "30": {"stage": 1, "stage_numbering": 2}}
SINCE = 1_700_000_000
NOW = 1_700_050_000
REFUSED_GATE = "REFUSED: --kv --apply needs 3 clean dry runs"


class FakeKV:
    moves = []

    def get(self, t):
        return {"stage": 2, "stage_numbering": 2}, 1

    def move(self, ticket, step, by, reason, **kw):
        FakeKV.moves.append(ticket)
        return {}

    def close(self):
        pass


def entry():
    return {"named": NAMED, "results": {NAMED[0]: "pass"}, "hour": 5, "history": [1], "since": SINCE}


def stamp(minutes_ago=0):
    return datetime.datetime.fromtimestamp(NOW - 60 * minutes_ago, exit_tick_run.DUBAI).strftime(exit_tick_run.TS_FORMAT)


class Gate(unittest.TestCase):
    def setUp(self):
        _p1 = mock.patch.object(build_progress_tick, "fetch_branch", lambda b: 0)      # row 2363: no Dum-E and no mirror in these tests; the fetch answers 0 and the mirror holds row-<t>
        _p2 = mock.patch.object(build_progress_tick, "branch_in_mirror", lambda b, mirror=None: True)
        _p1.start(), _p2.start()
        self.addCleanup(_p1.stop), self.addCleanup(_p2.stop)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.switch = os.path.join(self.dir, "stop.switch")
        with open(self.switch, "w") as f:
            f.write("on\n")
        self.results = os.path.join(self.dir, "results.json")
        with open(self.results, "w") as f:
            json.dump({"10": entry(), "20": entry(), "30": entry()}, f)
        self.runlog = os.path.join(self.dir, "run.jsonl")
        FakeKV.moves, self.lines, self.bundles = [], [], []

    def seed(self, lines):
        with open(self.runlog, "w") as f:
            f.write("".join(json.dumps(x) + "\n" for x in lines))

    def dry(self, minutes_ago=0, rc=0):
        return {"ts": stamp(minutes_ago), "mode": "dry", "rc": rc}

    def run_main(self, extra, rows=ROWS):
        def runner(argv):
            self.bundles.append(argv)
            return 0
        argv = ["--results", self.results, "--kv", "--runlog", self.runlog, "--bundle-dir", os.path.join(self.dir, "state")] + extra
        return build_progress_tick.main(argv, reader=lambda: (rows, []), out=self.lines.append, clock=lambda: NOW, runner=runner, kv_open=FakeKV)

    def log(self):
        with open(self.runlog) as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_apply_without_3_clean_dry_runs_is_refused(self):
        sw = ["--apply", "--switch", self.switch]
        cases = {
            "two dry lines": [self.dry(), self.dry()],
            "one line failed": [self.dry(), self.dry(rc=2), self.dry()],
            "one line older than 30 minutes": [self.dry(31), self.dry(), self.dry()],
            "an apply line in the 3": [self.dry(), self.dry(), {"ts": stamp(), "mode": "apply", "rc": 2}],
            "empty log": [],
        }
        for name, seeded in cases.items():
            with self.subTest(name):
                self.seed(seeded)
                self.lines.clear()
                self.assertEqual(self.run_main(sw), 2, self.lines)
                self.assertTrue(any(x.startswith(REFUSED_GATE) for x in self.lines), self.lines)
                self.assertEqual((FakeKV.moves, self.bundles), ([], []))
        self.lines.clear()
        os.unlink(self.runlog)      # a missing log is NOT CHECKED: refused
        self.assertEqual((self.run_main(sw), FakeKV.moves, self.bundles), (2, [], []), self.lines)
        self.lines.clear()
        argv = ["--results", self.results, "--kv", "--bundle-dir", os.path.join(self.dir, "state"), "--apply", "--switch", self.switch]      # no --runlog at all
        rc = build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=lambda a: 0, kv_open=FakeKV)
        self.assertEqual((rc, FakeKV.moves), (2, []), self.lines)
        self.assertTrue(any(x.startswith("REFUSED: --kv --apply needs --runlog") for x in self.lines), self.lines)

    def test_apply_after_3_clean_dry_runs_takes_the_existing_path(self):
        self.seed([self.dry(20), self.dry(10), self.dry(1)])
        rc = self.run_main(["--apply", "--switch", self.switch])
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(FakeKV.moves, ["10", "20"])      # 1 BUILD_STOPPED write per stop row, row 30 (stage 1) not
        self.assertIn("written: ticket 10 BUILD_STOPPED hour 5", self.lines)
        self.lines.clear()
        self.assertEqual(self.run_main(["--apply", "--switch", self.switch]), 0, self.lines)      # a rerun: a good apply keeps the gate open, the once-record writes nothing new
        self.assertEqual(FakeKV.moves, ["10", "20"])

    def test_apply_without_the_switch_file_is_still_refused(self):
        self.seed([self.dry(), self.dry(), self.dry()])
        for extra in (["--apply"], ["--apply", "--switch", os.path.join(self.dir, "missing")]):
            self.lines.clear()
            self.assertEqual(self.run_main(extra), 2, self.lines)
            self.assertTrue(any(x.startswith("REFUSED: --apply needs the stop switch file") for x in self.lines), self.lines)
            self.assertEqual((FakeKV.moves, self.bundles), ([], []))

    def test_every_run_logs_one_line_and_one_line_per_stage_2_row(self):
        self.assertEqual(self.run_main([]), 0, self.lines)      # dry
        self.assertEqual(self.log(), [{"ts": stamp(), "mode": "dry", "rc": 0}])
        self.assertEqual([x for x in self.lines if x.startswith("build_progress ")], ["build_progress 10 step=stop", "build_progress 20 step=stop"])
        self.assertEqual(self.run_main([]), 0)
        self.assertEqual(self.run_main([]), 0)
        self.lines.clear()
        self.assertEqual(self.run_main(["--apply", "--switch", self.switch]), 0, self.lines)      # apply after 3 dry runs of this tool itself
        self.assertEqual(self.log()[-1], {"ts": stamp(), "mode": "apply", "rc": 0})
        self.assertEqual(len(self.log()), 4)      # 1 json line per run
        self.assertEqual([x for x in self.lines if x.startswith("build_progress ")], ["build_progress 10 step=stop", "build_progress 20 step=stop"])
        self.lines.clear()
        with open(self.results, "w") as f:
            json.dump({"10": entry()}, f)      # no entry for ticket 20: NOT CHECKED, still one line, rc 0 in the log (row 2365: ticket 10 was checked)
        self.assertEqual(self.run_main([]), 0)
        self.assertIn("build_progress 20 step=NOT CHECKED", self.lines)
        self.assertEqual(self.log()[-1], {"ts": stamp(), "mode": "dry", "rc": 0})
        with open(self.results, "w") as f:
            json.dump({}, f)      # row 2365: no entry for any ticket = nothing checkable, rc 2 in the log
        self.assertEqual(self.run_main([]), 2)
        self.assertEqual(self.log()[-1], {"ts": stamp(), "mode": "dry", "rc": 2})

    def test_a_row_not_at_stage_2_is_not_written(self):
        self.seed([self.dry(), self.dry(), self.dry()])
        rows = {"30": {"stage": 1, "stage_numbering": 2}, "40": {"stage": 3, "stage_numbering": 2}}
        self.assertEqual(self.run_main(["--apply", "--switch", self.switch], rows=rows), 0, self.lines)
        self.assertEqual((FakeKV.moves, self.bundles), ([], []))
        self.assertFalse(any(x.startswith("build_progress ") for x in self.lines), self.lines)      # no stage 2 row, no step line
        self.assertFalse(any("BUILD_STOPPED" in x for x in self.lines), self.lines)


if __name__ == "__main__":
    unittest.main()
