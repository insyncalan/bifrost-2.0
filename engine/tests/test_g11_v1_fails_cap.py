"""Row 2314 (G11 V1 recount FAILs 1, 4, 9; parts 1 and 2): the merge tick every 5 minutes (heartbeat JOBS and the install doc agree) and
tools/build_progress_tick.py --kv --apply --switch FILE writing BUILD_STOPPED to the KV through the existing guarded path (back_move.run_kv).
Fakes only: no live KV, no GitHub, no Dum-E, no crontab. Part 3 (the publish op of release_exec) is NOT built here: Dum-E has no publish op (row 2314 open question 1)."""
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
import merge_tick_run  # noqa: E402
from bifrost import heartbeat  # noqa: E402

DOC = os.path.join(ROOT, "docs", "merge-tick-install.md")
NAMED = ["tests/t.py::A", "tests/t.py::B", "tests/t.py::C"]
ROWS = {"10": {"stage": 2, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}, "30": {"stage": 1, "stage_numbering": 2}}
SINCE = 1_700_000_000
NOW = 1_700_050_000


class FakeKV:
    """get() answers a stage 2 row; move() records each write (what Dum-E would be asked to do)."""
    moves = []

    def get(self, t):
        return {"stage": 2, "stage_numbering": 2}, 1

    def move(self, ticket, step, by, reason, **kw):
        FakeKV.moves.append((ticket, step, kw.get("fields")))
        return {}

    def close(self):
        pass


def entry(hour=5):
    return {"named": NAMED, "results": {t: "pass" for t in NAMED[:1]}, "hour": hour, "history": [1], "since": SINCE}


class MergeTick(unittest.TestCase):
    def test_merge_tick_run_every_5_minutes(self):
        job = heartbeat.JOBS["merge_tick_run"]
        self.assertEqual((job["interval"], job["at"], job["schedule"]), (300, "2-57/5 *", "every 5 minutes"))

    def test_the_merge_tick_install_doc_matches_jobs(self):
        lines = []
        rc = merge_tick_run.main(["--print-cron", "--repo", "OWNER/NAME", "--state-dir", "STATE", "--checkout", "CHECKOUT", "--logs-dir", "LOGS"], out=lines.append)
        self.assertEqual(rc, 0)
        cron = lines[1]
        with open(DOC) as f:
            doc = [ln.strip() for ln in f if ln.strip().startswith(("2-57/5 ", "7 *")) and "flock" in ln]
        self.assertEqual(doc, [cron])
        self.assertTrue(cron.startswith("2-57/5 * * * * flock"), cron)
        self.assertEqual(cron.split()[:5], (heartbeat.JOBS["merge_tick_run"]["at"] + " * * *").split())


class BuildStoppedKv(unittest.TestCase):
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
        import json
        with open(self.results, "w") as f:
            json.dump({"10": entry(), "20": entry()}, f)
        FakeKV.moves = []
        self.lines = []
        import datetime, json, exit_tick_run      # row 2342: --kv --apply needs a run log with 3 clean dry lines
        self.runlog = os.path.join(self.dir, "run.jsonl")
        ts = datetime.datetime.fromtimestamp(NOW, exit_tick_run.DUBAI).strftime(exit_tick_run.TS_FORMAT)
        with open(self.runlog, "w") as f:
            f.write("".join(json.dumps({"ts": ts, "mode": "dry", "rc": 0}) + "\n" for _ in range(3)))

    def run_main(self, extra):
        argv = ["--results", self.results, "--kv", "--runlog", self.runlog, "--bundle-dir", os.path.join(self.dir, "state")] + extra
        return build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=lambda a: 0, kv_open=FakeKV)

    def test_build_progress_kv_apply_writes_build_stopped_with_switch(self):
        rc = self.run_main(["--apply", "--switch", self.switch])
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual([m[0] for m in FakeKV.moves], ["10", "20"])      # 1 write per stopped row
        self.assertEqual([m[2] for m in FakeKV.moves], [{"back_move_key": "10:2>1:10:BUILD_STOPPED:%d" % SINCE}, {"back_move_key": "20:2>1:20:BUILD_STOPPED:%d" % SINCE}])
        self.assertIn("written: ticket 10 BUILD_STOPPED hour 5", self.lines)
        self.lines.clear()
        self.assertEqual(self.run_main(["--apply", "--switch", self.switch]), 0, self.lines)      # a rerun: the once-record is there, nothing new
        self.assertEqual(len(FakeKV.moves), 2)

    def test_build_progress_kv_apply_without_switch_refused(self):
        rc = self.run_main(["--apply"])
        self.assertEqual(rc, 2)
        self.assertEqual(FakeKV.moves, [])
        self.assertTrue(any(l.startswith("REFUSED: --apply needs the stop switch file") for l in self.lines), self.lines)
        self.lines.clear()
        rc = self.run_main(["--apply", "--switch", os.path.join(self.dir, "missing")])
        self.assertEqual((rc, FakeKV.moves), (2, []))
        self.lines.clear()
        rc = self.run_main([])      # --kv alone is dry: nothing written
        self.assertEqual(FakeKV.moves, [])
        self.assertTrue(any(l.startswith("would write: ticket 10") for l in self.lines), self.lines)


if __name__ == "__main__":
    unittest.main()
