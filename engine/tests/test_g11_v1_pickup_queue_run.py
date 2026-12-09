"""Row 1988 (N5): tools/pickup_queue_run.py, the scheduled caller of tools/pickup_queue.py. Tests use a fake runner; nothing opens the KV."""
import datetime
import fcntl
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))
import pickup_queue_run as pqr  # noqa: E402
from bifrost import heartbeat  # noqa: E402
from tests import derived_pins as dp  # noqa: E402

TOOL = os.path.join(ROOT, "tools", "pickup_queue_run.py")
DOC = os.path.join(ROOT, "docs", "pickup-tick-install.md")
RUN_LINE = re.compile(r"^pickup-queue-run \d{4}-\d\d-\d\d \d\d:\d\d exit=(\d+) mode=(dry|write)$")
OK_TEXT = '["a"]\npickup-queue 2026-12-03 10:00 mode=dry ready=1 listed=1 written=no'
CLOCK = lambda: datetime.datetime(2026, 12, 3, 10, 0)  # noqa: E731


def src():
    with open(TOOL, encoding="utf-8") as f:
        return f.read()


class Fake:
    def __init__(self, rc=0, text=OK_TEXT, raises=None):
        self.rc, self.text, self.raises, self.calls = rc, text, raises, []

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if self.raises:
            raise self.raises
        return self.rc, self.text


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.d = self._t.name
        self.addCleanup(self._t.cleanup)
        self.lines = []

    def go(self, fake, *extra):
        return pqr.main(["--state-dir", self.d, "--checkout", self.d] + list(extra), run=fake, clock=CLOCK, out=self.lines.append)

    def switch(self, content="x"):
        p = os.path.join(self.d, "pickup-queue.write")
        with open(p, "w") as f:
            f.write(content)
        return p


class Run(Base):
    def test_dry_without_the_write_file_has_no_write_flag(self):
        f = Fake()
        self.assertEqual(self.go(f), 0)
        self.assertEqual(len(f.calls), 1)
        argv, timeout = f.calls[0]
        self.assertNotIn("--write", argv)
        self.assertTrue(argv[1].endswith(os.path.join("tools", "pickup_queue.py")))
        self.assertEqual(timeout, 240)
        self.assertEqual(os.listdir(self.d), ["pickup-queue.lock"])

    def test_write_flag_only_while_the_switch_file_exists(self):
        p = self.switch("keep")
        f = Fake()
        self.assertEqual(self.go(f, "--queue-file", "q.json"), 0)
        argv = f.calls[0][0]
        self.assertEqual(argv[-2:], ["--write", os.path.abspath("q.json")])
        self.assertEqual(argv.count("--write"), 1)
        with open(p) as h:
            self.assertEqual(h.read(), "keep")
        self.assertFalse(os.path.exists(os.path.join(self.d, "pickup-queue.json")))
        f2 = Fake()
        self.go(f2)
        self.assertEqual(f2.calls[0][0][-2:], ["--write", os.path.join(os.path.abspath(self.d), "pickup-queue.json")])
        os.remove(p)
        f3 = Fake()
        self.go(f3)
        self.assertNotIn("--write", f3.calls[0][0])

    def test_output_unchanged_run_line_and_not_checked_when_the_call_fails(self):
        self.go(Fake(text=OK_TEXT + "\n"))
        self.assertEqual("\n".join(self.lines[:-1]), OK_TEXT)
        m = RUN_LINE.match(self.lines[-1])
        self.assertTrue(m and m.group(1) == "0" and m.group(2) == "dry")
        self.lines.clear()
        self.switch()
        self.assertEqual(self.go(Fake(rc=2, text="NOT CHECKED: pickup_queue did not run (x)")), 2)
        m = RUN_LINE.match(self.lines[-1])
        self.assertTrue(m and m.group(1) == "2" and m.group(2) == "write")
        for bad in (Fake(raises=OSError("x")), Fake(raises=subprocess.TimeoutExpired("c", 1)), Fake(rc=7), Fake(rc=1), Fake(text=""), Fake(rc=0, text="  \n")):
            self.lines.clear()
            self.assertEqual(self.go(bad), 2)
            self.assertTrue(any(ln.startswith("NOT CHECKED: pickup_queue did not run (") for ln in self.lines), self.lines)
            m = RUN_LINE.match(self.lines[-1])
            self.assertTrue(m and m.group(1) == "2")
            self.assertFalse(any("Traceback" in ln for ln in self.lines))

    def test_write_run_prints_exit_0_mode_write_after_unchanged_output(self):
        self.switch()
        self.assertEqual(self.go(Fake(rc=0, text=OK_TEXT)), 0)
        m = RUN_LINE.match(self.lines[-1])
        self.assertTrue(m and m.group(1) == "0" and m.group(2) == "write", self.lines)
        self.assertEqual("\n".join(self.lines[:-1]), OK_TEXT)

    def test_removing_the_switch_prints_mode_dry_and_keeps_the_queue_file(self):
        sw = self.switch()
        q = os.path.join(self.d, "pickup-queue.json")
        with open(q, "wb") as h:
            h.write(b'["old"]')
        self.go(Fake())
        self.assertEqual(RUN_LINE.match(self.lines[-1]).group(2), "write")
        os.remove(sw)
        self.lines.clear()
        self.go(Fake())
        m = RUN_LINE.match(self.lines[-1])
        self.assertTrue(m and m.group(2) == "dry", self.lines)
        with open(q, "rb") as h:
            self.assertEqual(h.read(), b'["old"]')


