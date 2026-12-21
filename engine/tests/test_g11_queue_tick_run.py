"""Row 1922: tools/queue_tick_run.py, the scheduled runner of tools/queue_tick.py (shadow first, then live). The subprocess call and the clock are handed in; nothing real is started, no KV, no GitHub, no crontab."""
import datetime
import fcntl
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

REPO = "insyncalan/bifrost-2.0"
TICK_LAST = "queue tick labelled=0 would=1 not_ready=0 not_checked=0 refused=0"


def tool():
    import queue_tick_run
    return queue_tick_run


class Fake:
    """The handed-in subprocess call: records (argv, timeout); answers (rc, text) or raises."""
    def __init__(self, rc=0, text=TICK_LAST, exc=None):
        self.calls, self.rc, self.text, self.exc = [], rc, text, exc

    def __call__(self, argv, timeout):
        self.calls.append((list(argv), timeout))
        if self.exc:
            raise self.exc
        return self.rc, self.text


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        (Path(self.sd) / "queue").mkdir()
        self.lines = []
        self.clock = lambda: datetime.datetime(2026, 12, 1, 22, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))

    def go(self, fake, extra=()):
        return tool().main(["--state-dir", self.sd] + list(extra),
                           run=fake, clock=self.clock, out=self.lines.append)


class Runner(Base):
    def test_default_mode_has_check_name_and_no_send(self):
        f = Fake()
        self.assertEqual(self.go(f), 0)
        argv = f.calls[0][0]
        self.assertTrue(argv[1].endswith("tools/queue_tick.py"))
        self.assertEqual(argv[2:], ["--kv", "--check-name", "engine", "--repo", REPO, "--state", os.path.join(self.sd, "queue"), "--require-check", "read-gate", "--require-check", "Scan", "--guard", "--mergify-comment"])      # row 2399: the bifrost repo carries the gates
        self.assertNotIn("--send", argv)

    def test_check_name_is_always_passed(self):
        f = Fake()
        self.assertEqual(self.go(f, ["--check-name", ""]), 2)
        self.assertEqual(f.calls, [])
        self.assertTrue(any("REFUSED" in x and "--check-name" in x for x in self.lines))
        g = Fake()
        self.go(g, ["--check-name", "Tests passed"])
        self.assertEqual(g.calls[0][0][g.calls[0][0].index("--check-name") + 1], "Tests passed")

    def test_held_lock_starts_nothing(self):
        f = Fake()
        h = open(os.path.join(self.sd, "queue-tick.lock"), "a")
        self.addCleanup(h.close)
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.go(f), 0)
        self.assertEqual(f.calls, [])
        self.assertEqual(len(self.lines), 1)
        self.assertIn("another run holds the lock", self.lines[0])

    def test_kv_or_client_down_is_not_checked(self):
        f = Fake(rc=2, text="NOT CHECKED: the Dum-E client is not available here (tower python only)")
        self.assertEqual(self.go(f), 2)
        self.assertIn("NOT CHECKED: the Dum-E client", "\n".join(self.lines))
        last = self.lines[-1]
        self.assertIn("not run", last)
        self.assertIn("exit=2", last)
        self.assertIn("mode=dry", last)
        self.assertNotIn("clean", last)
        for exc in (subprocess.TimeoutExpired("x", 1), OSError("boom")):
            self.lines.clear()
            self.assertEqual(self.go(Fake(exc=exc)), 2)
            self.assertIn("not run", self.lines[-1])

    def test_shadow_makes_no_label_call(self):
        f = Fake(text="queue 1 pr 5 would label ok\n" + TICK_LAST)
        self.assertEqual(self.go(f), 0)
        self.assertEqual(len(f.calls), 1)
        self.assertNotIn("--send", f.calls[0][0])
        self.assertIn("queue 1 pr 5 would label ok", "\n".join(self.lines))
        self.assertRegex(self.lines[-1], r"^queue-tick-run 2026-12-01 22:00 exit=0 mode=dry$")

    def test_shadow_writes_only_its_log(self):
        self.go(Fake())
        self.assertEqual(sorted(os.listdir(self.sd)), ["queue", "queue-tick.lock"])
        self.assertEqual(os.listdir(os.path.join(self.sd, "queue")), [])

    def test_refuses_state_dir_that_is_not_a_folder(self):
        f = Fake()
        self.assertEqual(tool().main(["--state-dir", os.path.join(self.sd, "nope")], run=f, clock=self.clock, out=self.lines.append), 1)
        self.assertEqual(f.calls, [])


