"""Row 1996 (G11, N2a): tools/sweep_events.py makes the sweep-events.json file that tools/sweep_tick.py --events reads (the stage clocks), from the KV rows and the engine stage event log.
Everything is injected: a stub KV, a stub event store, a temp folder. No live KV, no stream, no GitHub, no crontab, no real clock. No test is skipped."""
import datetime
import importlib
import json
import os
import stat
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import heartbeat, kv_ledger  # noqa: E402
import sweep_tick  # noqa: E402



def slurp(path):
    with open(path) as f:
        return f.read()


CLOCKS = json.loads(slurp(os.path.join(ROOT, "engine", "rules", "sweep.json")))["clocks"]
H = 3600


def tool():
    return importlib.import_module("sweep_events")


class Store:
    """The stage event log: read_all() -> [(subject, bytes)]."""
    def __init__(self, events=(), raw=None, boom=None):
        self.events, self.raw, self.boom = list(events), raw, boom

    def read_all(self):
        if self.boom is not None:
            raise self.boom
        if self.raw is not None:
            return list(self.raw)
        return [("ENGINE_EVENTS.stage.%s" % e["ticket"], json.dumps(e).encode()) for e in self.events]


class StrayWrite(BaseException):
    """Row 2168: not an Exception, so main's except Exception cannot swallow a stray write: the test fails."""


class KV:
    """A stand-in for the opened KVLedger. move and every write raise: the tool is read only."""
    def __init__(self, rows, failed=(), boom=None):
        self.r, self.failed, self.boom = rows, list(failed), boom
        self.closed = 0
        self.calls = []

    def rows(self):
        if self.boom is not None:
            raise self.boom
        return self.r

    def failed_lines(self):
        return list(self.failed)

    def close(self):
        self.closed += 1

    def move(self, *a, **k):
        self.calls.append("move")
        raise StrayWrite("the tool is read only")

    def _write(self, *a, **k):
        self.calls.append("write")
        raise StrayWrite("the tool is read only")

    put = update = create = delete = guard = _write


_rev = [0]


def ev(ticket, frm, to, ts, actor="lead", **kw):
    _rev[0] += 1
    e = {"ticket": str(ticket), "from": frm, "to": to, "ts": ts, "actor": actor, "role": None, "basis": "ledger write rev %d" % _rev[0], "pr": None, "source_rev": _rev[0]}
    e.update(kw)
    return e


def row(stage, **kw):
    r = {"stage": stage, "stage_numbering": 2}
    r.update(kw)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.out_path = os.path.join(self.dir, "sweep-events.json")
        self.lines = []

    def run_tool(self, rows, events=(), *args, kv=None, store=None, write=True, out_path=None, **kw):
        self.kv = kv or KV(rows)
        argv = ["--out", out_path or self.out_path] + (["--write"] if write else []) + list(args)
        return tool().main(argv, out=self.lines.append, opener=lambda by: self.kv, reader=lambda: store or Store(events), **kw)

    def written(self):
        with open(self.out_path) as f:
            return [{k: v for k, v in e.items() if k not in ("entered", "written")} for e in json.load(f)]      # row 2168: the file also carries entered and written


