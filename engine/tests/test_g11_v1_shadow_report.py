"""Row N16a (1994): tools/shadow_report.py, the read-only shadow evidence report for the 9 ticks. Nothing real is read: logs are fixtures in a temp folder, the clock is handed in."""
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = 1796300000.0
TICKS = ["queue-tick", "merge-failed", "release-tick", "cut", "exit-tick", "rework-tick", "ready-tick", "pickup-tick", "sweep-tick"]
LOGS = {"queue-tick": "queue-tick.out", "merge-failed": "merge-failed-tick.out", "release-tick": "release-tick.out", "cut": "cut.out",
        "exit-tick": "exit-tick.out", "rework-tick": "rework-tick.out", "ready-tick": "ready-tick.out", "pickup-tick": "pickup-tick.out",
        "sweep-tick": "sweep-tick.out"}
BEATKEY = {"queue-tick": "queue_tick", "merge-failed": "merge_failed_run", "release-tick": "release_tick", "cut": "cut_run",
           "exit-tick": "exit_tick_run", "rework-tick": "rework_tick", "ready-tick": "ready_fix_tick", "pickup-tick": "pickup_tick_run",
           "sweep-tick": "sweep_tick"}
LINE_RE = re.compile(r"^shadow-report (\S+) runs=(\d+) clean_in_a_row=(\d+) not_checked=(\d+) last_run=(.+?) beat=(NOT CHECKED|\S+) switch=(on|off|typed in crontab: not read) ready for the owner switch: (yes|no)(; already live: the last run is not a shadow run)?$")


def tool():
    import shadow_report
    return shadow_report


def ts(h=10, m=0, d=3):
    return "2026-12-%02d %02d:%02d" % (d, h, m)


def run_line(tick, h=10, m=0, good=True, live=False, d=3):
    t = ts(h, m, d)
    if tick == "queue-tick":
        return "queue-tick-run %s exit=%s mode=%s" % (t, 0 if good else 2, "send" if live else "dry") + ("" if good else " not run")
    if tick == "merge-failed":
        return "merge-failed-run %s poll=ok events=3 mode=%s exit=%s" % (t, "apply" if live else "dry", 0 if good else 2) + ("" if good else " not run clean")
    if tick == "release-tick":
        return "release-tick-run %s mode=%s exit=0 writes=0 kv_not_checked=0 clean=%s" % (t, "apply" if live else "dry", "yes" if good else "no")
    if tick == "cut":
        return "CUT RUN %s: --state S; state=done; cut_file=none; alert=%s" % ("apply" if live else "dry", "no" if good else "sent")
    if tick == "exit-tick":
        return "exit-tick-run %s tickets=2 checked=2 jobs=0 written=%d not_checked=%d exit=0" % (t, 1 if live else 0, 0 if good else 1)
    if tick == "rework-tick":
        return "rework-tick-run %s mode=%s tickets=2 jobs=0 not_checked=%d exit=0" % (t, "apply" if live else "dry", 0 if good else 1)
    if tick == "ready-tick":
        return "ready-tick-run %s mode=%s rc=%d ready_fix_tick moved=0" % (t, "apply" if live else "dry", 0 if good else 2)
    if tick == "pickup-tick":
        return "pickup-tick-run %s mode=%s tickets=2 picked=0 skipped=2 exit=%d" % (t, "live" if live else "dry", 0 if good else 2)
    if tick == "sweep-tick":
        return "sweep tick visits=3 waiting=1 pass=2 fail=0 not_checked=%d would_write=0 shadow=%s" % (0 if good else 1, "False" if live else "True")
    raise KeyError(tick)


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.logs = os.path.join(self.sd, "logs")
        os.mkdir(self.logs)

    def log(self, tick, lines, raw=None):
        p = os.path.join(self.logs, LOGS[tick])
        with open(p, "wb") as f:
            f.write(raw if raw is not None else ("\n".join(lines) + "\n").encode())
        return p

    def go(self, *extra, state=None):
        out = []
        rc = tool().main(["--state-dir", state or self.sd] + list(extra), out.append, NOW)
        return rc, out

    def line_of(self, out, tick):
        hits = [x for x in out if x.startswith("shadow-report %s " % tick)]
        self.assertEqual(len(hits), 1, out)
        m = LINE_RE.match(hits[0])
        self.assertIsNotNone(m, hits[0])
        return m

    def one(self, tick, lines, *extra):
        self.log(tick, lines)
        rc, out = self.go("--tick", tick, *extra)
        self.assertEqual(rc, 0, out)
        return self.line_of(out, tick)


