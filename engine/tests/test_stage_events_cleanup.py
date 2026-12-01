"""Row 1879 AP10: the cut time (stage_events.cut_mark) and the cleanup of the three old state files 14 days after the cut (bifrost/stage_events_cleanup.py). Temp folders only."""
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
from bifrost import stage_events as se, stage_events_cleanup as cl  # noqa: E402

CUT = 1_800_000_000
DAY = 86400


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def put(self, name, text="x\n"):
        p = os.path.join(self.d, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        return p

    def old_files(self):
        for n in ("movements.jsonl", "prev.json", "snapshots/20261201-1000.json", "snapshots/20261201-1015.json", "stage_events_compare.json", "stage_events.mode"):
            self.put(n, "log\n" if n == "stage_events.mode" else "x\n")

    def cut(self, ts=CUT):
        self.put("stage_events_cut.json", json.dumps({"ts": ts}))


class TheCutMark(Base):
    def test_the_first_log_run_marks_and_later_runs_keep_the_first_time(self):
        self.assertEqual(se.cut_mark(self.d, "log", CUT + 0.9), "marked")
        self.assertEqual(se.cut_time(self.d), (CUT, None))
        self.assertEqual(se.cut_mark(self.d, "log", CUT + 5 * DAY), "kept")
        self.assertEqual(se.cut_time(self.d), (CUT, None))
        self.assertFalse(os.path.exists(os.path.join(self.d, "stage_events_cut.json.tmp")))

    def test_any_other_mode_removes_the_mark_because_the_flag_went_back(self):
        self.cut()
        self.assertEqual(se.cut_mark(self.d, "dual", CUT), "removed")
        self.assertEqual(se.cut_mark(self.d, "file", CUT), "none")
        self.assertEqual(se.cut_time(self.d)[0], None)
        self.assertEqual(se.cut_mark(self.d, "log", CUT), "marked")                # a new cut starts a new 14 days
        self.assertEqual(se.cut_time(self.d), (CUT, None))

    def test_it_never_raises_and_a_bad_file_is_not_a_time(self):
        self.assertTrue(se.cut_mark(os.path.join(self.d, "nope"), "log", CUT).startswith("FLAGGED"))
        self.assertTrue(se.cut_mark(self.d, "log", None).startswith("FLAGGED"))
        for text in ("junk", "{}", '{"ts": 0}', '{"ts": "5"}', '{"ts": true}', "[1]"):
            self.put("stage_events_cut.json", text)
            ts, why = se.cut_time(self.d)
            self.assertIsNone(ts, text)
            self.assertTrue(why, text)


class TheCleanup(Base):
    def test_before_14_days_nothing_goes_even_with_apply(self):
        self.old_files(); self.cut()
        for now in (CUT, CUT + 14 * DAY - 1):
            code, rep = cl.run(self.d, now, apply=True)
            self.assertEqual(code, 1, now)
            self.assertIn("REFUSED", rep["why"])
        self.assertTrue(all(os.path.exists(os.path.join(self.d, n)) for n in ("movements.jsonl", "prev.json", "snapshots/20261201-1000.json")))

    def test_after_14_days_dry_lists_and_apply_deletes_only_the_three_old_files(self):
        self.old_files(); self.cut()
        now = CUT + 14 * DAY
        code, rep = cl.run(self.d, now)
        self.assertEqual((code, rep["files"]), (0, ["movements.jsonl", "prev.json", "snapshots/20261201-1000.json", "snapshots/20261201-1015.json"]))
        self.assertTrue(os.path.exists(os.path.join(self.d, "prev.json")))
        code, rep = cl.run(self.d, now, apply=True)
        self.assertEqual((code, rep["why"]), (0, "done"))
        self.assertEqual(sorted(os.listdir(self.d)), ["stage_events.mode", "stage_events_compare.json", "stage_events_cut.json"])      # the compare, the mode and the cut file stay; snapshots/ went when empty
        self.assertEqual(cl.run(self.d, now, apply=True)[0], 0)                                                                        # nothing left: still fine

    def test_the_mode_must_say_log_and_the_cut_must_be_readable(self):
        self.old_files(); self.cut()
        for text in ("dual", "file", "", "LOG!"):
            self.put("stage_events.mode", text)
            self.assertEqual(cl.run(self.d, CUT + 30 * DAY, apply=True)[0], 1, text)
        os.remove(os.path.join(self.d, "stage_events.mode"))
        self.assertEqual(cl.run(self.d, CUT + 30 * DAY, apply=True)[0], 1)                  # no mode file = dual
        self.put("stage_events.mode", "log\n")
        os.remove(os.path.join(self.d, "stage_events_cut.json"))
        code, rep = cl.run(self.d, CUT + 30 * DAY, apply=True)
        self.assertEqual(code, 2)
        self.assertTrue(rep["why"].startswith("NOT CHECKED"))
        self.assertEqual(cl.run(self.d, None, apply=True)[0], 2)
        self.assertTrue(os.path.exists(os.path.join(self.d, "movements.jsonl")))

    def test_a_link_or_a_folder_is_left_alone(self):
        self.old_files(); self.cut()
        os.remove(os.path.join(self.d, "prev.json"))
        os.symlink(os.path.join(self.d, "stage_events_compare.json"), os.path.join(self.d, "prev.json"))
        os.makedirs(os.path.join(self.d, "snapshots", "sub"))
        code, rep = cl.run(self.d, CUT + 14 * DAY, apply=True)
        self.assertEqual(code, 0)
        self.assertTrue(os.path.islink(os.path.join(self.d, "prev.json")))
        self.assertTrue(os.path.isdir(os.path.join(self.d, "snapshots", "sub")))
        self.assertTrue(os.path.exists(os.path.join(self.d, "stage_events_compare.json")))

    def test_the_cli(self):
        self.old_files(); self.cut()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cl.main([], now=CUT), 2)
            self.assertEqual(cl.main(["--state", self.d], now=CUT), 2)
            self.assertEqual(cl.main(["--state", self.d, "--dry", "--apply"], now=CUT), 2)
            self.assertEqual(cl.main(["--state", self.d, "--apply"], now=CUT + DAY), 1)
            self.assertEqual(cl.main(["--state", self.d, "--dry"], now=CUT + 20 * DAY), 0)
            self.assertEqual(cl.main(["--state", self.d, "--apply"], now=CUT + 20 * DAY), 0)
        self.assertFalse(os.path.exists(os.path.join(self.d, "movements.jsonl")))
        self.assertIn('"why": "done"', out.getvalue())


if __name__ == "__main__":
    unittest.main()