class Entries(Base):
    def test_each_stage_gets_one_clock_entry_the_sweep_reads(self):
        rows = {"10": row(1), "20": row(2), "30": row(3, sub_state="qa"), "40": row(4, sub_state="ready_to_merge"), "50": row(5), "60": row(0), "70": row(6)}   # old-numbered 6/7/8 written as the new 4/5/6 (the old numbers are refused)
        events = [ev(10, 0, 1, 1000), ev(20, 1, 2, 2000), ev(30, 2, 3, 3000), ev(40, 3, 4, 4000), ev(50, 4, 5, 5000), ev(60, None, 0, 6000), ev(999, 0, 2, 7000)]
        rc = self.run_tool(rows, events)
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(self.written(), [
            {"ticket": "10", "event": CLOCKS["1"][0], "ts": 1000},
            {"ticket": "20", "event": CLOCKS["2"][0], "ts": 2000},
            {"ticket": "30", "event": CLOCKS["3"][0], "ts": 3000},
            {"ticket": "40", "event": CLOCKS["4"][0], "ts": 4000},
            {"ticket": "50", "event": CLOCKS["5"][0], "ts": 5000}])
        got, bad = sweep_tick.events_from_file(self.out_path)
        self.assertEqual(bad, [])
        self.assertEqual(sorted(got), ["10", "20", "30", "40", "50"])
        self.assertEqual(self.lines[-1], "sweep_events tickets=7 entries=5 not_checked=0 written=%s" % self.out_path)
        self.assertEqual(self.kv.closed, 1)

    def test_a_move_inside_an_engine_stage_does_not_restart_the_clock(self):
        rows = {"10": row(3, sub_state="qa"), "20": row(3, sub_state="qa")}
        # ticket 10: moves 3 > 4 > 5 are OLD numbers (all engine stage 3), written before the renumber event; the row is stage 3 on the new numbers
        events = [ev(10, 2, 3, 100), ev(10, 3, 4, 200), ev(10, 4, 5, 300), ev(10, 5, 3, 400, actor="stage-renumber"),
                  ev(20, 2, 3, 100), ev(20, 3, 2, 200), ev(20, 2, 3, 500)]      # a return to Build and back is a new entry
        self.assertEqual(self.run_tool(rows, events), 0, self.lines)
        self.assertEqual(self.written(), [{"ticket": "10", "event": CLOCKS["3"][0], "ts": 100}, {"ticket": "20", "event": CLOCKS["3"][0], "ts": 500}])

    def test_log_and_row_that_disagree_are_not_checked(self):
        rows = {"10": row(2), "11": row(2), "12": row(2), "13": row(2), "14": row(0), "15": row(4, sub_state="bogus"), "16": row(2)}
        events = [ev(10, 1, 3, 100),            # the log says engine 3, the row says 2
                  ev(12, 1, 9, 100),            # a stage outside the map
                  ev(13, 0, 1, 50), ev(13, 1, 2, 100),
                  ev(14, None, 0, 100), ev(16, 1, 2, 150)]
        kv = KV(rows, failed=["NOT CHECKED: read of ticket 77 failed: TimeoutError"])
        rc = self.run_tool(rows, events, kv=kv)
        self.assertEqual(rc, 2)
        self.assertEqual(self.written(), [{"ticket": "13", "event": CLOCKS["2"][0], "ts": 100}, {"ticket": "16", "event": CLOCKS["2"][0], "ts": 150}])
        self.assertIn("NOT CHECKED: ticket 10: the stage log says stage 3, the row says stage 2", self.lines)
        self.assertIn("NOT CHECKED: ticket 11: no stage event", self.lines)
        self.assertIn("NOT CHECKED: ticket 12: an event has a stage outside the map", self.lines)
        self.assertFalse([l for l in self.lines if "ticket 14" in l])      # stage 0: no entry, no line
        self.assertEqual(len([l for l in self.lines if l.startswith("NOT CHECKED: ticket 15")]), 1)      # outside the stage rules, as the sweep lists it
        self.assertIn("NOT CHECKED: read of ticket 77 failed: TimeoutError", self.lines)
        self.assertEqual(self.lines[-1], "sweep_events tickets=7 entries=2 not_checked=5 written=%s" % self.out_path)


class Rework(Base):
    def test_4r_clock_comes_from_merge_failed_seen_or_is_not_checked(self):
        at = "2026-12-01T10:00:00+04:00"
        want = int(datetime.datetime(2026, 12, 1, 6, 0, tzinfo=datetime.timezone.utc).timestamp())
        rows = {"10": row(4, sub_state="rework", merge_failed_seen={"at": at}),
                "11": row(4, sub_state="rework", rework_job={"id": 1}),
                "12": row(4, sub_state="rework", merge_failed_seen={"at": "2026-12-01T10:00:00"}),
                "13": row(4, sub_state="rework", merge_failed_seen={"at": "yesterday"}),
                "14": row(4, sub_state="rework", merge_failed_seen={"at": 12345}),
                "15": row(4, sub_state="rework", merge_failed_seen="x")}
        events = [ev(10, 3, 4, 1), ev(11, 3, 4, 1)]      # the log is not the source of the 4R clock
        self.assertEqual(self.run_tool(rows, events), 2)
        self.assertEqual(self.written(), [{"ticket": "10", "event": "MERGE_FAILED", "ts": want}])
        self.assertIn("NOT CHECKED: ticket 11: no merge_failed_seen.at on the row", self.lines)
        self.assertIn("NOT CHECKED: ticket 12: merge_failed_seen.at has no offset or does not parse", self.lines)
        self.assertIn("NOT CHECKED: ticket 13: merge_failed_seen.at has no offset or does not parse", self.lines)
        self.assertIn("NOT CHECKED: ticket 14: merge_failed_seen.at has no offset or does not parse", self.lines)
        self.assertIn("NOT CHECKED: ticket 15: no merge_failed_seen.at on the row", self.lines)
        self.assertEqual(self.lines[-1], "sweep_events tickets=6 entries=1 not_checked=5 written=%s" % self.out_path)


    def test_a_row_with_both_a_rework_job_and_merge_failed_seen_is_not_checked(self):
        rows = {"10": row(4, sub_state="rework", rework_job={"id": 1, "opened_at": "2026-12-03T10:00:00+04:00"}, merge_failed_seen={"at": "2026-12-01T10:00:00+04:00"})}
        self.assertEqual(self.run_tool(rows, [ev(10, 3, 4, 1)]), 2)
        self.assertEqual(self.written(), [])
        self.assertIn("NOT CHECKED: ticket 10: the row holds both rework_job and merge_failed_seen, the failure time is not known", self.lines)