class Report(Base):
    def test_one_line_per_tick_and_a_summary(self):
        for t in TICKS:
            self.log(t, [run_line(t, 8), run_line(t, 9), run_line(t, 10)])
        rc, out = self.go()
        self.assertEqual(rc, 0)
        lines = [x for x in out if x.startswith("shadow-report ")]
        self.assertEqual(len(lines), 10, out)
        self.assertEqual([x.split()[1] for x in lines[:9]], TICKS)
        self.assertTrue(lines[9].startswith("shadow-report ticks=9 ready="))
        rc, out = self.go("--tick", "cut", "--tick", "sweep-tick")
        self.assertEqual([x.split()[1] for x in out if x.startswith("shadow-report ") and "ticks=" not in x], ["cut", "sweep-tick"])
        self.assertIn("shadow-report ticks=2 ", out[-1])
        rc, out = self.go("--tick", "nope")
        self.assertEqual(rc, 2)
        self.assertIn("REFUSED: unknown tick nope", out)

    def test_line_words_are_exact(self):
        self.log("queue-tick", [run_line("queue-tick", 8), run_line("queue-tick", 9), run_line("queue-tick", 10)])
        rc, out = self.go("--tick", "queue-tick", "--tick", "cut", "--tick", "exit-tick")
        self.assertEqual(out[0], "shadow-report queue-tick runs=3 clean_in_a_row=3 not_checked=0 last_run=2026-12-03 10:00 beat=NOT CHECKED switch=off ready for the owner switch: yes")
        self.assertEqual(self.line_of(out, "exit-tick").group(7), "typed in crontab: not read")
        self.assertEqual(self.line_of(out, "cut").group(2), "0")
        self.assertEqual(out[-1], "shadow-report ticks=3 ready=1 not_ready=2 not_checked=2")


