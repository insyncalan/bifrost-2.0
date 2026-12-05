"""Row 2025 (G11, N7f): tools/event_writers_tick.py, the scheduled caller of bifrost/event_writers.tick. Temp-folder sqlite ledgers built like test_g11_event_writers.py;
no KV, no GitHub, no wo.py, no crontab, no real clock (the clock is injected)."""
import contextlib
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import event_writers_tick as ewt  # noqa: E402
from bifrost import db, heartbeat, ledger  # noqa: E402

NOW = 20000
T_ROUND, T_QA = "2025", "2026"
SWITCH = "REFUSED: --apply needs --live-file FILE and that file must exist"
R_APPLY = "REFUSED: --db --apply writes no sqlite ledger; use --kv"
R_BOTH = "REFUSED: --kv and --db together"
TOOL = os.path.join(ROOT, "tools", "event_writers_tick.py")
DOC = os.path.join(ROOT, "docs", "event-writers-tick-install.md")


def env(t, sid, typ, ts, **extra):
    return {"ticket": t, "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}


def make_ledger(path):
    """T_ROUND: at Build with 3 failed rounds (BUILD_ROUND_LIMIT_HIT due); T_QA: at QA since ts 2000 (QA_TIMEOUT due at NOW)"""
    con = db.migrate(db.connect(path))
    for t in (T_ROUND, T_QA):
        for n, (typ, ts, extra) in enumerate((("TICKET_CREATED", 1000, {}), ("READY_CHECK_PASSED", 1100, {"body_hash": "h0"}), ("BUILD_ENTRY_CHECKED", 1200, {"result": "pass"})), 1):
            out = ledger.submit(con, env(t, "%s-%d" % (t, n), typ, ts, **extra), writer="Builder")
            assert out["status"] == "accepted", out
    for n, ts in enumerate((2000, 3000, 4000), 1):
        assert ledger.submit(con, env(T_ROUND, "r%d" % n, "BUILD_EXIT_CHECKED", ts, result="fail"), writer="Builder")["status"] == "accepted"
    assert ledger.submit(con, env(T_QA, "q1", "BUILD_EXIT_CHECKED", 2000, result="pass"), writer="Builder")["status"] == "accepted"
    con.close()


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def kinds(path):
    con = db.connect(path)
    try:
        return [r["kind"] for r in con.execute("SELECT kind FROM event_log ORDER BY seq")]
    finally:
        con.close()


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.db = os.path.join(self.dir, "LEDGER.db")
        make_ledger(self.db)
        self.out = []

    def run_main(self, *argv):
        self.out = []
        rc = ewt.main(list(argv), out=self.out.append, now=NOW)
        return rc


class Dry(Base):
    def test_dry_lists_due_events_and_leaves_the_file_unchanged(self):
        before = digest(self.db)
        rc = self.run_main("--db", self.db)
        self.assertEqual(rc, 2 if any(x.startswith("NOT CHECKED") for x in self.out) else 0, self.out)
        self.assertEqual(rc, 0, self.out)
        self.assertIn("event_writers_tick live=0 round_limit=1 qa_timeout=1 not_written=0", self.out)
        self.assertIn("would write BUILD_ROUND_LIMIT_HIT %s" % T_ROUND, self.out)
        self.assertIn("would write QA_TIMEOUT %s" % T_QA, self.out)
        self.assertEqual(len(self.out), 3, self.out)
        self.assertEqual(digest(self.db), before, "file unchanged")
        self.assertNotIn("BUILD_ROUND_LIMIT_HIT", kinds(self.db))
        self.assertNotIn("QA_TIMEOUT", kinds(self.db))
        self.assertEqual(os.listdir(self.dir), ["LEDGER.db"], "no journal or temp file made")

    def test_nothing_due_is_exit_0_with_a_zero_line(self):
        rc = ewt.main(["--db", self.db], out=self.out.append, now=2100)
        self.assertEqual(rc, 0)
        self.assertIn("event_writers_tick live=0 round_limit=1 qa_timeout=0 not_written=0", self.out)


class Live(Base):
    def test_apply_needs_the_switch_file_and_writes_each_event_once(self):
        """row 2031: the sqlite ledger is never written; every --db --apply form is REFUSED, exit 2, one line, the file unchanged"""
        folder = os.path.join(self.dir, "folder")
        os.mkdir(folder)
        link = os.path.join(self.dir, "link")
        open(os.path.join(self.dir, "real"), "w").close()
        os.symlink(os.path.join(self.dir, "real"), link)
        sw = os.path.join(self.dir, "switch")
        open(sw, "w").close()
        before, ks0 = digest(self.db), kinds(self.db)
        for extra in ([], ["--live-file", os.path.join(self.dir, "nope")], ["--live-file", folder], ["--live-file", link], ["--live-file", sw]):
            self.assertEqual(self.run_main("--db", self.db, "--apply", *extra), 2)
            self.assertEqual(self.out, [R_APPLY])
            self.assertEqual(len(self.out), 1)
            self.assertNotIn("wrote", " ".join(self.out))
            self.assertEqual(digest(self.db), before, "refused: the sqlite ledger is never written")
            self.assertEqual(kinds(self.db), ks0)
        ks = kinds(self.db)
        self.assertEqual((ks.count("BUILD_ROUND_LIMIT_HIT"), ks.count("QA_TIMEOUT")), (0, 0))
        self.assertEqual(self.run_main("--db", self.db), 0, self.out)
        self.assertIn("event_writers_tick live=0 round_limit=1 qa_timeout=1 not_written=0", self.out)
        self.assertEqual(digest(self.db), before)

    def test_apply_on_a_missing_db_makes_no_file(self):
        sw = os.path.join(self.dir, "switch")
        open(sw, "w").close()
        gone = os.path.join(self.dir, "gone.db")
        before = sorted(os.listdir(self.dir))
        self.assertEqual(self.run_main("--db", gone, "--apply", "--live-file", sw), 2)
        self.assertEqual(self.out, [R_APPLY])
        self.assertEqual(len(self.out), 1)
        self.assertFalse(os.path.lexists(gone))
        self.assertEqual(sorted(os.listdir(self.dir)), before)
        self.assertEqual(self.run_main("--db", gone, "--apply"), 2)
        self.assertEqual(self.out, [R_APPLY])
        self.assertFalse(os.path.lexists(gone))
        self.assertEqual(self.run_main("--db", gone), 2)
        self.assertTrue(self.out[0].startswith("NOT CHECKED: --db "), self.out)
        self.assertFalse(os.path.lexists(gone))


class Hostile(Base):
    def one_line(self, *argv):
        rc = self.run_main(*argv)
        self.assertEqual(rc, 2, self.out)
        self.assertEqual(len(self.out), 1, self.out)
        self.assertTrue(self.out[0].startswith("NOT CHECKED: --db "), self.out)
        self.assertNotIn("Traceback", self.out[0])

    def test_bad_db_and_flags_are_not_checked_never_a_traceback(self):
        self.one_line("--db", os.path.join(self.dir, "missing.db"))
        fifo = os.path.join(self.dir, "fifo")
        os.mkfifo(fifo)
        self.one_line("--db", fifo)
        self.one_line("--db", self.dir)
        link = os.path.join(self.dir, "link.db")
        os.symlink(self.db, link)
        self.one_line("--db", link)
        big = os.path.join(self.dir, "big.bin")
        with open(big, "wb") as f:
            for _ in range(70):
                f.write(b"not sqlite!" * ((1 << 20) // 11 + 1))
        self.assertGreaterEqual(os.path.getsize(big), 70 * 1024 * 1024 - 1)
        self.one_line("--db", big)
        small = os.path.join(self.dir, "small.bin")
        with open(small, "wb") as f:
            f.write(b"hello")
        self.one_line("--db", small)
        sw = os.path.join(self.dir, "switch")
        open(sw, "w").close()
        self.assertEqual(self.run_main("--db", big, "--apply", "--live-file", sw), 2)
        self.assertEqual(self.out, [R_APPLY])
        self.assertEqual(len(self.out), 1)
        self.assertEqual(self.run_main("--db", small, "--apply", "--live-file", sw), 2)
        self.assertEqual(self.out, [R_APPLY])
        self.assertEqual(len(self.out), 1)
        self.assertEqual(os.path.getsize(small), 5)
        self.assertEqual(os.path.getsize(big), 70 * ((1 << 20) // 11 + 1) * 11)
        # a sqlite file with no ledger tables
        empty = os.path.join(self.dir, "empty.db")
        con = db.connect(empty)
        con.execute("CREATE TABLE x (a)")
        con.close()
        self.one_line("--db", empty)
        # a mode is required, a bad flag is a usage error, --kv with --db is REFUSED
        self.assertEqual(self.run_main(), 2)
        self.assertEqual(self.run_main("--nope"), 2)
        self.assertEqual(self.run_main("--db", self.db, "--kv"), 2)
        self.assertEqual(self.out, [R_BOTH])
        self.assertEqual(self.run_main("--kv", "--db", self.db), 2)
        self.assertEqual(self.out, [R_BOTH])
        self.assertEqual(self.run_main("--db", self.db, "--kv=x"), 2)
        self.assertEqual(self.out, [])      # --kv=x is an argparse usage error: no value allowed

    def test_a_not_written_entry_is_not_checked_and_exit_2(self):
        def bad(con, now, live=False):
            return {"live": live, "round_limit": [], "qa_timeout": [], "not_written": [{"ticket": "7", "event": "qa_timeout", "why": "NOT CHECKED: ValueError: x\ny"}]}
        old = ewt.event_writers.tick
        ewt.event_writers.tick = bad
        try:
            self.assertEqual(self.run_main("--db", self.db), 2)
        finally:
            ewt.event_writers.tick = old
        self.assertIn("NOT CHECKED: 7: qa_timeout: ValueError: x\\x0ay", self.out)
        self.assertIn("event_writers_tick live=0 round_limit=0 qa_timeout=0 not_written=1", self.out)

    def test_an_interrupt_and_a_system_exit_propagate(self):
        def boom(exc):
            def f(con, now, live=False):
                raise exc
            return f
        old = ewt.event_writers.tick
        try:
            for exc in (KeyboardInterrupt(), SystemExit(5)):
                ewt.event_writers.tick = boom(exc)
                with self.assertRaises(type(exc)):
                    ewt.main(["--db", self.db], out=self.out.append, now=NOW)
            ewt.event_writers.tick = boom(RuntimeError("x"))
            self.assertEqual(ewt.main(["--db", self.db], out=self.out.append, now=NOW), 2)
            self.assertTrue(self.out[-1].startswith("NOT CHECKED: --db "), self.out)
        finally:
            ewt.event_writers.tick = old


class Cron(Base):
    def test_jobs_key_beat_name_and_cron_line_agree(self):
        self.assertEqual(heartbeat.JOBS["event_writers_tick"], dict(interval=3600, at="49 *", tz="UTC", schedule="hourly at minute 49"))
        with open(TOOL, encoding="utf-8") as f:
            src = f.read()
        self.assertIn('sys.exit(heartbeat.run("event_writers_tick", main, os.environ.get("BIFROST_HEARTBEATS")))', src.split('if __name__ == "__main__":')[-1])
        self.assertNotIn("sys.exit(main())", src)
        L, C, P, D = "/data/led/LEDGER.db", "/opt/chk", "/opt/py/bin/python", "/var/logs"
        self.assertEqual(self.run_main("--print-cron", "--db", L, "--checkout", C, "--python", P, "--logs-dir", D), 0)
        self.assertEqual(self.out, [
            "# once, by hand, before installing the line below: mkdir -p /var/logs",
            "49 * * * * timeout -k 10 600 flock -n /data/led/event-writers-tick.cron.lock /opt/py/bin/python /opt/chk/tools/event_writers_tick.py --db /data/led/LEDGER.db >> /var/logs/event-writers-tick.out 2>&1"])
        self.assertNotIn("--apply", " ".join(self.out))
        minute = int(re.match(r"^(\d+) ", self.out[1]).group(1))
        self.assertIn("minute %d" % minute, heartbeat.JOBS["event_writers_tick"]["schedule"])
        self.assertNotIn(minute, [int(re.search(r"at minute (\d+)", v["schedule"]).group(1)) for k, v in heartbeat.JOBS.items() if k != "event_writers_tick" and "at minute" in v["schedule"]])
        self.assertEqual(self.run_main("--print-cron", "--apply", "--db", L), 2)
        self.assertEqual(self.out, ["REFUSED: --print-cron never takes --apply"])
        self.assertEqual(self.run_main("--print-cron", "--db", L, "--checkout", C, "--python", P), 0)
        self.assertIn("mkdir -p /data/led/logs", self.out[0])
        self.assertEqual(self.run_main("--print-cron"), 2)
        self.assertEqual(self.run_main("--print-cron", "--kv", "--db", L), 2)
        self.assertEqual(self.out, [R_BOTH])
        self.assertEqual(self.run_main("--print-cron", "--db", "/data/my ledger.db", "--checkout", C, "--python", P, "--logs-dir", D), 0)
        self.assertIn(shlex.quote("/data/my ledger.db"), self.out[1])
        with open(DOC, encoding="utf-8") as f:
            doc = f.read()
        for word in ("BUILD_ROUND_LIMIT_HIT", "QA_TIMEOUT", "--db", "--live-file", "--print-cron", "one ledger", "minute 49"):
            self.assertIn(word, doc, word)
        self.assertNotRegex(doc, r"(?m)^\s*(\d+|\*) .*event_writers_tick\.py.*--apply")


class Pins(unittest.TestCase):
    """the existing count pins follow heartbeat.JOBS (relative numbers: adding a key moves the pins, never this test). It reads the existing files and never edits them."""
    PINS = (("test_g11_heartbeat_jobs.py", "len(heartbeat.JOBS), dp.jobs_count()", 0),
            ("test_g11_heartbeat_jobs_entry.py", "len(heartbeat.JOBS), dp.jobs_count()", 0),
            ("test_g11_v1_pickup_queue_run.py", "len(heartbeat.JOBS), dp.jobs_count()", 0),
            ("test_g11_heartbeat_jobs.py", "len(names), %d", -4),
            ("test_g11_heartbeat_jobs_entry.py", "len(rows), dp.jobs_count()", 0))

    def test_the_count_pins_say_28(self):
        for name, want, delta in self.PINS:
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                text = f.read()
            self.assertIn(want % (len(heartbeat.JOBS) + delta) if "%d" in want else want, text, name)
            self.assertNotRegex(text, r"len\((heartbeat\.JOBS|rows)\), \d", name)      # no hand-kept JOBS count literal in the pin file
        self.assertGreaterEqual(len(heartbeat.JOBS), 28)
        with open(os.path.join(HERE, "test_g11_heartbeat_jobs_entry.py"), encoding="utf-8") as f:
            self.assertIn('"event_writers_tick"', f.read())


if __name__ == "__main__":
    unittest.main()
