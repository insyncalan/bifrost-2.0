"""Row NEW-N13 (G11): the seam where the tower hands in its sender to tools/heartbeat_tick.py (--send-cmd), the live gate (state file, stop file), --state in --print-cron, and the install doc."""
import fcntl
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import heartbeat, notifier

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import heartbeat_tick  # noqa: E402

DAY1 = 1_700_000_000
JOBS = {"rework_tick": 600, "merge_tick_run": 3600}
FAKE = ("import sys, json\n"
        "line = sys.stdin.read()\n"
        "open(sys.argv[1], 'a').write(line + '\\n')\n"
        "sys.exit(int(sys.argv[2]))\n")


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.beats = self.dir / "beats.jsonl"
        self.outbox = self.dir / "outbox.db"
        self.state = self.dir / "state.json"
        self.log = self.dir / "cmd.log"
        self.script = self.dir / "fake.py"
        self.script.write_text(FAKE)

    def cmd(self, code=0, binary=None):
        return json.dumps([binary or sys.executable, str(self.script), str(self.log), str(code)])

    def silent(self, *names):
        for n in names:
            heartbeat.write(self.beats, n, DAY1 - 100_000, "ok")

    def calls(self):
        return [json.loads(x) for x in self.log.read_text().splitlines()] if self.log.exists() else []

    def run_tool(self, *argv, now=DAY1, sender=None):
        out = []
        rc = heartbeat_tick.main(list(argv), now=now, sender=sender, out=out.append, jobs=JOBS, unscheduled=[])
        return rc, out

    def live(self, *extra, **kw):
        return self.run_tool("--file", str(self.beats), "--live", "--send-cmd", self.cmd(), "--outbox", str(self.outbox),
                             "--deadline", "by 18:00", "--state", str(self.state), *extra, **kw)

    def dry(self, *extra, **kw):
        return self.run_tool("--file", str(self.beats), "--state", str(self.state), *extra, **kw)

    def set_count(self, n):
        self.state.write_text(json.dumps({"clean_dry": n}))

    def count(self):
        return json.loads(self.state.read_text())["clean_dry"]


class Live(Base):
    def test_send_cmd_sends_one_note_per_missed_job(self):
        self.silent("rework_tick", "merge_tick_run")
        self.set_count(3)
        rc, out = self.live()
        self.assertEqual(rc, 1)
        self.assertIn("heartbeat tick missed=2 not_checked=0 sent=2", out)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        for c in calls:
            self.assertEqual(sorted(c), ["key", "text", "to"])
            self.assertEqual(c["to"], notifier.ESCALATE_TO[0])
        self.assertEqual({job for job in JOBS for c in calls if job in c["text"]}, set(JOBS))
        self.assertTrue(all("by 18:00" in c["text"] for c in calls))
        raw = self.log.read_text().splitlines()
        self.assertTrue(all(x == json.dumps(json.loads(x), sort_keys=True) for x in raw))

    def test_failing_command_is_not_checked_exit_2(self):
        self.silent("rework_tick")
        self.set_count(3)
        for argv_cmd in (self.cmd(code=3), self.cmd(binary=str(self.dir / "no-such-binary"))):
            rc, out = self.run_tool("--file", str(self.beats), "--live", "--send-cmd", argv_cmd, "--outbox", str(self.outbox),
                                    "--deadline", "d", "--state", str(self.state))
            self.assertEqual(rc, 2, out)
            self.assertIn("NOT CHECKED: note for rework_tick: failed", out)
            self.assertTrue(any(x.startswith("heartbeat tick missed=1 not_checked=2 sent=0") for x in out))
        con = notifier.open_outbox(str(self.outbox))
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT status FROM outbox WHERE idem_key LIKE 'NOTIFY:heartbeat:%' AND idem_key NOT LIKE '%ESC%'").fetchone()[0], "pending")

    def test_same_day_second_run_sends_nothing(self):
        self.silent("rework_tick", "merge_tick_run")
        self.set_count(3)
        self.assertEqual(self.live()[0], 1)
        n = len(self.calls())
        self.assertEqual(n, 2)
        rc, out = self.live(now=DAY1 + 60)
        self.assertEqual(rc, 1)
        self.assertIn("heartbeat tick missed=2 not_checked=0 sent=0", out)
        self.assertEqual(len(self.calls()), n)


