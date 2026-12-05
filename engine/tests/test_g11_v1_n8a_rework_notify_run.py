"""Row NEW-N8a: tools/rework_notify_run.py, the scheduled wrapper of tools/rework_notify.py (dry by default; sending needs a state file AND an injected sender). Fakes only: temp dirs, a recording sender, a fixed clock; nothing is sent."""
import datetime
import json
import os
import re
import sys
import tempfile
import unittest

from bifrost import heartbeat, notifier

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import rework_notify_run as rnr  # noqa: E402
import rework_tick  # noqa: E402

NOW = datetime.datetime(2026, 12, 3, 9, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
TS = "2026-12-03 09:05"
EPOCH = 1796000000
H1, H2 = "a" * 40, "b" * 40
NC_NO_SENDER = "NOT CHECKED: rework-notify.send is set but no sender is wired, dry"


def make_outbox(path, jobs=()):
    """the outbox-only file as rework_tick writes it: one REWORK_JOB row per ticket and head"""
    con = notifier.open_outbox(path)
    put = rework_tick.outbox_writer(con, EPOCH)
    for t, lead, head in jobs:
        put({"ticket": t, "head": head, "queue": None, "job": {"ticket": t, "lead": lead, "kind": "rework", "failing": ["step one"], "head": head}})
    con.close()


class Sender:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def __call__(self, to, text, key):
        if to in self.fail:
            raise RuntimeError("down")
        self.calls.append((to, text, key))


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name

    def p(self, name):
        return os.path.join(self.dir, name)

    def go(self, *extra, **kw):
        lines = []
        rc = rnr.main(["--state-dir", self.dir] + list(extra), now=NOW, out=lines.append, **kw)
        return rc, lines

    def touch(self, name):
        open(self.p(name), "w").close()

    def log(self):
        with open(self.p("rework-notify-runs.jsonl")) as f:
            return [json.loads(x) for x in f]


class Dry(Base):
    def test_dry_run_prints_would_send_lines_and_one_summary(self):
        make_outbox(self.p("rework-outbox.sqlite"), [("T1", "lead-a", H1), ("T2", "lead-b", H1)])
        rc, lines = self.go()
        self.assertEqual(rc, 0)
        self.assertEqual(len(lines), 3)
        self.assertTrue(lines[0].startswith("would send to lead-a: "), lines[0])
        self.assertTrue(lines[1].startswith("would send to lead-b: "), lines[1])
        self.assertEqual(lines[2], "rework-notify-run %s mode=dry would=2 not_checked=0 exit=0" % TS)
        self.assertEqual(self.log(), [{"ts": TS, "mode": "dry", "rc": 0, "would": 2, "not_checked": 0}])

    def test_an_absent_outbox_file_is_nothing_to_do(self):
        calls = []
        rc, lines = self.go(run=lambda *a, **k: calls.append(a))
        self.assertEqual((rc, calls), (0, []))
        self.assertEqual(lines, ["rework-notify-run %s mode=dry outbox=absent would=0 not_checked=0 exit=0" % TS])
        self.assertFalse(os.path.lexists(self.p("rework-outbox.sqlite")))      # this code never makes the outbox


class Send(Base):
    def setUp(self):
        super().setUp()
        self.outbox = self.p("rework-outbox.sqlite")
        make_outbox(self.outbox, [("T1", "lead-a", H1), ("T2", "lead-b", H1)])

    def sent_rows(self):
        con = notifier.open_outbox(self.outbox)
        try:
            return con.execute("SELECT count(*) FROM outbox WHERE kind = 'NOTIFY' AND status = 'sent'").fetchone()[0]
        finally:
            con.close()

    def test_send_file_and_an_injected_sender_apply_through_the_tool(self):
        self.touch("rework-notify.send")
        s = Sender()
        rc, lines = self.go(sender=s)
        self.assertEqual((rc, len(s.calls)), (0, 2))
        self.assertEqual(sorted(c[0] for c in s.calls), ["lead-a", "lead-b"])
        self.assertEqual(lines, ["rework-notify-run %s mode=send would=0 not_checked=0 exit=0" % TS])
        self.assertEqual(self.log()[0]["mode"], "send")
        self.assertEqual(self.sent_rows(), 2)

    def test_a_sender_without_the_send_file_sends_nothing(self):
        s = Sender()
        rc, lines = self.go(sender=s)
        self.assertEqual((rc, s.calls), (0, []))
        self.assertIn("mode=dry would=2", lines[-1])

    def test_send_file_without_a_sender_is_not_checked_and_dry(self):
        self.touch("rework-notify.send")
        opened = []
        real = notifier.open_outbox
        notifier.open_outbox = lambda p: opened.append(p) or real(p)
        self.addCleanup(setattr, notifier, "open_outbox", real)
        rc, lines = self.go()
        self.assertEqual(rc, 2)
        self.assertEqual(opened, [])
        self.assertEqual(lines[0], NC_NO_SENDER)
        self.assertEqual(sum(x.startswith("would send to ") for x in lines), 2)
        self.assertEqual(lines[-1], "rework-notify-run %s mode=dry would=2 not_checked=1 exit=2" % TS)
        self.assertEqual(self.sent_rows(), 0)

    def test_a_failed_send_is_retried_and_a_sent_one_is_not_repeated(self):
        self.touch("rework-notify.send")
        s = Sender(fail={"lead-b"})
        rc, lines = self.go(sender=s)
        self.assertEqual((rc, [c[0] for c in s.calls if c[0].startswith("lead")]), (2, ["lead-a"]))
        self.assertEqual(len([x for x in lines if x.startswith("NOT CHECKED: ticket T2")]), 1)
        self.assertIn("mode=send would=0 not_checked=1 exit=2", lines[-1])
        s2 = Sender()
        rc, lines = self.go(sender=s2)
        self.assertEqual((rc, [c[0] for c in s2.calls if c[0].startswith("lead")]), (0, ["lead-b"]))      # T2 again, T1 not
        s3 = Sender()
        rc, lines = self.go(sender=s3)
        self.assertEqual((rc, s3.calls), (0, []))
        self.assertEqual(self.sent_rows(), 2)

    def test_the_connection_is_closed_when_the_tool_raises(self):
        self.touch("rework-notify.send")
        seen = []

        def boom(argv, sender=None, con=None, now=None):
            seen.append(con)
            raise ValueError("x")
        rc, lines = self.go(sender=Sender(), run=boom)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: rework notify did not complete (ValueError)", lines)
        with self.assertRaises(Exception):
            seen[0].execute("SELECT 1")


class Guards(Base):
    def test_stop_lock_and_bad_state_dir(self):
        calls = []
        run = lambda *a, **k: calls.append(a) or 0
        self.touch("rework-notify.stop")
        rc, lines = self.go(run=run)
        self.assertEqual((rc, calls), (0, []))
        self.assertEqual(lines, ["rework-notify-run stopped: %s is present, nothing run" % self.p("rework-notify.stop")])
        self.assertEqual(self.log()[-1]["mode"], "stopped")
        os.unlink(self.p("rework-notify.stop"))
        import fcntl
        fd = os.open(self.p("rework-notify.lock"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rc, lines = self.go(run=run)
        self.assertEqual((rc, calls, lines), (0, [], ["rework-notify-run busy: another run holds the lock, nothing done"]))
        out = []
        rc = rnr.main(["--state-dir", self.p("nope")], out=out.append, run=run)
        self.assertEqual((rc, calls, out), (2, [], ["REFUSED: --state-dir %s is not a folder" % self.p("nope")]))


class Cron(unittest.TestCase):
    def test_print_cron_prints_two_lines_and_never_the_switch(self):
        lines = []
        d = tempfile.mkdtemp()
        self.addCleanup(os.rmdir, d)
        self.assertEqual(rnr.main(["--print-cron", "--state-dir", "/s", "--checkout", "/co", "--python", "/py"], out=lines.append), 0)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "# once, by hand, before installing the line below: mkdir -p /s/logs")
        self.assertEqual(lines[1], "*/10 * * * * flock -n /s/rework-notify.cron.lock timeout -k 10 540 /py /co/tools/rework_notify_run.py --state-dir /s >> /s/logs/rework-notify.out 2>&1")
        for x in lines:
            self.assertNotIn("rework-notify.send", x)
            self.assertNotIn("--apply", x)
        lines.clear()
        rnr.main(["--print-cron", "--state-dir", "/s", "--logs-dir", "/lg"], out=lines.append)
        self.assertIn("mkdir -p /lg", lines[0])
        self.assertIn(">> /lg/rework-notify.out", lines[1])
        self.assertEqual(os.listdir(d), [])


class Jobs(unittest.TestCase):
    def test_rework_notify_run_is_a_watched_job(self):
        self.assertEqual(heartbeat.JOBS["rework_notify_run"], dict(interval=600, at="8-58/10 *", tz="UTC", schedule="every 10 minutes"))
        with open(os.path.join(ROOT, "tools", "rework_notify_run.py")) as f:
            last = f.read().split('if __name__ == "__main__":')[-1]
        self.assertIn('sys.exit(heartbeat.run("rework_notify_run", main, os.environ.get("BIFROST_HEARTBEATS")))', last)
        self.assertNotIn("sys.exit(main())", last)


class Hostile(Base):
    def one_line(self, rc, lines):
        self.assertEqual(rc, 2)
        nc = [x for x in lines if x.startswith("NOT CHECKED")]
        self.assertEqual(len(nc), 1, lines)
        self.assertTrue(nc[0].startswith("NOT CHECKED: rework notify did not complete ("), nc[0])
        self.assertIn("exit=2", lines[-1])

    def test_bad_outbox_is_one_not_checked_line_and_interrupts_propagate(self):
        ob = self.p("rework-outbox.sqlite")
        os.mkfifo(ob)
        self.one_line(*self.go())                                       # a FIFO is never opened
        os.unlink(ob)
        os.mkdir(ob)
        self.one_line(*self.go())
        os.rmdir(ob)
        self.touch("elsewhere")
        os.symlink(self.p("elsewhere"), ob)
        self.one_line(*self.go())
        os.unlink(ob)
        with open(ob, "wb") as f:                                       # 70 MB, sparse
            f.truncate(70 * 1024 * 1024)
        self.one_line(*self.go())
        with open(ob, "wb") as f:                                       # not sqlite
            f.write(b"this is not a database" * 100)
        self.one_line(*self.go())
        os.unlink(ob)
        make_outbox(ob, [("T1", "lead-a", H1)])
        import sqlite3
        con = sqlite3.connect(ob)
        con.execute("PRAGMA ignore_check_constraints = ON")
        for payload in (b"\xff\xfe\xfa", "NaN", "[" * 100 + "]" * 100, "[" * 100000):
            con.execute("UPDATE outbox SET payload = CAST(? AS BLOB) WHERE kind = ?", (payload if isinstance(payload, bytes) else payload.encode(), rework_tick.JOB_KIND))
            con.commit()
            rc, lines = self.go()
            self.assertNotIn("Traceback", "\n".join(lines))
            self.assertIn(rc, (0, 2))
            self.assertEqual(len([x for x in lines if x.startswith("rework-notify-run ")]), 1)
        con.close()

        def deep(*a, **k):
            raise RecursionError()
        self.one_line(*self.go(run=deep))
        for exc in (KeyboardInterrupt, SystemExit):
            def boom(*a, **k):
                raise exc()
            with self.assertRaises(exc):
                self.go(run=boom)


class Doc(unittest.TestCase):
    def test_install_doc_says_no_sender_and_names_the_files(self):
        with open(os.path.join(ROOT, "docs", "rework-notify-install.md")) as f:
            doc = f.read()
        for want in ("rework-notify.stop", "rework-notify.send", "rework-outbox.sqlite", "rework-notify-runs.jsonl", "--print-cron", "NOT CHECKED", "no sender", "rework_notify_run"):
            self.assertIn(want, doc, want)
        self.assertRegex(doc, r"(?i)send file alone sends nothing")
        self.assertNotIn("--apply", doc)


if __name__ == "__main__":
    unittest.main()