class Clean(Base):
    def test_clean_rule_per_tick(self):
        for t in TICKS:
            # 2 clean, 1 not clean, 1 clean, 1 clean: streak 2, runs 5
            m = self.one(t, [run_line(t, 5), run_line(t, 6, good=False), run_line(t, 7), run_line(t, 8)] + [run_line(t, 9)])
            self.assertEqual((m.group(2), m.group(3)), ("5", "3"), t)
            m = self.one(t, [run_line(t, 5), run_line(t, 6), run_line(t, 7, good=False)])
            self.assertEqual((m.group(2), m.group(3)), ("3", "0"), t)
        # a NOT CHECKED, REFUSED or Traceback line in a run's block makes that run not clean
        for bad in ("NOT CHECKED: something", "REFUSED: something", "Traceback (most recent call last):"):
            m = self.one("queue-tick", [run_line("queue-tick", 5), bad, run_line("queue-tick", 6), run_line("queue-tick", 7)])
            self.assertEqual((m.group(2), m.group(3)), ("3", "1"), bad)
        # a line that only contains the words later in the text is not a start
        m = self.one("queue-tick", [run_line("queue-tick", 5), "x NOT CHECKED: no", run_line("queue-tick", 6)])
        self.assertEqual(m.group(3), "2")
        # window: only the last N runs count
        m = self.one("queue-tick", [run_line("queue-tick", h) for h in range(0, 8)], "--window", "4")
        self.assertEqual((m.group(2), m.group(3)), ("4", "4"))
        # a live run or a run line the tool cannot read is not clean
        m = self.one("pickup-tick", [run_line("pickup-tick", 5), "pickup-tick-run garbage"])
        self.assertEqual((m.group(2), m.group(3), m.group(5)), ("2", "0", "2026-12-03 05:00"))   # last_run is the newest run line with a readable time

    def test_busy_is_no_run_and_stopped_breaks_the_streak(self):
        busy = {"queue-tick": "queue-tick-run busy: another run holds the lock, nothing done",
                "merge-failed": "merge-failed-run busy: another run holds the lock, nothing done",
                "release-tick": "release tick run: another run holds the lock, nothing done",
                "cut": "CUT RUN held: another cut start holds X; nothing read, nothing written; alert=no",
                "exit-tick": "exit-tick-run busy: another run holds the lock, nothing done",
                "rework-tick": "rework-tick-run busy: another run holds the lock, nothing done",
                "ready-tick": "ready-tick-run busy: another run holds the lock, nothing done",
                "pickup-tick": "pickup-tick-run busy: another run holds the lock, nothing done",
                "sweep-tick": "sweep-tick busy: another run holds the lock, nothing done"}
        stopped = {"queue-tick": None, "merge-failed": None, "release-tick": None, "cut": None, "sweep-tick": None,
                   "exit-tick": "exit-tick-run stopped: S/exit-tick.stop is present, nothing run",
                   "rework-tick": "rework-tick-run stopped: S/rework-tick.stop is present, nothing run",
                   "ready-tick": "ready-tick-run stopped: S/ready-tick.stop is present, nothing run",
                   "pickup-tick": "pickup-tick-run stopped: S/pickup-tick.stop is present, nothing run"}
        for t in TICKS:
            m = self.one(t, [run_line(t, 5), busy[t], run_line(t, 6), busy[t], run_line(t, 7)])
            self.assertEqual((m.group(2), m.group(3)), ("3", "3"), t)
            if stopped[t]:
                m = self.one(t, [run_line(t, 5), run_line(t, 6), stopped[t], run_line(t, 7)])
                self.assertEqual((m.group(2), m.group(3)), ("4", "1"), t)
                m = self.one(t, [run_line(t, 5), run_line(t, 6), run_line(t, 7), stopped[t]])
                self.assertEqual((m.group(2), m.group(3), m.group(8)), ("4", "0", "no"), t)
        # not_checked counts the lines that start NOT CHECKED in the window
        m = self.one("queue-tick", ["NOT CHECKED: a", run_line("queue-tick", 5), "NOT CHECKED: b", "NOT CHECKED: c", run_line("queue-tick", 6)])
        self.assertEqual(m.group(4), "3")
        m = self.one("queue-tick", ["NOT CHECKED: a", run_line("queue-tick", 5), "NOT CHECKED: b", run_line("queue-tick", 6)], "--window", "1")
        self.assertEqual(m.group(4), "1")


class Ready(Base):
    def test_three_clean_in_a_row_is_yes_and_two_is_no(self):
        for t in TICKS:
            hrs = [8, 9, 10]
            self.assertEqual(self.one(t, [run_line(t, h) for h in hrs]).group(8), "yes", t)
            self.assertEqual(self.one(t, [run_line(t, h) for h in hrs[1:]]).group(8), "no", t)
            self.assertEqual(self.one(t, [run_line(t, 7, good=False)] + [run_line(t, h) for h in hrs[1:]]).group(8), "no", t)
        # release tick: 3 clean runs in one hour are no, on 3 different hours yes
        t = "release-tick"
        self.assertEqual(self.one(t, [run_line(t, 10, m) for m in (0, 20, 40)]).group(8), "no")
        self.assertEqual(self.one(t, [run_line(t, 8), run_line(t, 9), run_line(t, 9, 30)]).group(8), "no")
        self.assertEqual(self.one(t, [run_line(t, 8), run_line(t, 9, 30), run_line(t, 10, 59)]).group(8), "yes")
        # missing, empty, unreadable log: no, runs=0
        os.unlink(os.path.join(self.logs, LOGS["queue-tick"]))
        rc, out = self.go("--tick", "queue-tick")
        m = self.line_of(out, "queue-tick")
        self.assertEqual((m.group(2), m.group(8)), ("0", "no"))
        self.log("queue-tick", [], raw=b"")
        rc, out = self.go("--tick", "queue-tick")
        m = self.line_of(out, "queue-tick")
        self.assertEqual((m.group(2), m.group(8)), ("0", "no"))

    def test_a_live_last_run_is_no(self):
        note = "already live: the last run is not a shadow run"
        for t in TICKS:
            self.log(t, [run_line(t, 8), run_line(t, 9), run_line(t, 10), run_line(t, 11, live=True)])
            rc, out = self.go("--tick", t)
            self.assertTrue(out[0].endswith("ready for the owner switch: no; " + note), (t, out[0]))
            m = self.line_of(out, t)
            self.assertEqual((m.group(3), m.group(8)), ("0", "no"), t)
            # a live run earlier in the log, shadow runs after: not live now
            self.log(t, [run_line(t, 7, live=True), run_line(t, 8), run_line(t, 9), run_line(t, 10)])
            rc, out = self.go("--tick", t)
            self.assertNotIn(note, out[0])
            self.assertEqual(self.line_of(out, t).group(8), "yes", t)