class Gate(Base):
    def test_live_without_a_sender_is_refused_as_before(self):
        self.silent("rework_tick")
        rc, out = self.run_tool("--file", str(self.beats), "--live", "--outbox", str(self.outbox), "--deadline", "d", "--state", str(self.state))
        self.assertEqual((rc, out), (2, ["REFUSED: --live needs a sender, --outbox and --deadline"]))
        self.assertFalse(self.outbox.exists())

    def test_send_cmd_needs_live_and_is_the_only_sender(self):
        self.silent("rework_tick")
        self.set_count(3)
        rc, out = self.run_tool("--file", str(self.beats), "--live", "--send-cmd", self.cmd(), "--outbox", str(self.outbox), "--deadline", "d",
                                "--state", str(self.state), sender=lambda *a: None)
        self.assertEqual((rc, out), (2, ["REFUSED: --send-cmd and an injected sender are two senders"]))
        rc, out = self.run_tool("--file", str(self.beats), "--send-cmd", self.cmd(), "--outbox", str(self.outbox), "--state", str(self.state))
        self.assertEqual((rc, out), (2, ["REFUSED: --send-cmd needs --live"]))
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.outbox.exists())

    def test_send_cmd_must_be_an_argv_list(self):
        self.silent("rework_tick")
        self.set_count(3)
        for bad in ("python3 send.py", "[]", "3", '[["a"]]', '[""]', "not json", '["a", 1]'):
            rc, out = self.run_tool("--file", str(self.beats), "--live", "--send-cmd", bad, "--outbox", str(self.outbox), "--deadline", "d", "--state", str(self.state))
            self.assertEqual(rc, 2, bad)
            self.assertEqual(out, ["REFUSED: --send-cmd must be a JSON list of strings (an argv, not a shell string)"], bad)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.outbox.exists())

    def test_live_needs_three_clean_dry_runs_in_the_state_file(self):
        self.silent("rework_tick")
        base = ["--file", str(self.beats), "--live", "--send-cmd", self.cmd(), "--outbox", str(self.outbox), "--deadline", "d"]
        rc, out = self.run_tool(*base)                                         # no --state
        self.assertEqual((rc, out), (2, ["REFUSED: --live needs 3 clean dry runs in the state file (have 0)"]))
        rc, out = self.run_tool(*base, "--state", str(self.state))             # no file
        self.assertEqual((rc, out), (2, ["REFUSED: --live needs 3 clean dry runs in the state file (have 0)"]))
        self.set_count(2)
        rc, out = self.run_tool(*base, "--state", str(self.state))
        self.assertEqual((rc, out), (2, ["REFUSED: --live needs 3 clean dry runs in the state file (have 2)"]))
        self.assertFalse(self.outbox.exists())
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.count(), 2)

    def test_docstring_names_the_seam_and_old_gate_stays(self):
        doc = heartbeat_tick.__doc__
        self.assertNotIn("no real sender exists in the repo", doc)
        for w in ("--send-cmd", "--state", "live-stop"):
            self.assertIn(w, doc)
        self.assertIn("REFUSED: --live needs a sender, --outbox and --deadline", (ROOT / "tools" / "heartbeat_tick.py").read_text())


