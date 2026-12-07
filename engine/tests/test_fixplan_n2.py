"""Fix plan N2 (=C1) slice 1: tools/headless_watch.py, a READ-ONLY monitor of dry-age, silent, exit-2 and stage-age over the run logs of the headless jobs.
Log line = the real qa_tick_run line {ts "YYYY-MM-DD HH:MM" Dubai, job, mode dry|apply|live|stopped, rc} plus optional waiting (int, as in the sweep_tick summary) and stage (str).
Nothing real: tmp dirs, a recorded sender list, an injected clock."""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import headless_watch as hw  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 7, 9, 0, tzinfo=DUBAI)
MAN = {"jobs": {"qa_tick": {"expect_mode": "live", "dry_max_min": 60, "silent_max_min": 90, "stage_max_min": 240}}}


def ts(minutes_ago):
    return (NOW - datetime.timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M")


def line(minutes_ago, mode="live", rc=0, **kw):
    d = {"ts": ts(minutes_ago), "job": "qa_tick", "mode": mode, "rc": rc}
    d.update(kw)
    return json.dumps(d)


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        self.man = self.write("man.json", json.dumps(MAN))

    def write(self, name, text, raw=False):
        p = os.path.join(self.d, name)
        with open(p, "wb" if raw else "w") as f:
            f.write(text)
        return p

    def run_main(self, log, man=None, extra=()):
        sent, out = [], io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hw.main(["--log", log, "--manifest", man or self.man] + list(extra), now=NOW, sender=sent.append)
        return rc, sent, out.getvalue()


class Accept(Base):
    def test_dry_with_waiting_61_min_one_send(self):
        log = self.write("l.jsonl", "\n".join(line(m, "dry", waiting=1) for m in (61, 31, 1)) + "\n")
        rc, sent, out = self.run_main(log)
        self.assertEqual(rc, 1)
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["job"], "qa_tick")
        self.assertIn("dry", sent[0]["text"])

    def test_dry_59_min_no_send(self):
        log = self.write("l.jsonl", "\n".join(line(m, "dry", waiting=1) for m in (59, 1)) + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_dry_zero_waiting_no_send(self):
        log = self.write("l.jsonl", "\n".join(line(m, "dry", waiting=0) for m in (300, 1)) + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_clean_live_none(self):
        log = self.write("l.jsonl", line(30) + "\n" + line(1) + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_apply_counts_as_live(self):
        log = self.write("l.jsonl", line(1, "apply") + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_live_line_resets_dry_run(self):
        log = self.write("l.jsonl", line(100, "dry", waiting=1) + "\n" + line(50, "live") + "\n" + line(1, "dry", waiting=1) + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_silent(self):
        log = self.write("l.jsonl", line(91) + "\n")
        rc, sent, _ = self.run_main(log)
        self.assertEqual((rc, len(sent)), (1, 1))
        self.assertIn("silent", sent[0]["text"])

    def test_no_line_for_job_is_silent(self):
        log = self.write("l.jsonl", json.dumps({"ts": ts(1), "job": "other", "mode": "live", "rc": 0}) + "\n")
        rc, sent, _ = self.run_main(log)
        self.assertEqual((rc, len(sent)), (1, 1))

    def test_exit_2_last_line(self):
        log = self.write("l.jsonl", line(10) + "\n" + line(1, rc=2) + "\n")
        rc, sent, _ = self.run_main(log)
        self.assertEqual((rc, len(sent)), (1, 1))
        self.assertIn("exit 2", sent[0]["text"])

    def test_old_exit_2_then_ok_none(self):
        log = self.write("l.jsonl", line(10, rc=2) + "\n" + line(1) + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_stage_age(self):
        log = self.write("l.jsonl", "\n".join(line(m, stage="qa", waiting=1) for m in (250, 100, 1)) + "\n")
        rc, sent, _ = self.run_main(log)
        self.assertEqual((rc, len(sent)), (1, 1))
        self.assertIn("stage", sent[0]["text"])

    def test_stage_change_resets(self):
        log = self.write("l.jsonl", line(250, stage="a", waiting=1) + "\n" + line(1, stage="b", waiting=1) + "\n")
        self.assertEqual(self.run_main(log)[:2], (0, []))

    def test_several_problems_one_send_per_job(self):
        log = self.write("l.jsonl", "\n".join(line(m, "dry", rc=2, stage="qa", waiting=1) for m in (300, 100, 70)) + "\n")
        rc, sent, _ = self.run_main(log)
        self.assertEqual(len(sent), 1)

    def test_no_sender_wired_prints_would_send(self):
        log = self.write("l.jsonl", line(91) + "\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hw.main(["--log", log, "--manifest", self.man], now=NOW)
        self.assertEqual(rc, 1)
        self.assertIn("would send", out.getvalue())

    def test_report_file_only_written_when_given(self):
        log = self.write("l.jsonl", line(1) + "\n")
        before = set(os.listdir(self.d))
        self.run_main(log)
        self.assertEqual(set(os.listdir(self.d)), before)
        rp = os.path.join(self.d, "rep.txt")
        self.run_main(log, extra=["--report-file", rp])
        self.assertIn("headless_watch", open(rp).read())

    def test_log_not_modified(self):
        log = self.write("l.jsonl", line(91) + "\n")
        b = open(log, "rb").read()
        self.run_main(log)
        self.assertEqual(open(log, "rb").read(), b)


class Hostile(Base):
    def nc(self, log, man=None):
        rc, sent, out = self.run_main(log, man)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertEqual(sent, [])

    def test_missing_log(self):
        self.nc(os.path.join(self.d, "nope"))

    def test_dir_log(self):
        self.nc(self.d)

    def test_symlink_log(self):
        real = self.write("r.jsonl", line(1) + "\n")
        ln = os.path.join(self.d, "ln.jsonl")
        os.symlink(real, ln)
        self.nc(ln)

    def test_fifo_log_not_opened(self):
        p = os.path.join(self.d, "f")
        os.mkfifo(p)
        self.nc(p)

    def test_empty_log(self):
        self.nc(self.write("e.jsonl", ""))

    def test_bad_utf8(self):
        self.nc(self.write("b.jsonl", b"\xff\xfe\n", raw=True))

    def test_garbage_line_is_not_checked_not_pass(self):
        self.nc(self.write("g.jsonl", line(1) + "\nnot json\n"))

    def test_bad_fields(self):
        for bad in ({"ts": 5}, {"ts": "yesterday"}, {"ts": None}, {"rc": True}, {"rc": "0"}, {"rc": 1.5}, {"rc": 10 ** 30},
                    {"mode": 7}, {"mode": "weird"}, {"job": ["qa_tick"]}, {"waiting": True}, {"waiting": -1}, {"waiting": "1"},
                    {"waiting": 1e400}, {"stage": 3}, {"stage": {"a": 1}}):
            d = {"ts": ts(1), "job": "qa_tick", "mode": "live", "rc": 0}
            d.update(bad)
            with self.subTest(bad=bad):
                self.nc(self.write("x.jsonl", json.dumps(d) + "\n"))

    def test_nan_and_infinity(self):
        self.nc(self.write("n.jsonl", '{"ts": "%s", "job": "qa_tick", "mode": "live", "rc": NaN}\n' % ts(1)))
        self.nc(self.write("n2.jsonl", '{"ts": "%s", "job": "qa_tick", "mode": "live", "rc": 0, "waiting": Infinity}\n' % ts(1)))

    def test_non_object_line(self):
        for t in ("[]", "5", '"x"', "null", "true"):
            with self.subTest(t=t):
                self.nc(self.write("o.jsonl", t + "\n"))

    def test_deep_nesting(self):
        self.nc(self.write("d.jsonl", '{"ts":' + "[" * 50000 + "]" * 50000 + "}\n"))

    def test_huge_line_and_file(self):
        big = line(1) + "\n"
        self.nc(self.write("h.jsonl", '{"x": "' + "a" * (5 * 1024 * 1024) + '"}\n'))
        # a big good log: only the tail is read, still checked
        self.write("hg.jsonl", (line(1) + "\n") * 200000)
        rc, sent, out = self.run_main(os.path.join(self.d, "hg.jsonl"))
        self.assertEqual((rc, sent), (0, []), out)
        self.assertTrue(big)

    def test_future_ts_not_checked(self):
        self.nc(self.write("fu.jsonl", line(-600) + "\n"))

    def test_bad_manifest(self):
        log = self.write("l.jsonl", line(1) + "\n")
        for name, text in (("m1", ""), ("m2", "[]"), ("m3", "{}"), ("m4", '{"jobs": {}}'), ("m5", "nope"),
                           ("m6", json.dumps({"jobs": {"qa_tick": {"expect_mode": "live", "dry_max_min": True, "silent_max_min": 90, "stage_max_min": 240}}})),
                           ("m7", json.dumps({"jobs": {"qa_tick": {"expect_mode": "live", "dry_max_min": 0, "silent_max_min": 90, "stage_max_min": 240}}})),
                           ("m8", json.dumps({"jobs": {"qa_tick": {"expect_mode": "x", "dry_max_min": 1, "silent_max_min": 90, "stage_max_min": 240}}})),
                           ("m9", json.dumps({"jobs": {"qa_tick": {"expect_mode": "live", "dry_max_min": 1}}})),
                           ("m10", '{"jobs": {"qa_tick": {"expect_mode": "live", "dry_max_min": NaN, "silent_max_min": 9, "stage_max_min": 9}}}')):
            with self.subTest(name=name):
                self.nc(log, self.write(name + ".json", text))

    def test_missing_manifest_and_symlink_manifest(self):
        log = self.write("l.jsonl", line(1) + "\n")
        self.nc(log, os.path.join(self.d, "none.json"))
        ln = os.path.join(self.d, "ml.json")
        os.symlink(self.man, ln)
        self.nc(log, ln)

    def test_one_bad_line_does_not_hide_a_send(self):
        log = self.write("l.jsonl", "junk\n" + line(91) + "\n")
        rc, sent, out = self.run_main(log)
        self.assertEqual(rc, 2)
        self.assertEqual(len(sent), 1)

    def test_report_file_trap(self):
        log = self.write("l.jsonl", line(1) + "\n")
        rc, _, out = self.run_main(log, extra=["--report-file", self.d])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)
        real = self.write("t.txt", "keep")
        ln = os.path.join(self.d, "rl.txt")
        os.symlink(real, ln)
        rc, _, out = self.run_main(log, extra=["--report-file", ln])
        self.assertEqual(rc, 2)
        self.assertEqual(open(real).read(), "keep")

    def test_sender_crash_is_not_checked(self):
        log = self.write("l.jsonl", line(91) + "\n")
        def boom(_):
            raise RuntimeError("x")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = hw.main(["--log", log, "--manifest", self.man], now=NOW, sender=boom)
        self.assertEqual(rc, 2)

    def test_shipped_manifest_loads(self):
        m, err = hw.load_manifest(hw.DEFAULT_MANIFEST)
        self.assertIsNone(err)
        self.assertEqual(set(m), {"qa_tick", "read_tick", "reentry_tick"})


if __name__ == "__main__":
    unittest.main()
