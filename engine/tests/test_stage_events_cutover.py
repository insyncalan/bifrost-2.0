"""Row 1879 AP8: the cutover run record (bifrost/stage_events_cutover.py). Temp folders only."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import stage_events as se, stage_events_cutover as co  # noqa: E402

NOW = 1_800_000_000


class Base(unittest.TestCase):
    def setUp(self):
        self.st = tempfile.mkdtemp()
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.st, True)
        self.addCleanup(shutil.rmtree, self.out, True)
        self.log = os.path.join(self.st, "feed.out")

    def put(self, d, name, text):
        with open(os.path.join(d, name), "w") as f:
            f.write(text)

    def clean(self):
        self.put(self.st, "stage_events.mode", "log\n")
        self.put(self.st, "stage_events_cut.json", json.dumps({"ts": NOW - 5}))
        self.put(self.out, "feed.json", json.dumps({"rows": 3, "not_checked": ["other"]}))
        os.utime(os.path.join(self.out, "feed.json"), (NOW, NOW))
        self.put(self.st, "feed.out", "12:00 rows 3 moves 0 default 2.0\n")

    def go(self, exit_=0, since=NOW - 10, apply=True):
        return co.run(self.st, self.out, exit_, self.log, since, NOW + 1, apply=apply)


class TheCleanRun(Base):
    def test_a_clean_log_run_is_recorded_once(self):
        self.clean()
        code, rep = self.go()
        self.assertEqual(code, 0, rep)
        rec = json.load(open(os.path.join(self.st, co.RECORD)))
        self.assertEqual((rec["ts"], rec["feed_exit"]), (NOW + 1, 0))
        self.assertTrue(all(rec["checks"].values()))

    def test_dry_writes_nothing(self):
        self.clean()
        code, rep = self.go(apply=False)
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(self.st, co.RECORD)))


class TheNotCleanRun(Base):
    def refused(self, why):
        code, rep = self.go()
        self.assertEqual(code, 1, rep)
        self.assertIn("not clean: " + why, rep["why"])
        self.assertFalse(os.path.exists(os.path.join(self.st, co.RECORD)))

    def test_mode_not_log(self):
        self.clean(); self.put(self.st, "stage_events.mode", "dual\n"); self.refused("mode_is_log")

    def test_feed_exit_not_0(self):
        self.clean()
        code, rep = self.go(exit_=1)
        self.assertEqual(code, 1)
        self.assertIn("not clean: feed_exit_0", rep["why"])

    def test_stale_feed_json(self):
        self.clean(); os.utime(os.path.join(self.out, "feed.json"), (NOW - 100, NOW - 100)); self.refused("feed_json_fresh")

    def test_stage_moves_not_checked_in_feed_json(self):
        self.clean(); self.put(self.out, "feed.json", json.dumps({"not_checked": [se.NC]})); os.utime(os.path.join(self.out, "feed.json"), (NOW, NOW)); self.refused("feed_json_no_stage_nc")

    def test_log_mode_refused_line_means_the_feed_stayed_dual(self):
        self.clean(); self.put(self.out, "feed.json", json.dumps({"not_checked": ["log mode refused, the cut rule is not met: x"]})); os.utime(os.path.join(self.out, "feed.json"), (NOW, NOW)); self.refused("feed_json_no_stage_nc")

    def test_an_error_line_in_the_feed_log(self):
        self.clean(); self.put(self.st, "feed.out", "Traceback (most recent call last)\n"); self.refused("log_no_error_line")

    def test_no_cut_file(self):
        self.clean(); os.remove(os.path.join(self.st, "stage_events_cut.json")); self.refused("cut_marked")


class TheNotChecked(Base):
    def test_unreadable_feed_json_is_not_checked_never_clean(self):
        self.clean(); os.remove(os.path.join(self.out, "feed.json"))
        self.assertEqual(self.go()[0], 2)

    def test_missing_log_file_is_not_checked(self):
        self.clean(); os.remove(self.log)
        self.assertEqual(self.go()[0], 2)

    def test_bad_since(self):
        self.clean()
        self.assertEqual(self.go(since=float("nan"))[0], 2)

    def test_usage(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(co.main(["--state", self.st]), 2)

    def test_main_prints_json_and_exit_0_when_clean(self):
        self.clean()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            c = co.main(["--state", self.st, "--out", self.out, "--feed-exit", "0", "--feed-log", self.log, "--since", str(NOW - 10), "--dry"], now=NOW + 1)
        self.assertEqual(c, 0)
        self.assertEqual(json.loads(buf.getvalue())["checks"]["mode_is_log"], True)


if __name__ == "__main__":
    unittest.main()