class State(Base):
    def test_dry_runs_count_and_a_not_checked_run_resets(self):
        self.silent("rework_tick", "merge_tick_run")
        for n in (1, 2, 3):
            rc, _ = self.dry()
            self.assertEqual((rc, self.count()), (1, n))
        rc, out = self.live()
        self.assertEqual((rc, len(self.calls())), (1, 2))
        self.assertEqual(self.count(), 3)                     # a live run changes no count
        (self.dir / "beats.jsonl.off").write_text("")
        rc, _ = self.dry()
        self.assertEqual((rc, self.count()), (0, 3))          # .off counts nothing, resets nothing
        (self.dir / "beats.jsonl.off").unlink()
        with open(str(self.beats) + ".lock", "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out = self.dry()
        self.assertEqual((rc, self.count()), (0, 3))
        self.assertTrue(any("busy" in x for x in out))
        os.unlink(self.beats)                                 # no beat file: NOT CHECKED, exit 2
        rc, _ = self.dry()
        self.assertEqual((rc, self.count()), (2, 0))

    def test_unsafe_state_files_are_not_checked(self):
        self.silent("rework_tick", "merge_tick_run")      # a clean dry run would exit 1: the bad state alone makes it 2
        real = self.dir / "real.json"
        real.write_text('{"clean_dry": 3}')
        cases = {}

        def make(name, fn):
            p = self.dir / name
            fn(p)
            cases[name] = p
        def big(p):
            with open(p, "wb") as f:
                f.truncate(70 * 2 ** 20)
        make("fifo", lambda p: os.mkfifo(p))
        make("dir", lambda p: p.mkdir())
        make("link", lambda p: p.symlink_to(real))
        make("dangling", lambda p: p.symlink_to(self.dir / "nowhere"))
        make("big", big)
        make("utf8", lambda p: p.write_bytes(b'{"clean_dry": 3, "x": "\xff\xfe"}'))
        make("nan", lambda p: p.write_text('{"clean_dry": NaN}'))
        make("deep", lambda p: p.write_text("[" * 200000))
        make("bool", lambda p: p.write_text('{"clean_dry": true}'))
        make("neg", lambda p: p.write_text('{"clean_dry": -1}'))
        make("list", lambda p: p.write_text("[1, 2, 3]"))
        make("str", lambda p: p.write_text('"x"'))
        make("float", lambda p: p.write_text('{"clean_dry": 3.0}'))
        for name, p in cases.items():
            rc, out = self.run_tool("--file", str(self.beats), "--live", "--send-cmd", self.cmd(), "--outbox", str(self.outbox), "--deadline", "d", "--state", str(p))
            self.assertEqual((rc, out), (2, ["NOT CHECKED: the state file cannot be read"]), name)
            self.assertFalse(self.outbox.exists(), name)
            rc, out = self.run_tool("--file", str(self.beats), "--state", str(p))
            self.assertEqual(rc, 2, name)
            self.assertIn("NOT CHECKED: the state file cannot be read", out, name)
            self.assertTrue(any(x.startswith("would send to") for x in out), name)
        self.assertEqual(self.calls(), [])
        self.assertEqual(real.read_text(), '{"clean_dry": 3}')
        self.assertTrue(cases["link"].is_symlink())

    def test_a_fifo_at_the_state_temp_file_is_not_checked_not_a_hang(self):
        import signal
        self.silent("rework_tick", "merge_tick_run")
        os.mkfifo(str(self.state) + ".tmp")

        def boom(*_):
            raise AssertionError("the run hung on a FIFO at STATE.tmp")
        old = signal.signal(signal.SIGALRM, boom)
        signal.alarm(10)
        try:
            rc, out = self.dry()
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: the state file cannot be written", out)
        self.assertFalse(self.state.exists())

    def test_load_state_lets_interrupts_through(self):
        from unittest import mock
        for exc in (KeyboardInterrupt, SystemExit):
            with mock.patch.object(heartbeat_tick.json, "loads", side_effect=exc):
                self.set_count(1)
                with self.assertRaises(exc):
                    heartbeat_tick.load_state(str(self.state))


class Stop(Base):
    def test_stop_file_makes_the_run_dry_and_resets_the_count(self):
        self.silent("rework_tick", "merge_tick_run")
        self.set_count(3)
        stop = str(self.beats) + ".live-stop"
        Path(stop).write_text("")
        rc, out = self.live()
        self.assertEqual(rc, 1)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.outbox.exists())
        self.assertEqual(out[0], "heartbeat-tick live is stopped: %s exists, running dry" % stop)
        self.assertEqual(len([x for x in out if x.startswith("would send to")]), 2)
        self.assertIn("heartbeat tick missed=2 not_checked=0 sent=0", out)
        self.assertEqual(self.count(), 0)
        os.unlink(stop)
        self.assertEqual(self.live(), (2, ["REFUSED: --live needs 3 clean dry runs in the state file (have 0)"]))


class Cron(Base):
    def test_print_cron_adds_state_and_never_live(self):
        base = ["--print-cron", "--file", str(self.beats), "--outbox", str(self.outbox)]
        rc, plain = self.run_tool(*base)
        rc2, with_state = self.run_tool(*base, "--state", str(self.state))
        self.assertEqual((rc, rc2, len(plain), len(with_state)), (0, 0, 2, 2))
        self.assertEqual(plain[0], with_state[0])
        self.assertEqual(with_state[1], plain[1].replace(" >> ", " --state %s >> " % self.state))
        self.assertNotIn("--state", plain[1])
        for ln in plain + with_state:
            self.assertNotIn("--live", ln)
            self.assertNotIn("--send-cmd", ln)
        self.assertEqual(os.listdir(self.dir), ["fake.py"])


class Doc(Base):
    DOC = ROOT / "docs" / "heartbeat-tick-install.md"

    def test_install_doc_pins(self):
        t = self.DOC.read_text()
        for w in ("--send-cmd", "--state", "--outbox", "--deadline", "--print-cron", "BIFROST_HEARTBEATS", "live-stop", ".off",
                  "3 clean dry", "one JSON line", "exit 0", "NOT CHECKED", "crontab", "Exit codes", "Removal", "tower"):
            self.assertIn(w, t, w)

    def test_doc_cron_line_equals_the_printed_line_and_is_dry(self):
        t = self.DOC.read_text()
        lines = [x.strip() for x in t.splitlines() if x.strip().startswith("*/10 * * * *")]
        self.assertEqual(len(lines), 1)
        out = []
        heartbeat_tick.main(["--print-cron", "--file", "BEATS", "--outbox", "OUTBOX", "--state", "STATE", "--python", "python3",
                             "--logs-dir", "LOGS", "--checkout", "CHECKOUT"], out=out.append)
        self.assertEqual(lines[0], out[1])
        for ln in t.splitlines():
            if ln.startswith("    ") and ("flock" in ln or ln.strip().startswith("*/")):
                self.assertNotIn("--live", ln)
                self.assertNotIn("--send-cmd", ln)



if __name__ == "__main__":
    unittest.main()