class Renumber(Base):
    def test_a_renumber_event_is_not_a_clock_and_old_events_use_old_numbers(self):
        rows = {"10": row(4, sub_state="ready_to_merge", stage_numbering=2),      # was KV 6 (engine 4)
                "20": row(3, sub_state="qa", stage_numbering=2),                  # was KV 3 then KV 5 (both engine 3); new 5 would be Merged
                "30": row(5, stage_numbering=2),                                  # a move after the renumber is read with the new numbers
                "40": row(3, sub_state="qa", stage_numbering=2)}                  # only a renumber event: no clock
        events = [ev(10, 2, 3, 100), ev(10, 5, 6, 200), ev(10, 6, 4, 300, actor="stage-renumber"),
                  ev(20, 2, 3, 100), ev(20, 3, 5, 200), ev(20, 5, 3, 300, actor="stage-renumber"),
                  ev(30, 6, 4, 100, actor="stage-renumber"), ev(30, 4, 5, 400, actor="stage-mover"),
                  ev(40, 3, 3, 100, actor="stage-renumber")]
        self.assertEqual(self.run_tool(rows, events), 2)
        self.assertEqual(self.written(), [{"ticket": "10", "event": CLOCKS["4"][0], "ts": 200}, {"ticket": "20", "event": CLOCKS["3"][0], "ts": 100}, {"ticket": "30", "event": CLOCKS["5"][0], "ts": 400}])
        self.assertIn("NOT CHECKED: ticket 40: no stage event", self.lines)