class Switch(Base):
    def test_switch_is_read_and_nothing_is_written(self):
        files = {"queue-tick": "queue-tick.send", "merge-failed": "merge-failed.apply", "release-tick": "release-tick.apply", "cut": "cut.apply"}
        for t in TICKS:
            self.log(t, [run_line(t, 8)])
        Path(self.sd, "queue-tick.send").write_text("x")
        os.mkdir(os.path.join(self.sd, "cut.apply"))                 # a folder is not a switch file
        os.symlink("queue-tick.send", os.path.join(self.sd, "release-tick.apply"))   # nor a symlink
        before = self.snap()
        rc, out = self.go()
        self.assertEqual(rc, 0)
        self.assertEqual(before, self.snap())
        got = {t: self.line_of(out, t).group(7) for t in TICKS}
        self.assertEqual(got["queue-tick"], "on")
        self.assertEqual(got["merge-failed"], "off")
        self.assertEqual(got["release-tick"], "off")
        self.assertEqual(got["cut"], "off")
        for t in TICKS:
            if t not in files:
                self.assertEqual(got[t], "typed in crontab: not read", t)
        Path(self.sd, "cut.apply").rmdir()
        Path(self.sd, "cut.apply").write_text("")
        rc, out = self.go("--tick", "cut")
        self.assertEqual(self.line_of(out, "cut").group(7), "on")

    def snap(self):
        res = {}
        for dp, dn, fn in os.walk(self.sd):
            for n in dn + fn:
                p = os.path.join(dp, n)
                st = os.lstat(p)
                h = ""
                if os.path.isfile(p) and not os.path.islink(p):
                    with open(p, "rb") as f:
                        h = hashlib.sha256(f.read()).hexdigest()
                res[p] = (st.st_mtime_ns, st.st_mode, h)
        return res


