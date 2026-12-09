"""Defect 2168: tools/sweep_events.py and the sweep reader. A stale clock file (a failed event-log read keeps the old one) is told by the reader through entered and written, a dry run must not beat the cron heartbeat, and hostile events and keys are NOT CHECKED. Stub KV, stub event store, tmp dirs only: no live KV, no stream, no cron."""
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from bifrost import heartbeat, kv_ledger, stage_events_store  # noqa: E402
import sweep_tick  # noqa: E402
import build_results  # noqa: E402
from tests import test_g11_v1_n2a_sweep_events as N  # noqa: E402

H = 3600
NOW = 1_000_000


class StrayWrite(BaseException):
    """Not an Exception: main's except Exception cannot swallow a stray write, the test fails."""


class KV(N.KV):
    """The producer tests' stub KV, but a write raises StrayWrite (the old stub's AssertionError was swallowed by main)."""
    def move(self, *a, **k):
        self.calls.append("move")
        raise StrayWrite("the tool is read only")

    def _write(self, *a, **k):
        self.calls.append("write")
        raise StrayWrite("the tool is read only")

    put = update = create = delete = guard = _write


class Base(N.Base):
    """The stub store and helpers of the producer's own tests; the stub KV is replaced by the one above here."""

    def setUp(self):
        super().setUp()
        p = mock.patch.object(N, "KV", KV)
        p.start()
        self.addCleanup(p.stop)

    def sweep(self, rows):
        class SKV:
            def __init__(s, r):
                s.r, s.guard, s.b, s.by, s.log_path = r, object(), object(), "sweep-tick", None

            def rows(s):
                return s.r

            def failed_lines(s):
                return []

            def close(s):
                pass
        lines = []
        sd = os.path.join(self.dir, "state")
        os.makedirs(sd, exist_ok=True)
        rc = sweep_tick.main(["--state-dir", sd, "--events", self.out_path], opener=lambda by: SKV(rows), gather=lambda n, t: {"x": 1}, verify=lambda n, t, d: True, now=NOW, out=lines.append, env={})
        return rc, lines