class Output(Base):
    def test_dry_writes_nothing_and_write_is_atomic(self):
        rows = {"10": row(2)}
        events = [ev(10, 1, 2, 700)]
        self.assertEqual(self.run_tool(rows, events, write=False), 0)
        self.assertEqual(os.listdir(self.dir), [])
        self.assertEqual(self.lines[-1], "sweep_events tickets=1 entries=1 not_checked=0 written=-")
        with open(self.out_path, "w") as f:
            f.write("old")
        calls = []
        real = os.replace

        def spy(a, b, *x, **k):
            calls.append((a, b, os.path.dirname(a) == os.path.dirname(b), stat.S_IMODE(os.stat(a).st_mode)))
            return real(a, b, *x, **k)
        with mock.patch("os.replace", spy):
            self.assertEqual(self.run_tool(rows, events), 0)
        self.assertEqual(calls, [(calls[0][0], self.out_path, True, 0o600)])
        self.assertEqual(stat.S_IMODE(os.stat(self.out_path).st_mode), 0o600)
        self.assertEqual(os.listdir(self.dir), ["sweep-events.json"])
        self.assertEqual(self.written(), [{"ticket": "10", "event": CLOCKS["2"][0], "ts": 700}])
        # a replace that fails keeps the old file and leaves no temp file
        before = slurp(self.out_path)
        with mock.patch("os.replace", side_effect=OSError("disk")):
            self.assertEqual(self.run_tool(rows, [ev(10, 1, 2, 999)]), 2)
        self.assertEqual(slurp(self.out_path), before)
        self.assertEqual(os.listdir(self.dir), ["sweep-events.json"])
        # an --out that is a link, a folder, a FIFO or a device is REFUSED, dry too
        target = os.path.join(self.dir, "target")
        with open(target, "w"):
            pass
        link = os.path.join(self.dir, "link")
        os.symlink(target, link)
        folder = os.path.join(self.dir, "folder")
        os.mkdir(folder)
        fifo = os.path.join(self.dir, "fifo")
        os.mkfifo(fifo)
        for p in (link, folder, fifo, "/dev/null"):
            for w in (False, True):
                self.lines.clear()
                self.assertEqual(self.run_tool(rows, events, out_path=p, write=w), 2, p)
                self.assertEqual(self.lines[0], "REFUSED: --out %s exists and is not a regular file" % p)
        self.assertEqual(os.path.getsize(target), 0)
        self.assertEqual(os.listdir(folder), [])

    def test_unreadable_log_or_kv_keeps_the_old_file(self):
        rows = {"10": row(2)}
        with open(self.out_path, "w") as f:
            f.write("OLD")
        os.utime(self.out_path, (5, 5))
        bad_reads = [Store(boom=RuntimeError("stream gone")), Store(raw=[("s", b"not json")]), Store(raw=[("s", b'{"ticket": "1"}')])]
        for st in bad_reads:
            self.lines.clear()
            self.assertEqual(self.run_tool(rows, store=st), 2)
            nc = [l for l in self.lines if l.startswith("NOT CHECKED")]
            self.assertEqual(len(nc), 1, self.lines)
            self.assertTrue(nc[0].startswith("NOT CHECKED: the stage event log could not be read (") and nc[0].endswith("), nothing written"), nc)
            self.assertEqual((slurp(self.out_path), os.stat(self.out_path).st_mtime > 5), ("[]\n", True))      # row 2168: the old clocks are emptied, never kept
        self.lines.clear()
        self.assertEqual(self.run_tool(rows, kv=KV(rows, boom=kv_ledger.NotChecked("NOT CHECKED: keys"))), 2)
        self.assertEqual(slurp(self.out_path), "[]\n")
        for opener in (lambda by: None, mock.Mock(side_effect=RuntimeError("nats down"))):
            self.lines.clear()
            rc = tool().main(["--out", self.out_path, "--write"], out=self.lines.append, opener=opener, reader=lambda: Store([ev(10, 1, 2, 5)]))
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: the KV could not be opened, nothing written", self.lines)
            self.assertEqual(slurp(self.out_path), "[]\n")
        self.assertEqual(os.listdir(self.dir), ["sweep-events.json"])
        # a reader that cannot even be made
        self.lines.clear()
        rc = tool().main(["--out", self.out_path, "--write"], out=self.lines.append, opener=lambda by: KV(rows), reader=mock.Mock(side_effect=ImportError("nats")))
        self.assertEqual(rc, 2)
        self.assertEqual(slurp(self.out_path), "[]\n")
        # a bad argument is exit 2
        self.assertEqual(tool().main(["--bogus"], out=self.lines.append), 2)
        self.assertEqual(tool().main([], out=self.lines.append), 2)


class Hostile(Base):
    def test_hostile_events_are_not_checked_and_interrupts_propagate(self):
        evil = "9\nsweep_events tickets=1 entries=1 not_checked=0 written=-\ud800"
        bare = "7\n\x1b[31m\ud802"      # a ticket with no event: its NOT CHECKED line carries the text
        rows = {"10": row(2), "11": row(2), "12": row(2), evil: row(2), bare: row(2)}
        events = [ev(10, 1, 2, 10 ** 30), ev(11, 1, 2, 100, basis={"a": [{"b": [1, 2, {"c": None}]}]}), ev(12, 1, 2, 5, role=["x"], pr="no"),
                  ev(evil, 1, 2, 100), ev("1\x00\ud801", 1, 2, 100)]
        events += [ev(5000 + i % 900, 1, 2, 100 + i) for i in range(100000)]
        t0 = time.time()
        rc = self.run_tool(rows, events)
        self.assertLess(time.time() - t0, 60)
        self.assertEqual(rc, 2)
        self.assertEqual(self.kv.calls, [])
        got = {e["ticket"] for e in self.written()}
        self.assertEqual(got, {"11", "12", evil})
        for l in self.lines:
            self.assertNotIn("\n", l)
            self.assertFalse([c for c in l if ord(c) < 32 or 0xd800 <= ord(c) < 0xe000], l)
            l.encode("utf-8")
        self.assertEqual(len([l for l in self.lines if l.startswith("sweep_events ")]), 1)
        self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") for l in self.lines))
        self.assertIn("NOT CHECKED: ticket 7\\x0a\\x1b[31m\\ud802: no stage event", self.lines)
        # a bool, a negative or a float time in the log: the whole log is NOT CHECKED, the old file stays
        for bad in (True, -5, 1.5, "7"):
            self.lines.clear()
            with open(self.out_path, "w") as f:
                f.write("OLD")
            self.assertEqual(self.run_tool(rows, [ev(10, 1, 2, bad)]), 2)
            self.assertEqual(slurp(self.out_path), "[]\n")
        # interrupts propagate, the KV is closed
        for exc in (KeyboardInterrupt(), SystemExit(3)):
            with self.assertRaises(type(exc)):
                self.run_tool(rows, store=Store(boom=exc))
            with self.assertRaises(type(exc)):
                self.run_tool(rows, kv=KV(rows, boom=exc))
            with self.assertRaises(type(exc)):
                tool().main(["--out", self.out_path], out=self.lines.append, opener=mock.Mock(side_effect=exc), reader=lambda: Store())
        self.assertEqual(self.kv.closed, 1)