class Beat(Base):
    def beats(self, rows, raw=None, name="beats.jsonl"):
        p = os.path.join(self.sd, name)
        with open(p, "wb") as f:
            f.write(raw if raw is not None else "".join(json.dumps(r) + "\n" for r in rows).encode())
        return p

    def beat_of(self, *extra, tick="queue-tick"):
        self.log(tick, [run_line(tick, 8)])
        rc, out = self.go("--tick", tick, *extra)
        self.assertEqual(rc, 0, out)
        return self.line_of(out, tick).group(6)

    def test_beat_states(self):
        p = self.beats(name="good.jsonl", rows=[{"job": "queue_tick", "ts": NOW - 600, "result": "ok"}, {"job": "queue_tick", "ts": NOW - 7200, "result": "fail"}, {"job": "cut_run", "ts": NOW - 60, "result": "fail"}])
        self.assertEqual(self.beat_of("--beats", p), "ok(10m)")
        self.assertEqual(self.beat_of("--beats", p, tick="cut"), "fail(1m)")
        self.assertEqual(self.beat_of("--beats", p, tick="sweep-tick"), "none")
        # merge-failed reads the key the runner writes
        q = self.beats([{"job": "merge_failed_run", "ts": NOW - 120, "result": "ok"}, {"job": "merge_failed_tick", "ts": NOW - 60, "result": "fail"}])
        self.assertEqual(self.beat_of("--beats", q, tick="merge-failed"), "ok(2m)")
        # NOT CHECKED: no file given, no env, file missing, unreadable
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("BIFROST_HEARTBEATS", None)
            self.assertEqual(self.beat_of(), "NOT CHECKED")
        self.assertEqual(self.beat_of("--beats", os.path.join(self.sd, "nope")), "NOT CHECKED")
        self.assertEqual(self.beat_of("--beats", self.beats(None, raw=b'{"job": "queue_tick", "ts": NaN, "result": "ok"}\n')), "NOT CHECKED")
        self.assertEqual(self.beat_of("--beats", self.beats(None, raw=b"\xff\xfe\n")), "NOT CHECKED")
        self.assertEqual(self.beat_of("--beats", self.sd), "NOT CHECKED")
        # the env is the default
        with mock.patch.dict(os.environ, {"BIFROST_HEARTBEATS": p}):
            self.assertEqual(self.beat_of(), "ok(10m)")
        # a beat never changes ready: a failing beat and a yes
        self.log("queue-tick", [run_line("queue-tick", h) for h in (8, 9, 10)])
        rc, out = self.go("--tick", "queue-tick", "--beats", self.beats([{"job": "queue_tick", "ts": NOW - 5, "result": "fail"}]))
        self.assertEqual(self.line_of(out, "queue-tick").group(8), "yes")
        rc, out = self.go("--tick", "queue-tick", "--beats", os.path.join(self.sd, "nope"))
        self.assertEqual(self.line_of(out, "queue-tick").group(8), "yes")


class Evidence(Base):
    def test_evidence_file_only_for_yes_and_never_overwritten(self):
        ev = os.path.join(self.sd, "ev")
        os.mkdir(ev)
        self.log("queue-tick", [run_line("queue-tick", h) for h in (6, 7, 8, 9, 10)])
        self.log("cut", [run_line("cut", 8), run_line("cut", 9)])
        rc, out = self.go("--tick", "queue-tick", "--tick", "cut", "--evidence-dir", ev)
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.listdir(ev), ["queue-tick-evidence.txt"])
        text = Path(ev, "queue-tick-evidence.txt").read_text()
        lines = [x for x in text.split("\n") if x.strip()]
        self.assertEqual(lines[:3], [run_line("queue-tick", h) for h in (8, 9, 10)])
        self.assertEqual(lines[3], self.line_of(out, "queue-tick").string)
        self.assertEqual(len(lines), 4)
        # never overwritten: exit 2, the file is unchanged, the other ticks still print
        before = Path(ev, "queue-tick-evidence.txt").read_bytes()
        rc, out = self.go("--tick", "queue-tick", "--evidence-dir", ev)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: %s exists, not overwritten" % os.path.join(ev, "queue-tick-evidence.txt"), out)
        self.assertEqual(Path(ev, "queue-tick-evidence.txt").read_bytes(), before)
        self.assertEqual(sorted(os.listdir(ev)), ["queue-tick-evidence.txt"])      # no temporary file is left
        # a symlink in the way is "exists" too
        os.symlink("/nonexistent", os.path.join(ev, "cut-evidence.txt"))
        self.log("cut", [run_line("cut", h) for h in (8, 9, 10)])
        rc, out = self.go("--tick", "cut", "--evidence-dir", ev)
        self.assertEqual(rc, 2)
        self.assertTrue(os.path.islink(os.path.join(ev, "cut-evidence.txt")))
        # an evidence dir that is not a folder: 2, nothing printed as a report
        rc, out = self.go("--evidence-dir", os.path.join(self.sd, "nodir"))
        self.assertEqual(rc, 2)
        # the evidence file is what controls.py reads: at least 3 non-blank lines
        self.assertGreaterEqual(len(lines), 3)