class Lock(Base):
    def test_held_lock_missing_folder_and_stop_file(self):
        h = open(os.path.join(self.d, "pickup-queue.lock"), "a")
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)
        f = Fake()
        self.assertEqual(self.go(f), 0)
        h.close()
        self.assertEqual(self.lines, ["pickup-queue-run busy: another run holds the lock, nothing done"])
        self.assertEqual(f.calls, [])
        self.lines.clear()
        gone = os.path.join(self.d, "nope")
        rc = pqr.main(["--state-dir", gone], run=f, out=self.lines.append)
        self.assertEqual((rc, self.lines, f.calls), (2, ["REFUSED: --state-dir %s is not a folder" % gone], []))
        self.lines.clear()
        stop = os.path.join(self.d, "pickup-queue.stop")
        open(stop, "w").close()
        self.assertEqual(self.go(f), 0)
        self.assertEqual(self.lines, ["pickup-queue-run stopped: %s is present, nothing run" % stop])
        self.assertEqual(f.calls, [])
        self.lines.clear()
        os.remove(stop)
        os.mkfifo(stop)
        self.assertEqual(self.go(f), 0)
        self.assertEqual(self.lines, ["pickup-queue-run stopped: %s is present, nothing run" % stop])
        self.assertEqual(f.calls, [])
        os.remove(stop)
        self.assertEqual(self.go(Fake(rc=2, text="NOT CHECKED: pickup_queue did not run (k)")), 2)

    def test_stop_file_wins_over_the_switch_file(self):
        sw = self.switch("keep")
        stop = os.path.join(self.d, "pickup-queue.stop")
        open(stop, "w").close()
        f = Fake()
        self.assertEqual(self.go(f), 0)
        self.assertEqual(f.calls, [])
        self.assertEqual(self.lines, ["pickup-queue-run stopped: %s is present, nothing run" % stop])
        with open(sw) as h:
            self.assertEqual(h.read(), "keep")


class Hostile(Base):
    def test_fifo_and_link_in_place_of_lock_or_switch_never_hang(self):
        lock = os.path.join(self.d, "pickup-queue.lock")
        os.mkfifo(lock)
        f = Fake()
        self.assertEqual(self.go(f), 2)
        self.assertEqual(self.lines[0], "NOT CHECKED: pickup_queue did not run (lock file not usable: NotRegular)")
        self.assertEqual(f.calls, [])
        self.assertTrue(RUN_LINE.match(self.lines[-1]))
        os.remove(lock)
        os.symlink("/etc/passwd", lock)
        self.lines.clear()
        self.assertEqual(self.go(f), 2)
        self.assertTrue(self.lines[0].startswith("NOT CHECKED: pickup_queue did not run (lock file not usable: "))
        os.remove(lock)
        sw = os.path.join(self.d, "pickup-queue.write")
        for make in (lambda: os.mkfifo(sw), lambda: os.symlink("/etc/passwd", sw), lambda: os.mkdir(sw)):
            make()
            f = Fake()
            self.assertEqual(self.go(f), 0)
            self.assertNotIn("--write", f.calls[0][0])
            self.assertFalse(stat.S_ISREG(os.lstat(sw).st_mode))
            if stat.S_ISDIR(os.lstat(sw).st_mode):
                os.rmdir(sw)
            else:
                os.remove(sw)

    def test_interrupts_propagate(self):
        for exc in (KeyboardInterrupt, SystemExit):
            with self.assertRaises(exc):
                self.go(Fake(raises=exc()))


class Cron(Base):
    def test_print_cron_two_lines_every_5_minutes_never_a_write_flag(self):
        rc = pqr.main(["--print-cron", "--state-dir", "/s", "--checkout", "/c", "--python", "/p/py", "--logs-dir", "/l", "--queue-file", "/q/f.json"], out=self.lines.append)
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.lines), 2)
        self.assertEqual(self.lines[0], "# once, by hand, before installing the line below: mkdir -p /l")
        self.assertEqual(self.lines[1], "1-56/5 * * * * flock -n /s/pickup-queue.cron.lock timeout -k 10 240 /p/py /c/tools/pickup_queue_run.py --state-dir /s --checkout /c --queue-file /q/f.json >> /l/pickup-queue.out 2>&1")
        self.assertNotIn("write", self.lines[1])
        self.assertEqual(os.listdir(self.d), [])


