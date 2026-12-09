"""Defect 2167: tools/sweep_tick.py fails closed. The kill switch BIFROST_SWEEP_OFF is on for every non-empty value except the explicit word 0 (unset or empty is off); a sweep.json of a bad shape is NOT CHECKED, exit 2, and never a quiet waiting; the last line says what an outbox flag really wrote; pause_view's RecursionError and a verify result that is not True, False or None are NOT CHECKED. A KeyboardInterrupt or SystemExit stops the run (it is not caught)."""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import sweep_runner  # noqa: E402
from tests.test_g11_sweep_tick import Stub, row, read, good, NOW, H  # noqa: E402
from tests.test_g11_v1_sweep_flag_sender import Fake, ROWS5, EV5  # noqa: E402
from tests.test_g11_v1_red_marker_sender import outbox_open  # noqa: E402

ALLOWED = frozenset({"act:measure", "log:BUILD_PROGRESS_MEASURED"})
EV2 = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}]}
SWEEP = sweep_runner.load()


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        self.addCleanup(self.td.cleanup)
        open(os.path.join(self.sd, "closed-by-hand.jsonl"), "w").close()
        self.lines = []

    def go(self, rows, *args, kv=None, **kw):
        self.kv = kv or Stub(rows)
        self.lines.clear()
        kw.setdefault("now", NOW)
        kw.setdefault("env", {})
        kw.setdefault("gather", read)
        kw.setdefault("verify", good)
        kw.setdefault("events", EV2)
        with mock.patch.object(sweep_tick, "_markers", outbox_open(sweep_tick._markers)):      # row 2190: --board-outbox makes its file only with --apply; held open here, see outbox_open
            return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, **kw)