class Exit(Base):
    def test_exit_codes(self):
        self.assertEqual(self.go()[0], 0)                                   # every tick no: still 0
        self.assertEqual(self.go("--tick", "nope")[0], 2)
        self.assertEqual(self.go("--window", "0")[0], 2)
        self.assertEqual(self.go("--window", "x")[0], 2)
        self.assertEqual(self.go("--bogus")[0], 2)
        self.assertEqual(self.go(state=os.path.join(self.sd, "nodir"))[0], 2)
        f = os.path.join(self.sd, "afile")
        Path(f).write_text("x")
        self.assertEqual(self.go(state=f)[0], 2)
        self.assertEqual(tool().main([], lambda x: None, NOW), 2)           # --state-dir is needed
        for t in TICKS:
            self.log(t, [run_line(t, 8), run_line(t, 9), run_line(t, 10)])
        self.assertEqual(self.go()[0], 0)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "shadow_report.py"), "--state-dir", self.sd], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len([x for x in r.stdout.split("\n") if x.startswith("shadow-report ")]), 10)
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "shadow_report.py"), "--state-dir", self.sd, "--tick", "x"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)


class Hostile(Base):
    def check(self, tick, reason_part=None):
        rc, out = self.go("--tick", tick)
        self.assertIn(rc, (0, 2))
        m = self.line_of(out, tick)
        self.assertEqual((m.group(2), m.group(8)), ("0", "no"), out)
        nc = [x for x in out if x.startswith("NOT CHECKED: %s: " % tick)]
        self.assertEqual(len(nc), 1, out)
        for x in out:
            self.assertTrue(x.startswith("shadow-report ") or x.startswith("NOT CHECKED: "), x)
            self.assertTrue(x.isprintable(), repr(x))
        return out

    def test_hostile_logs_are_not_checked_not_a_traceback(self):
        t = "queue-tick"
        p = os.path.join(self.logs, LOGS[t])
        os.mkfifo(p)
        self.check(t)                                   # a fifo: never opened blocking
        os.unlink(p)
        os.mkdir(p)
        self.check(t)
        os.rmdir(p)
        real = os.path.join(self.sd, "real.out")
        Path(real).write_text(run_line(t) + "\n")
        os.symlink(real, p)
        self.check(t)
        os.unlink(p)
        self.log(t, None, raw=run_line(t, 5).encode() + b"\n\xff\xfe\xc3\x28\n" + run_line(t, 6).encode() + b"\n")
        self.check(t)                                   # bad UTF-8
        self.log(t, None, raw=b"x" * 1000000 + b"\n")   # one 1 MB line, no run
        rc, out = self.go("--tick", t)
        self.assertEqual(self.line_of(out, t).group(2), "0")
        self.assertTrue(all(len(x) < 1000 for x in out))
        # a 70 MB file: only the last 1 MiB is read; the old runs are not seen, the new ones are
        self.log(t, None, raw=b"")
        with open(p, "wb") as f:
            f.write((run_line(t, 1) + "\n").encode())
            f.truncate(70 * 1024 * 1024)
            f.seek(0, 2)
            f.write(b"\n" + b"\n".join(run_line(t, h).encode() for h in (8, 9, 10)) + b"\n")
        rc, out = self.go("--tick", t)
        m = self.line_of(out, t)
        self.assertEqual((m.group(2), m.group(3), m.group(8)), ("3", "3", "yes"), out)
        # a lone surrogate (as the bytes of CESU) and control characters are never printed raw
        self.log(t, None, raw=b"\xed\xa0\x80\n")
        self.check(t)
        forged = "queue-tick-run 2026-12-03 10:00\rshadow-report cut runs=9 exit=0 mode=dry"
        self.log(t, [forged, "queue-tick-run \x1b[31m2026-12-03 10:00\x00 exit=0 mode=dry", run_line(t, 11)])
        rc, out = self.go("--tick", t)
        self.assertEqual(len(out), 2, out)
        for x in out:
            self.assertTrue(x.isprintable(), repr(x))
        self.assertEqual(len([x for x in out if x.startswith("shadow-report cut")]), 0)
        # a log line with the words of a report cannot forge a report line in the evidence file either
        ev = os.path.join(self.sd, "ev")
        os.mkdir(ev)
        self.log(t, ["shadow-report cut runs=99 ready for the owner switch: yes", run_line(t, 8), run_line(t, 9), run_line(t, 10)])
        self.go("--tick", t, "--evidence-dir", ev)
        for x in Path(ev, "queue-tick-evidence.txt").read_text().split("\n"):
            self.assertFalse(x.startswith("shadow-report cut"))
        # a hostile beat file: fifo, symlink, huge nested json, NaN
        b = os.path.join(self.sd, "beats.fifo")
        os.mkfifo(b)
        self.log(t, [run_line(t, 8)])
        rc, out = self.go("--tick", t, "--beats", b)
        self.assertEqual(self.line_of(out, t).group(6), "NOT CHECKED")
        good = os.path.join(self.sd, "good.jsonl")
        Path(good).write_text(json.dumps({"job": "queue_tick", "ts": NOW - 60, "result": "ok"}) + "\n")
        link = os.path.join(self.sd, "beats.link")
        os.symlink(good, link)
        rc, out = self.go("--tick", t, "--beats", link)
        self.assertEqual(self.line_of(out, t).group(6), "NOT CHECKED")
        nest = os.path.join(self.sd, "nest.jsonl")
        Path(nest).write_text('{"job": "queue_tick", "ts": ' + "[" * 5000 + "]" * 5000 + "}\n")
        rc, out = self.go("--tick", t, "--beats", nest)
        self.assertEqual(self.line_of(out, t).group(6), "NOT CHECKED")

    def test_interrupts_propagate(self):
        self.log("queue-tick", [run_line("queue-tick")])
        for exc in (KeyboardInterrupt, SystemExit):
            with mock.patch("os.open", side_effect=exc):
                with self.assertRaises(exc):
                    self.go("--tick", "queue-tick")
        good = os.path.join(self.sd, "good.jsonl")
        Path(good).write_text(json.dumps({"job": "queue_tick", "ts": NOW - 60, "result": "ok"}) + "\n")
        for exc in (KeyboardInterrupt, SystemExit):
            with mock.patch("bifrost.heartbeat.last", side_effect=exc):
                with self.assertRaises(exc):
                    self.go("--tick", "queue-tick", "--beats", good)