class Chain(Base):
    def test_sweep_tick_reads_the_file_and_a_stale_file_is_safe(self):
        now = 1_000_000
        rows = {"10": row(2)}
        self.assertEqual(self.run_tool(rows, [ev(10, 1, 2, now - 2 * H - 5)]), 0)
        got, bad = sweep_tick.events_from_file(self.out_path)
        self.assertEqual((bad, len(got["10"])), ([], 1))

        class SKV:
            def __init__(self, r):
                self.r, self.guard, self.b, self.by, self.log_path = r, object(), object(), "sweep-tick", None

            def rows(self):
                return self.r

            def failed_lines(self):
                return []

            def close(self):
                pass

        def sweep(r):
            lines = []
            sd = os.path.join(self.dir, "state")
            os.makedirs(sd, exist_ok=True)
            rc = sweep_tick.main(["--state-dir", sd, "--events", self.out_path], opener=lambda by: SKV(r), gather=lambda n, t: {"x": 1}, verify=lambda n, t, d: True, now=now, out=lines.append, env={})
            return rc, lines
        rc, lines = sweep({"10": row(2)})
        self.assertEqual(rc, 0, lines)
        self.assertTrue(any(l.startswith("sweep 10 stage 2 hour 2 rung ") for l in lines), lines)
        rc, lines = sweep({"10": row(3, sub_state="qa")})      # the ticket moved since the file was made
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 10: no stage clock start for stage 3", lines)
        self.assertFalse([l for l in lines if l.startswith("sweep 10 stage")])


class Cron(Base):
    def test_jobs_key_beat_and_print_cron(self):
        self.assertEqual(heartbeat.JOBS["sweep_events"], dict(interval=3600, at="12 *", tz="UTC", schedule="hourly at minute 12"))
        mod = tool()
        beats = os.path.join(self.dir, "beats.jsonl")
        calls = []
        with mock.patch.object(heartbeat, "run_exit1_ok", lambda job, fn, path, **k: calls.append((job, fn, path)) or 0), mock.patch.object(sys, "argv", ["sweep_events.py", "--out", os.path.join(self.dir, "o.json"), "--write"]), mock.patch.object(sys, "exit", lambda c: calls.append(("exit", c))), mock.patch.dict(os.environ, {"BIFROST_HEARTBEATS": beats}):
            import runpy
            runpy.run_path(os.path.join(ROOT, "tools", "sweep_events.py"), run_name="__main__")
        self.assertEqual(calls[0][0], "sweep_events")
        self.assertEqual(calls[0][2], beats)
        self.assertEqual(calls[1], ("exit", 0))
        d = "/st ate"
        out = []
        rc = mod.main(["--print-cron", "--state-dir", d, "--python", "/usr/bin/py", "--checkout", "/co"], out=out.append)
        self.assertEqual(rc, 0)
        self.assertEqual(out, ["# once, by hand, before installing the line below: mkdir -p '/st ate/logs'",
                               "12 * * * * timeout -k 10 300 flock -n '/st ate/sweep-events.cron.lock' /usr/bin/py /co/tools/sweep_events.py --out '/st ate/sweep-events.json' --write >> '/st ate/logs/sweep-events.out' 2>&1"])
        out = []
        mod.main(["--print-cron", "--state-dir", "/s"], out=out.append)
        self.assertEqual(len(out), 2)
        self.assertTrue(out[1].startswith("12 * * * * timeout -k 10 300 flock -n /s/sweep-events.cron.lock python3 "))
        self.assertTrue(out[1].endswith(" --out /s/sweep-events.json --write >> /s/logs/sweep-events.out 2>&1"))
        self.assertNotIn("--apply", out[1])
        self.assertFalse(os.path.exists("/s"))


if __name__ == "__main__":
    unittest.main()