class Defect2167(Base):
    def test_the_kill_switch_fails_closed(self):
        with mock.patch.object(sweep_tick, "ALLOWED", ALLOWED):
            for v, killed in (("true", True), ("yes", True), ("on", True), (" 1", True), ("1 ", True), ("0", False), ("1", True), ("", False), (None, False)):
                st = os.path.join(self.sd, "state.json")
                if os.path.exists(st):
                    os.remove(st)
                env = {} if v is None else {"BIFROST_SWEEP_OFF": v}
                rc = self.go({"1": row(2)}, "--apply", "--state", st, env=env)
                self.assertEqual(rc, 0, v)
                if killed:
                    self.assertEqual(self.kv.guard.calls, [], repr(v))
                    self.assertIn("sweep tick: kill switch set, dry", self.lines, repr(v))
                    self.assertFalse(os.path.exists(st), repr(v))
                else:
                    self.assertEqual(len(self.kv.guard.calls), 2, repr(v))
                    self.assertNotIn("sweep tick: kill switch set, dry", self.lines, repr(v))
        # the same word covers the flag send and the marker queue (one rule for every reader of the switch)
        self.assertTrue(all(sweep_tick.kill_set(self.sd, {"BIFROST_SWEEP_OFF": v}) for v in ("true", "yes", "on", " 1", "1 ")))
        self.assertFalse(any(sweep_tick.kill_set(self.sd, {"BIFROST_SWEEP_OFF": v}) for v in ("0", "")))

    def test_a_bad_sweep_json_is_not_checked(self):
        def mk(fn):
            sw = copy.deepcopy(SWEEP)
            fn(sw)
            return sw
        bad = {
            "rungs []": mk(lambda s: s.update(rungs=[])),
            "stage as text": mk(lambda s: s["rungs"][0].update(stage="2")),
            "hour as text": mk(lambda s: s["rungs"][2].update(hour="2")),
            "hour true": mk(lambda s: s["rungs"][2].update(hour=True)),
            "skip []": mk(lambda s: s.update(skip=[])),
            "skip as a string": mk(lambda s: s.update(skip="closed_by_hand")),
            "every -1": mk(lambda s: s["rungs"][0].update(hour={"every": -1, "from": 0})),
            "every 0": mk(lambda s: s["rungs"][0].update(hour={"every": 0, "from": 0})),
            "unknown skip name": mk(lambda s: s.update(skip=["nope"])),
        }
        for what, sw in bad.items():
            with mock.patch.object(sweep_runner, "load", return_value=sw):
                rc = self.go({"1": row(2)})
            self.assertEqual(rc, 2, what)
            nc = [x for x in self.lines if x.startswith("NOT CHECKED: sweep.json")]
            self.assertEqual(len(nc), 1, (what, self.lines))
            self.assertFalse([x for x in self.lines if x.startswith("sweep ")], (what, self.lines))      # no waiting line, no summary
        self.assertEqual(self.go({"1": row(2)}), 0)      # the shipped file is good
        self.assertIn("sweep 1 stage 2 hour 2 rung build_progress pass", self.lines)

    def test_the_last_line_says_what_was_written(self):
        box = os.path.join(self.sd, "markers.sqlite")
        ev = {"7": EV5["7"]}
        v = lambda n, t, d: False if n == "movement" else True      # noqa: E731
        rc = self.go(ROWS5, "--board-outbox", box, events=ev, verify=v)
        self.assertEqual(rc, 0)
        self.assertEqual(self.lines[-1], "sweep tick visits=1 waiting=0 pass=0 fail=1 not_checked=0 would_write=3 kv_shadow=True outbox_queued=1")
        self.assertNotIn("shadow=True ", self.lines[-1].replace("kv_shadow=True", ""))
        sender = Fake()
        outbox = os.path.join(self.sd, "flags.sqlite")
        rc = self.go(ROWS5, "--send-outbox", outbox, "--requester", "req1", events=ev, verify=v, sender=sender)
        self.assertEqual(rc, 0)
        self.assertEqual(len(sender.calls), 2)
        self.assertEqual(self.lines[-1], "sweep tick visits=1 waiting=0 pass=0 fail=1 not_checked=0 would_write=3 kv_shadow=True outbox_sent=2")
        self.assertEqual(self.go(ROWS5, events=ev, verify=v), 0)      # no outbox flag: the line is as before
        self.assertTrue(self.lines[-1].endswith("would_write=3 shadow=True"))

    def test_pause_view_and_verify_results_are_guarded(self):
        ctl = os.path.join(self.sd, "ctl")
        os.mkdir(ctl)
        open(os.path.join(ctl, "controls.live"), "w").close()
        with open(os.path.join(ctl, "sweep.pause"), "w") as f:
            f.write("[" * 200000)
        rc = self.go({"1": row(2)}, "--controls", ctl)
        self.assertEqual(rc, 2)
        self.assertEqual([x for x in self.lines if x.startswith("NOT CHECKED")], ["NOT CHECKED: sweep: the pause file cannot be read (RecursionError), counted as paused"])
        os.remove(os.path.join(ctl, "sweep.pause"))
        for val in (False, 1, "x", float("nan")):
            rc = self.go(ROWS5, events=EV5, verify=lambda n, t, d, val=val: val)
            if val is False:
                self.assertEqual(rc, 0)      # a real False is a verdict (a fail line goes to its recipients), not this error
                self.assertFalse([x for x in self.lines if "returned" in x])
                continue
            self.assertEqual(rc, 2, repr(val))
            mine = [x for x in self.lines if "returned" in x]
            self.assertEqual(mine, ["NOT CHECKED: ticket 7: verify movement returned %s, not True, False or None" % type(val).__name__], (val, self.lines))
            self.assertNotIn("sweep 7 stage 2 hour 5 rung build_progress pass", self.lines)
            self.assertNotIn("sweep 7 stage 2 hour 5 rung build_progress fail", self.lines)
        # an interrupt stops the run, it is not caught
        def boom(n, t, d):
            raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            self.go(ROWS5, events=EV5, verify=boom)

    def test_the_fix_touches_only_sweep_tick_kill(self):
        self.assertTrue(all(sweep_tick.kill_on({"BIFROST_SWEEP_OFF": v}) for v in ("true", "yes", "on", " 1", "1 ")) and not any(sweep_tick.kill_on({"BIFROST_SWEEP_OFF": v}) for v in ("0", "")))      # row 2280: the same on every branch (the git diff against origin/main failed any branch that touched another file)


if __name__ == "__main__":
    unittest.main()