class Defect2168(Base):
    def test_a_stale_file_after_reentry_is_not_checked(self):
        rows = {"10": N.row(3, sub_state="qa", entered=NOW - 10 * H)}
        self.assertEqual(self.run_tool(rows, [N.ev(10, 2, 3, NOW - 10 * H)], clock=lambda: NOW - 10 * H + 60), 0, self.lines)
        with open(self.out_path) as f:
            first = json.load(f)
        self.assertEqual([(e["ticket"], e["ts"], e["entered"], e["written"]) for e in first], [("10", NOW - 10 * H, NOW - 10 * H, NOW - 10 * H + 60)])
        rc, lines = self.sweep(rows)      # run 1 was right: the ticket has been in QA for 10 hours
        self.assertTrue(any(l.startswith("sweep 10 stage 3 hour 10 ") for l in lines), lines)
        # the ticket went back to Build and into QA again 5 minutes ago; the log is down for the next run
        self.lines.clear()
        self.assertEqual(self.run_tool(rows, store=N.Store(boom=RuntimeError("down")), clock=lambda: NOW), 2)
        with open(self.out_path) as f:
            self.assertEqual(json.load(f), first)      # the old file is kept as it was: the READER tells it is old
        rows = {"10": N.row(3, sub_state="qa", entered=NOW - 300)}
        rc, lines = self.sweep(rows)
        self.assertEqual(rc, 2, lines)
        self.assertFalse([l for l in lines if l.startswith("sweep 10 stage")], lines)
        self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") for l in lines), lines)
        self.assertFalse([l for l in lines if "escalat" in l.lower()], lines)

    def test_every_written_entry_carries_entered_equal_ts_and_an_int_written(self):
        rows = {"10": N.row(2), "11": N.row(3)}
        self.assertEqual(self.run_tool(rows, [N.ev(10, 1, 2, NOW - 100), N.ev(11, 2, 3, NOW - 50)], clock=lambda: NOW), 0, self.lines)
        with open(self.out_path) as f:
            got = json.load(f)
        self.assertTrue(got)
        for e in got:
            self.assertEqual(e["entered"], e["ts"])
            self.assertIsInstance(e["written"], int)

    def beats(self, argv):
        path = os.path.join(self.dir, "beats-%d.jsonl" % len(os.listdir(self.dir)))
        rows = {"10": N.row(2)}
        kv, store = N.KV(rows), N.Store([N.ev(10, 1, 2, NOW - 100)])
        with mock.patch.object(kv_ledger, "cli_open", lambda by: kv), mock.patch.object(stage_events_store, "open_reader", lambda: store), \
                mock.patch.object(sys, "argv", ["sweep_events.py"] + argv), mock.patch.object(sys, "exit", lambda c: None), mock.patch.dict(os.environ, {"BIFROST_HEARTBEATS": path}), mock.patch("builtins.print"):
            runpy.run_path(os.path.join(ROOT, "tools", "sweep_events.py"), run_name="__main__")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(l) for l in f if l.strip()]

    def test_a_dry_run_appends_no_heartbeat(self):
        self.assertEqual(self.beats(["--out", self.out_path]), [], "a dry run beat the cron")
        got = self.beats(["--out", os.path.join(self.dir, "w.json"), "--write"])
        self.assertEqual([(b["job"], b["result"]) for b in got], [("sweep_events", "ok")])      # only a real write run is the cron's liveness

    def test_hostile_ts_content_and_keys_are_not_checked(self):
        with self.subTest("ts below 1"):
            rows = {"10": N.row(2), "11": N.row(2)}
            self.lines.clear()
            self.assertEqual(self.run_tool(rows, [N.ev(10, 1, 2, 0), N.ev(11, 1, 2, 100)]), 2)
            self.assertEqual([e["ticket"] for e in self.written()], ["11"])
            self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") for l in self.lines), self.lines)
        for stage in (2, 3):
            with self.subTest("one source_rev, two contents, row at stage %d" % stage):
                a, b = N.ev(10, 1, stage, 100), N.ev(10, 1, stage, 200)      # both say the row's stage: the first is the one read_events keeps, so only the conflict check makes this NOT CHECKED
                b["source_rev"] = a["source_rev"]
                rows = {"10": N.row(stage, sub_state="qa") if stage == 3 else N.row(stage), "11": N.row(2)}
                self.lines.clear()
                self.assertEqual(self.run_tool(rows, [a, b, N.ev(11, 1, 2, 100)]), 2)
                self.assertEqual([e["ticket"] for e in self.written()], ["11"])
                self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") for l in self.lines), self.lines)
        with self.subTest("an int row key"):
            rows = {12: N.row(2), "10": N.row(2)}
            self.lines.clear()
            self.assertEqual(self.run_tool(rows, [N.ev(10, 1, 2, 100)]), 2)
            self.assertEqual([e["ticket"] for e in self.written()], ["10"])
            self.assertTrue(any(l.startswith("NOT CHECKED: ticket 12:") for l in self.lines), self.lines)
        with self.subTest("a raw line over 8388608 bytes"):
            big = json.dumps(N.ev(10, 1, 2, 100, basis="x" * 8388608)).encode()
            self.lines.clear()
            self.assertEqual(self.run_tool({"10": N.row(2)}, store=N.Store(raw=[("ENGINE_EVENTS.stage.10", big)])), 2)
            self.assertTrue(any(l.startswith("NOT CHECKED:") for l in self.lines), self.lines)

    def test_a_stray_write_fails_the_suite(self):
        kv = KV({"10": N.row(2)})
        for name in ("move", "put", "update", "create", "delete", "guard"):
            with self.assertRaises(BaseException) as c:
                getattr(kv, name)()
            self.assertFalse(isinstance(c.exception, Exception), name)      # main catches Exception: a stray write must not be swallowed
        self.assertEqual(kv.calls, ["move"] + ["write"] * 5)

        class Stray(KV):
            def rows(self):
                self.move("10")
                return self.r
        with self.assertRaises(BaseException) as c:
            N_main = __import__("sweep_events").main
            N_main(["--out", self.out_path, "--write"], out=self.lines.append, opener=lambda by: Stray({"10": N.row(2)}), reader=lambda: N.Store())
        self.assertFalse(isinstance(c.exception, Exception))

    def sweep_err(self, rows):
        import io
        buf = io.StringIO()
        with mock.patch.object(sys, "stderr", buf):
            rc, lines = self.sweep(rows)
        return rc, lines, buf.getvalue().splitlines()

    def put_file(self, entries):
        with open(self.out_path, "w") as f:
            json.dump(entries, f)

    def test_a_bad_stamp_is_not_checked_never_fresh(self):
        rows = {"10": N.row(3, sub_state="qa", entered=NOW - 300)}
        good = {"ticket": "10", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 300, "entered": NOW - 300, "written": NOW - 200}
        self.put_file([good])
        rc, lines = self.sweep(rows)
        self.assertFalse([l for l in lines if "stamp" in l or "older" in l], lines)      # the control: a current entry is not refused for its stamp
        self.assertTrue([l for l in lines if l.startswith("sweep 10 stage")], lines)
        bads = [("a string", "5"), ("NaN", float("nan")), ("a bool", True), ("10**30", 10 ** 30), ("negative", -1), ("a float", 1.5), ("a future time", NOW + 10 ** 6)]
        for field in ("entered", "written"):
            for name, v in bads:
                with self.subTest("%s %s" % (field, name)):
                    self.put_file([dict(good, **{field: v})])
                    rc, lines = self.sweep(rows)
                    self.assertEqual(rc, 2, lines)
                    self.assertFalse([l for l in lines if l.startswith("sweep 10 stage")], lines)
                    self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") and "no clock" in l for l in lines), lines)

    def test_a_marked_entry_is_not_fresh_when_one_stamp_is_missing(self):
        rows = {"10": N.row(3, sub_state="qa", entered=NOW - 300)}
        for k in ("entered", "written"):
            with self.subTest("without " + k):
                e = {"ticket": "10", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 300, "entered": NOW - 300, "written": NOW - 200}
                del e[k]
                self.put_file([e])
                rc, lines = self.sweep(rows)
                self.assertEqual(rc, 2, lines)
                self.assertFalse([l for l in lines if l.startswith("sweep 10 stage")], lines)

    def test_an_entry_with_neither_key_in_a_marked_file_is_not_checked(self):
        rows = {"10": N.row(3, sub_state="qa", entered=NOW - 300), "11": N.row(3, sub_state="qa", entered=NOW - 300)}
        marked = {"ticket": "10", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 300, "entered": NOW - 300, "written": NOW - 200}
        bare = {"ticket": "11", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 300}
        self.put_file([marked, bare])
        rc, lines = self.sweep(rows)
        self.assertEqual(rc, 2, lines)
        self.assertTrue(any(l.startswith("NOT CHECKED: ticket 11:") and "no clock" in l for l in lines), lines)
        self.assertFalse([l for l in lines if l.startswith("sweep 11 stage")], lines)
        self.assertTrue([l for l in lines if l.startswith("sweep 10 stage")], lines)      # the marked, current entry is still read

    def test_an_unmarked_file_with_a_row_with_no_stage_entry_is_the_documented_limit(self):
        # row 2233 (was the LIMIT of ruling WO-M51020 B): an UNMARKED file and a row with no entered are NOT CHECKED, never a verdict
        rows = {"10": N.row(3, sub_state="qa", entered=None)}
        self.put_file([{"ticket": "10", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 300}])
        rc, lines, err = self.sweep_err(rows)
        self.assertEqual(rc, 2, lines)
        self.assertEqual(err, [])
        self.assertTrue(any(l.startswith("NOT CHECKED: --events") and "unmarked file" in l for l in lines), lines)
        self.assertFalse([l for l in lines if l.startswith("sweep 10 stage")], lines)
        kept, why, limit = sweep_tick.fresh_events("10", [{"event": "BUILD_EXIT_CHECKED", "ts": 5}], None, NOW)
        self.assertEqual((len(kept), limit), (0, False))
        self.assertTrue(why and "no entered" in why, why)

    def test_a_marked_entry_for_a_row_with_no_stage_entry_is_the_documented_limit(self):
        # row 2233 (was the LIMIT of ruling WO-M51020 B): a marked entry for a row with no entered is NOT CHECKED, never a verdict
        rows = {"10": N.row(3, sub_state="qa", entered=None)}
        self.put_file([{"ticket": "10", "event": "BUILD_EXIT_CHECKED", "ts": NOW - 300, "entered": NOW - 300, "written": NOW - 200}])
        rc, lines, err = self.sweep_err(rows)
        self.assertEqual(err, [])
        self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") and "no entered" in l for l in lines), lines)
        self.assertFalse([l for l in lines if l.startswith("sweep 10 stage")], lines)

    def test_a_present_but_unusable_row_entered_is_not_a_limit(self):
        # ruling WO-M51194 (a): the LIMIT is only for a row with no entered (a null counts as none, main pins it); a hostile value fails closed, marked or not
        ev = [{"event": "BUILD_EXIT_CHECKED", "ts": 1600, "entered": 1600, "written": 1700}]
        for bad in (True, "5", -1, float("nan"), 10 ** 30):
            with self.subTest(repr(bad)):
                kept, why, limit = sweep_tick.fresh_events("7", list(ev), bad, 2000)
                self.assertEqual((kept, limit), ([], False))
                self.assertTrue(why and "no clock" in why, why)
                info = []
                out, notes = sweep_tick.tickets_from_rows({"7": N.row(3, sub_state="qa", entered=bad)}, {"7": list(ev)}, now=2000, info=info, require_entered=True)
                self.assertEqual(info, [])
                self.assertNotIn("7", out)      # row 2233: the row is no ticket for the sweep
                self.assertTrue(any("ticket 7:" in n and "no clock" in n for n in notes), notes)

    def test_build_results_tells_a_stale_file_at_stage_2(self):
        from tests import test_g11_v1_n3a_build_results as B
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        ev = os.path.join(d, "events.json")
        bodies = os.path.join(d, "bodies.json")
        with open(bodies, "w") as f:
            json.dump({"10": B.BODY}, f)
        runs = os.path.join(d, "runs")
        os.mkdir(runs)
        since = B.SINCE
        for entry, entered, word in (({"entered": since - 500, "written": since - 400}, since, "older than the row"), ({"entered": since, "written": "9"}, since, "no usable")):
            with self.subTest(word):
                with open(ev, "w") as f:
                    json.dump([dict({"ticket": "10", "event": "BUILD_ENTRY_CHECKED", "ts": since}, **entry)], f)
                lines = []
                row = dict(B.row(), entered=entered)
                rc = build_results.main(["--events", ev, "--bodies", bodies, "--runs", runs], reader=lambda: ({"10": row}, []), clock=lambda: since + 10, out=lines.append)
                self.assertEqual(rc, 2, lines)
                self.assertTrue(any(l.startswith("NOT CHECKED: ticket 10:") and word in l for l in lines), lines)
                self.assertTrue(lines[-1].startswith("build_results tickets=1 entries=0 not_checked=1"), lines)


if __name__ == "__main__":
    unittest.main()