class Jobs(unittest.TestCase):
    def test_jobs_key_equals_the_beat_name_and_the_cron_interval(self):
        self.assertEqual(heartbeat.JOBS["pickup_queue_run"], dict(interval=300, at="4-59/5 *", tz="UTC", schedule="every 5 minutes"))
        self.assertIn('heartbeat.run("pickup_queue_run", main, os.environ.get("BIFROST_HEARTBEATS"))', src())
        out = []
        pqr.main(["--print-cron", "--state-dir", "/s", "--checkout", "/c"], out=out.append)
        step = int(re.match(r"^\S+/(\d+) ", out[1]).group(1))
        self.assertEqual(step * 60, heartbeat.JOBS["pickup_queue_run"]["interval"])

    def test_only_the_count_pins_changed_and_the_two_tools_are_unchanged(self):
        for name in ("pickup_queue.py", "pickup_tick_run.py"):
            with open(os.path.join(ROOT, "tools", name), encoding="utf-8") as f:
                self.assertNotIn("pickup_queue_run", f.read())
        self.assertEqual(len(heartbeat.JOBS), dp.jobs_count())


class Doc(unittest.TestCase):
    def test_doc_has_the_section_and_the_one_cron_line_and_the_tick_line_is_unchanged(self):
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        self.assertIn("The queue run (row NEW-N5)", doc)
        line = "    1-56/5 * * * * flock -n STATE/pickup-queue.cron.lock timeout -k 10 240 PYTHON CHECKOUT/tools/pickup_queue_run.py --state-dir STATE --checkout CHECKOUT [--queue-file F] >> LOGS/pickup-queue.out 2>&1"
        self.assertEqual(len([ln for ln in doc.split("\n") if ln == line]), 1)
        for word in ("tools/pickup_queue_run.py", "STATE/pickup-queue.write", "a person", "pickup-queue.stop", "pickup-queue-run <date time Dubai> exit=<code> mode=<dry|write>", "pickup_queue_run", "NOT CHECKED"):
            self.assertIn(word, doc)
        self.assertEqual(len(re.findall(r"^\s*\*/5 .*flock .*pickup_tick_run\.py", doc, re.M)), 1)
        self.assertIn("No heartbeat entry exists for this job", doc)

    def live_proof(self):
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        self.assertEqual(doc.count("Live proof"), 1)
        start = doc.index("Live proof")
        end = doc.find("\n\n", start)
        return doc[start:end if end >= 0 else len(doc)]

    def test_doc_has_the_live_proof_command_and_the_two_write_lines(self):
        p = self.live_proof()
        self.assertEqual(p.count("tail -n 5 LOGS/pickup-queue.out"), 1)
        self.assertEqual(p.count("not necessarily adjacent"), 1)
        self.assertEqual(p.count("exit=0 mode=write"), 1)
        self.assertEqual(p.count("listed=<n> written=<path>"), 1)
        self.assertEqual(p.count("a proof needs written=<path> and exit=0"), 1)

    def test_doc_names_the_kill_switch_the_stop_file_and_the_dry_run_after_removal(self):
        p = self.live_proof()
        self.assertEqual(p.count("rm STATE/pickup-queue.write"), 1)
        self.assertEqual(p.count("touch STATE/pickup-queue.stop"), 1)
        self.assertEqual(p.count("mode=dry"), 1)


class Dry(unittest.TestCase):
    def test_nothing_live_in_the_wrapper(self):
        code = re.sub(r'""".*?"""', "", src(), flags=re.S).replace('os.environ.get("BIFROST_HEARTBEATS")', "")
        for bad in ("notifier", "sender", "digest", "kv_ledger", "--apply", "--send", "os.environ", "putenv"):
            self.assertNotIn(bad, code, bad)
        self.assertIsNone(re.search(r"--plan(?![-\w])", code))      # exact token: --plan-write and --plan-file are allowed (row 2009)
        with tempfile.TemporaryDirectory() as d:
            open(os.path.join(d, "pickup-queue.write"), "w").close()
            f = Fake()
            pqr.main(["--state-dir", d, "--checkout", d], run=f, out=lambda _ln: None)
        self.assertEqual(len(f.calls), 1)
        for a in f.calls[0][0]:
            self.assertNotIn(a, ("--apply", "--send", "--plan"))
        self.assertEqual(sum(1 for a in f.calls[0][0] if a.endswith(".py")), 1)


if __name__ == "__main__":
    unittest.main()