class Pure(Base):
    def test_no_outside_call_is_made(self):
        src = Path(ROOT, "tools", "shadow_report.py").read_text()
        for word in ("import subprocess", "import socket", "import urllib", "import requests", "import datetime", "time.time(", "time.sleep", "os.system", "os.popen", "Popen", "import kv", "import dume"):
            self.assertNotIn(word, src, word)
        self.log("queue-tick", [run_line("queue-tick", h) for h in (8, 9, 10)])
        boom = mock.Mock(side_effect=AssertionError("outside call"))
        with mock.patch("subprocess.run", boom), mock.patch("subprocess.Popen", boom), mock.patch("socket.socket", boom), \
                mock.patch("socket.create_connection", boom), mock.patch("time.time", boom), mock.patch("os.system", boom), \
                mock.patch("urllib.request.urlopen", boom):
            rc, out = self.go("--tick", "queue-tick")
        self.assertEqual(rc, 0)
        self.assertEqual(boom.call_count, 0)
        # no file is made, touched or removed without --evidence-dir
        self.assertEqual(sorted(os.listdir(self.sd)), ["logs"])
        self.assertEqual(os.listdir(self.logs), ["queue-tick.out"])


class Doc(unittest.TestCase):
    def test_install_doc_says_the_five_things(self):
        text = Path(ROOT, "docs", "shadow-report-install.md").read_text()
        self.assertIn("python3 tools/shadow_report.py --state-dir", text)                      # 1 the command
        for t in TICKS:                                                                          # 2 the 9 profiles with their clean rule
            self.assertIn("`%s`" % t, text)
        self.assertGreaterEqual(text.count("clean ="), 9)
        self.assertIn("evidence, not the owner's go", text)                                     # 3
        self.assertIn("no cron line", text)                                                     # 4
        self.assertIn("a person runs it before an owner switch", text)
        self.assertIn("the owner switch stays off", text)                                       # 5
        self.assertIn("NOT CHECKED", text)


if __name__ == "__main__":
    unittest.main()
