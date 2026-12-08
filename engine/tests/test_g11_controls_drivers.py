"""Row 1924 piece B: the drivers (pickup, rework, sweep) honour hold and pause once the controls folder has controls.live; without it they only report. Folders are temporary, the KV, the mover and the client are fakes."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import controls, kv_ledger, sweep_runner  # noqa: E402
import pickup_path  # noqa: E402
import sweep_tick  # noqa: E402
import rework_tick  # noqa: E402

HEAD = "a" * 40
H, OLD = "b" * 40, "c" * 40
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}
R4 = {"stage": 4, "sub_state": "rework", "stage_numbering": 2}
SWEEP = {"clocks": {"2": ["E"]}, "skip": [], "rungs": [{"stage": 2, "hour": 0, "gather": "g", "verify": "always", "act": "none", "action": {"log": "x"}}]}


def folder(test, live=False, **files):
    d = tempfile.TemporaryDirectory()
    test.addCleanup(d.cleanup)
    if live:
        open(os.path.join(d.name, controls.LIVE), "w").write("{}")
    for k, v in files.items():
        open(os.path.join(d.name, k.replace("_", ".", 1)), "w").write(v)
    return d.name


def pause_text(by="ann", reason="why"):
    return json.dumps(dict(by=by, reason=reason, at=1))


def facts():
    return {"lead": "Stark", "failed_head": OLD, "fixed_head": H, "pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": GOOD, "read_head": H}


class Stub:
    def __init__(self, rows):
        self._rows, self.failed = rows, {}

    def rows(self):
        return self._rows

    def failed_lines(self):
        return []

    def close(self):
        pass


def pick(test, ctl, rows, tickets, data):
    calls = {"move": [], "client": []}

    def mover(t, step, cmd, reason, fields=None):
        calls["move"].append(t)
        return {"frm": 1, "to": 2, "applied": True, "rev": 1}

    def client(op, args, key, repo=None):
        calls["client"].append(args["ref"])
        return {"status": "done"}
    files = {}
    data = dict(data, repos={t: "insyncalan/bifrost-2.0" for t in tickets}, heads={"insyncalan/bifrost-2.0": HEAD})      # row 2171 AP3: no default repo
    for k, v in data.items():
        files[k] = os.path.join(folder(test), k + ".json")
        open(files[k], "w").write(json.dumps(v))
    with mock.patch.object(pickup_path.entry_check, "entry_check", lambda f: {"result": "pass"}):      # the gates are not under test here
        out = pickup_path.kv_run(rows, [], tickets, HEAD, "q", files, now=0, apply=True, client=client, mover=mover, controls=ctl)
    return out, calls


def gather_rows():
    ok = {"stage": 1, "stage_numbering": 2, "ready_hash": "h"}
    return {"1": dict(ok, hold="lead-a"), "2": dict(ok), "3": {"stage": 2, "stage_numbering": 2, "entry_head": HEAD, "hold": "lead-b"}}


DATA = dict(queue=["1", "2"], claims={"2": ["cap"]}, deps={"2": []}, files={"2": ["a.py"]}, open_prs={})


class Shadow(unittest.TestCase):
    def test_without_the_live_file_the_drivers_only_report(self):
        paused = folder(self, pickup_pause=pause_text(), sweep_pause=pause_text())
        empty = folder(self)
        a, ca = pick(self, paused, gather_rows(), ["1", "2", "3"], DATA)
        b, cb = pick(self, empty, gather_rows(), ["1", "2", "3"], DATA)
        self.assertEqual((a["rows"], ca), (b["rows"], cb))
        self.assertEqual(a["control_lines"], ["WOULD HOLD 1: held by lead-a", "WOULD HOLD 3: held by lead-b"])
        self.assertEqual(controls.pause_view(paused, "pickup"), ("run", ["WOULD PAUSE pickup"]))
        self.assertEqual(controls.pause_view(paused, "sweep"), ("run", ["WOULD PAUSE sweep"]))
        self.assertEqual(controls.pause_view(empty, "sweep"), ("run", []))
        rows = {"1": dict(R4, hold="lead-a"), "2": dict(R4)}
        r1 = rework_tick.run_kv(Stub(rows), {"1": facts(), "2": facts()}, controls=paused)
        r2 = rework_tick.run_kv(Stub(rows), {"1": facts(), "2": facts()}, controls=empty)
        self.assertEqual({k: v for k, v in r1.items() if k != "control_lines"}, {k: v for k, v in r2.items() if k != "control_lines"})
        self.assertEqual(r1["control_lines"], ["WOULD HOLD 1: held by lead-a"])
        got = []
        rep = sweep_runner.run({"1": {"stage": 2, "events": [{"event": "E", "ts": 0}], "entered": 0}}, 0, lambda n, t: got.append(t) or {}, sweep=SWEEP)
        self.assertEqual((got, rep["held"]), (["1"], []))


class Pickup(unittest.TestCase):
    def test_a_held_row_is_skipped_and_the_next_is_picked(self):
        out, calls = pick(self, folder(self, live=True), gather_rows(), ["1", "2", "3"], DATA)
        by = {r["ticket"]: r for r in out["rows"]}
        self.assertEqual((by["1"]["action"], by["1"]["skipped"]), ("skip", "held: lead-a"))
        self.assertEqual((by["3"]["action"], by["3"]["skipped"]), ("skip", "held: lead-b"))
        self.assertEqual((by["2"]["action"], calls), ("pick", {"move": ["2"], "client": ["refs/heads/row-2"]}))
        self.assertNotIn("control_lines", out)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        boom = mock.Mock(side_effect=AssertionError("opened"))
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(pickup_path, "_dume_client", boom), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = pickup_path.main(["1", "--kv", "--apply", "--quote", "q"] + argv)
        return rc, out.getvalue() + err.getvalue(), boom.call_count

    def test_a_paused_pickup_moves_and_orders_nothing(self):
        rc, text, opened = self.run_main(["--controls", folder(self, live=True, pickup_pause=pause_text("ann", "freeze"))])
        self.assertEqual((rc, opened), (0, 0))
        self.assertIn("pickup paused by ann: freeze", text)
        bad = self.run_main(["--controls", folder(self, live=True, pickup_pause="[1]")])
        self.assertEqual((bad[0], bad[2]), (2, 0))
        self.assertIn("NOT CHECKED", bad[1])
        file_path = os.path.join(folder(self), "afile")
        open(file_path, "w").write("x")
        notdir = self.run_main(["--controls", file_path])
        self.assertEqual((notdir[0], notdir[2]), (2, 0))
        self.assertIn("NOT CHECKED", notdir[1])


class Rework(unittest.TestCase):
    def test_a_held_row_is_not_chased(self):
        rows = {"1": dict(R4, hold="lead-a"), "2": dict(R4)}
        live = rework_tick.run_kv(Stub(rows), {"1": facts(), "2": facts()}, controls=folder(self, live=True))
        only = rework_tick.run_kv(Stub({"2": dict(R4)}), {"2": facts()})
        self.assertEqual((live["queue"], live["jobs"], live["not_checked"]), (only["queue"], only["jobs"], only["not_checked"]))
        self.assertEqual(len(live["queue"]) + len(live["jobs"]), 1)
        self.assertNotIn("control_lines", live)


class Sweep(unittest.TestCase):
    def test_a_held_ticket_gets_no_rung_and_a_paused_sweep_does_nothing(self):
        tk = {t: {"stage": 2, "events": [{"event": "E", "ts": 0}], "entered": 0} for t in ("1", "2")}
        got = []
        rep = sweep_runner.run(tk, 0, lambda n, t: got.append(t) or {}, sweep=SWEEP, held={"1"})
        self.assertEqual((got, rep["held"], rep["visits"], rep["writes"]), (["2"], ["1"], ["2"], [{"ticket": "2", "log": "x"}]))
        live = folder(self, live=True, sweep_pause=pause_text("ann", "freeze"))
        self.assertEqual(controls.pause_view(live, "sweep"), ("paused", ["sweep paused by ann: freeze"]))
        bad = controls.pause_view(folder(self, live=True, sweep_pause="nope"), "sweep")
        self.assertEqual(bad[0], "unreadable")
        self.assertTrue(bad[1][0].startswith("NOT CHECKED"))
        self.assertEqual(controls.pause_view(folder(self, live=True), "sweep"), ("run", []))
        self.caller()

    def call(self, ctl, rows=None, extra=()):
        """The caller with a fake opener: -> (rc, printed lines, opens, gathers, KV writes)."""
        lines, opens, got = [], [], []
        kv = Stub(rows or {})
        kv.writes = []

        def opener(by):
            opens.append(by)
            return kv
        sd = tempfile.TemporaryDirectory()
        self.addCleanup(sd.cleanup)
        rc = sweep_tick.main(["--state-dir", sd.name, "--controls", ctl, *extra], opener=opener, gather=lambda n, t: got.append(t) or {"x": 1}, verify=lambda n, t, d: True, now=100 * 3600, out=lines.append, env={}, events={})
        return rc, lines, opens, got, kv.writes, os.listdir(sd.name)

    def caller(self):
        rc, lines, opens, got, writes, files = self.call(folder(self, live=True, sweep_pause=pause_text("ann", "freeze")))
        self.assertEqual((rc, lines, opens, got, writes, files), (0, ["sweep paused by ann: freeze"], [], [], [], []))
        rc, lines, opens, got, writes, files = self.call(folder(self, live=True, sweep_pause="nope"))
        self.assertEqual((rc, opens, got, writes, files), (2, [], [], [], []))
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("NOT CHECKED"))
        rows = {"1": {"stage": 0, "stage_numbering": 2, "title": "t", "hold": "lead-a", "entered": 0}, "2": {"stage": 0, "stage_numbering": 2, "title": "t", "entered": 0}}
        rc, lines, opens, got, writes, files = self.call(folder(self, live=True), rows)
        self.assertEqual((got, writes), (["2"], []))
        self.assertTrue(any("1" in ln and "held" in ln for ln in lines))
        self.assertFalse(any(ln.startswith("sweep 1 ") for ln in lines))
        rc, lines, opens, got, writes, files = self.call(folder(self), rows)      # no controls.live: held rows are only reported
        self.assertEqual(sorted(got), ["1", "2"])


if __name__ == "__main__":
    unittest.main()