class Cron(Base):
    def test_print_cron_line(self):
        out = []
        rc = tool().main(["--print-cron", "--state-dir", "/S", "--repo-dir", "/R", "--python", "/P/python", "--logs-dir", "/L"], out=out.append)
        self.assertEqual(rc, 0)
        self.assertEqual(out[0], "# once, by hand, before installing the line below: mkdir -p /L")
        self.assertEqual(out[1], "*/10 * * * * flock -n /S/queue-tick.cron.lock timeout -k 10 600 /P/python /R/tools/queue_tick_run.py --state-dir /S >> /L/queue-tick.out 2>&1 || echo \"NOT CHECKED: queue-tick did not run or did not finish (lock held, timeout or error)\" >> /L/queue-tick.out")
        self.assertEqual(len(out), 2)
        self.assertNotIn("--send", out[1])


class Send(Base):
    def test_send_file_adds_send(self):
        f = Fake()
        self.go(f)
        self.assertNotIn("--send", f.calls[0][0])
        self.assertIn("mode=dry", self.lines[-1])
        Path(self.sd, "queue-tick.send").write_text("")
        g = Fake()
        self.lines.clear()
        self.assertEqual(self.go(g), 0)
        argv = g.calls[0][0]
        self.assertIn("--send", argv)
        self.assertEqual(argv[argv.index("--state") + 1], os.path.join(self.sd, "queue"))
        self.assertIn("mode=send", self.lines[-1])

    def test_deleting_the_send_file_returns_the_next_run_to_dry(self):
        send = Path(self.sd, "queue-tick.send")
        send.write_text("")
        f = Fake()
        self.assertEqual(self.go(f), 0)
        self.assertEqual(f.calls[0][0].count("--send"), 1)
        self.assertTrue(self.lines[-1].endswith("mode=send"), self.lines[-1])
        os.remove(send)
        g = Fake()
        self.lines.clear()
        self.assertEqual(self.go(g), 0)
        self.assertEqual(g.calls[0][0].count("--send"), 0)
        self.assertTrue(self.lines[-1].endswith("mode=dry"), self.lines[-1])

    def test_send_needs_state(self):
        Path(self.sd, "queue-tick.send").write_text("")
        (Path(self.sd) / "queue").rmdir()
        f = Fake()
        self.assertEqual(self.go(f), 2)
        self.assertEqual(f.calls, [])
        self.assertTrue(any("REFUSED" in x and "--state" in x for x in self.lines))


class Doc(unittest.TestCase):
    def test_doc_has_the_live_proof_command_and_pass_rule(self):
        t = (Path(ROOT) / "docs" / "queue-tick-install.md").read_text()
        m = re.search(r"^#+ Live proof\s*$(.*?)(?=^#+ |\Z)", t, re.S | re.M)
        self.assertIsNotNone(m, "no Live proof section")
        sec = m.group(1)
        self.assertEqual(sec.count("gh pr view N -R insyncalan/bifrost-2.0 --json labels"), 1)
        self.assertIn("`queue`", sec)
        self.assertIn("10 minutes", sec)
        self.assertIn("stage 4", sec)
        self.assertIsNone(re.search(r"--send\b.*\*/10", sec))

    def test_doc_names_the_rules(self):
        t = (Path(ROOT) / "docs" / "queue-tick-install.md").read_text()
        for needle in ("row 1894", "never writes the KV", "3 clean", "*/10 * * * *", "queue-tick.send", "--print-cron", "not run"):
            self.assertIn(needle, t)
        self.assertIsNone(re.search(r"--send\b.*\*/10", t))



class Row2279(Base):
    def test_print_cron_refuses_an_unknown_repo(self):
        out = []
        rc = tool().main(["--print-cron", "--state-dir", "/S", "--repo", "bad repo"], out=out.append)
        self.assertEqual((rc, out), (2, ["REFUSED: --repo 'bad repo' is not one of insyncalan/bifrost-2.0, code, nothing called"]))
        for extra in (["--repo", "code"], []):
            out = []
            rc = tool().main(["--print-cron", "--state-dir", "/S"] + extra, out=out.append)
            self.assertEqual((rc, len(out)), (0, 2), extra)


if __name__ == "__main__":
    unittest.main()
