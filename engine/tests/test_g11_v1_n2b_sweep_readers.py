"""G11 row NEW-N2b (ticket 2015): the sweep reads the Build rungs (build_progress) and the QA rungs (checks). Read only: ALLOWED stays empty, nothing is written.
Fake KV and temp files only: no live KV, no GitHub, no clock."""
import asyncio
import io
import json
import math
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import build_progress_tick  # noqa: E402
import sweep_tick  # noqa: E402
from bifrost import sweep_readers  # noqa: E402

NOW = 1000000
H = 3600
NAMED = ["tests/t.py::A", "tests/t.py::B", "tests/t.py::C"]
HEAD = "a" * 8 + "b" * 32
OTHER = "c" * 8 + "d" * 32


class Guard:
    async def write(self, *a, **kw):
        raise AssertionError("the sweep wrote")


class Stub:
    def __init__(self, rows):
        self.r, self.guard, self.b, self.by, self.log_path = rows, Guard(), object(), "sweep-tick", None

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], 1) if t in self.r else None

    def _run(self, coro):
        return asyncio.run(coro)

    def close(self):
        pass


def row(stage, **kw):
    return {"stage": stage, "stage_numbering": 2, "entered": 1, "title": "t", **kw}


def entry(passing, hour=2, history=(1,), since=None):
    """since (row 2153): the clock event time the sweep reads the entry against, as build_results writes it; left out = an entry with no since"""
    ent = {"named": NAMED, "results": {t: "pass" for t in NAMED[:passing]}, "hour": hour, "history": list(history)}
    if since is not None:
        ent["since"] = since
    return ent


def fresh(passing, hour, history=(1,)):
    ent = entry(passing, hour=hour, history=history, since=NOW - hour * H)
    ent["head"] = HEAD      # row 2153 (ruling 07-12): build_results writes the head the entry was made on
    return ent


def rowh(stage):
    return row(stage, gh_state={"head_sha": HEAD})      # a row that names its head, so a fresh entry of that head is read


def line(check, result, head=HEAD, run_id=1, at="2026-12-01T10:00:00"):
    return {"check": check, "head": head, "result": result, "run_id": run_id, "finished_at": at}


def qa_row(lines, head=HEAD, key=None, **kw):
    return row(3, gh_state={"head_sha": head}, qa={key or head[:8]: lines}, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        open(os.path.join(self.sd, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED
        self.addCleanup(self.td.cleanup)
        self.lines = []

    def results(self, obj, name="build-results.json"):
        p = os.path.join(self.sd, name)
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def go(self, rows, *args, events=None, **kw):
        self.lines.clear()
        self.kv = Stub(rows)
        return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, now=NOW, env={}, events=events or {}, **kw)

    def gather(self, rows, results=None):
        facts = []
        return sweep_tick.default_gather(rows, facts, results), facts


BUILD_EV = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 5 * H, "entered": NOW - 5 * H, "written": NOW - 5 * H}]}
QA_EV = {"1": [{"event": "BUILD_EXIT_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}]}


class Build(Base):
    def test_entry_gives_data_and_no_file_or_entry_is_not_read(self):
        g, _ = self.gather({"1": row(2)}, {"1": entry(2, hour=2, history=[1])})
        self.assertEqual(g("build_progress", "1"), {"count": 2, "last": 1, "action": "keep", "moved": True})
        self.assertIsNone(g("build_progress", "9"))      # no entry for the ticket
        g, _ = self.gather({"1": row(2)}, None)           # no file
        self.assertIsNone(g("build_progress", "1"))
        self.assertEqual(sweep_readers.build_progress_of(entry(1, hour=0, history=[]))["action"], "baseline")
        self.assertIsNone(sweep_readers.build_data(None))
        self.assertIsNone(sweep_readers.build_data({"named": "x"}))

    def test_movement_verdict_follows_moved(self):
        v = sweep_tick.default_verify
        self.assertIs(v("movement", "1", {"moved": True, "count": 2, "last": 1}), True)
        self.assertIs(v("movement", "1", {"moved": False, "count": 1, "last": 1, "action": "stop"}), False)
        self.assertIsNone(v("movement", "1", {"moved": False, "count": 1, "last": 1, "action": "keep"}))
        self.assertIsNone(v("movement", "1", {"moved": None, "count": 1, "last": None}))
        self.assertIsNone(v("movement", "1", None))
        self.assertIsNone(v("movement", "1", {"moved": 1}))

    def test_sweep_tick_rungs_use_the_reader(self):
        path = self.results({"1": fresh(1, 5, [1]), "2": fresh(2, 5, [1])})
        ev = {t: [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 5 * H, "entered": NOW - 5 * H, "written": NOW - 5 * H}] for t in ("1", "2", "3")}
        rc = self.go({"1": rowh(2), "2": rowh(2), "3": rowh(2)}, "--build-results", path, events=ev)
        self.assertEqual(rc, 2)
        self.assertIn("sweep 1 stage 2 hour 5 rung build_progress fail", self.lines)
        self.assertIn("sweep 2 stage 2 hour 5 rung build_progress pass", self.lines)
        self.assertIn("sweep 3 stage 2 hour 5 rung build_progress not checked", self.lines)
        self.assertIn("NOT CHECKED: ticket 3: gather build_progress was not read: reason not known", self.lines)
        self.assertIn("shadow=True", self.lines[-1])      # dry: would_write counts what the runner would do; the Guard raises on any real write
        self.assertEqual(os.listdir(self.sd).count("sweep-tick.lock"), 1)
        # an `always` rung (hour 4) passes with data, is not checked without it
        path = self.results({"1": fresh(1, 4, [1]), "2": fresh(2, 4, [1])})
        ev = {t: [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 4 * H, "entered": NOW - 4 * H, "written": NOW - 4 * H}] for t in ("1", "3")}
        self.go({"1": rowh(2), "3": rowh(2)}, "--build-results", path, events=ev)
        self.assertIn("sweep 1 stage 2 hour 4 rung build_progress pass", self.lines)
        self.assertIn("sweep 3 stage 2 hour 4 rung build_progress not checked", self.lines)


class Fixes(Base):
    def test_a_stale_entry_before_the_stop_hour_never_proposes_a_stop(self):
        stale = entry(1, hour=1, history=[1])
        g, _ = self.gather({"1": row(2)}, {"1": stale})
        data = g("build_progress", "1")
        self.assertEqual((data["moved"], data["action"]), (False, "keep"))
        self.assertIsNone(sweep_tick.default_verify("movement", "1", data))
        path = self.results({"1": stale})
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 5 * H, "entered": NOW - 5 * H, "written": NOW - 5 * H}]}
        self.go({"1": row(2)}, "--build-results", path, events=ev)
        self.assertNotIn("sweep 1 stage 2 hour 5 rung build_progress fail", self.lines)
        self.assertIn("NOT CHECKED: ticket 1: gather build_progress was not read: reason not known", self.lines)      # row 2153: a stale entry is not read at all

    def test_a_folder_in_place_of_the_results_file_is_rc_2_even_with_no_build_ticket(self):
        d = os.path.join(self.sd, "res")
        os.mkdir(d)
        rc = self.go({}, "--build-results", d)
        self.assertEqual(rc, 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: --build-results %s: " % d) for ln in self.lines), self.lines)
        rc = self.go({})      # missing default file: silent, not this line
        self.assertEqual(rc, 0)
        self.assertFalse(any("--build-results" in ln for ln in self.lines))

    def test_run_id_infinity_is_not_read_not_a_traceback(self):
        for rid in (float("inf"), float("-inf"), 10 ** 400):
            g, _ = self.gather({"1": qa_row([line("ci", "pass", run_id=rid), line("ci", "pass", run_id=2)])})
            try:
                got = g("checks", "1")
            except Exception as ex:      # noqa: BLE001
                self.fail("%r raised %r" % (rid, ex))
            self.assertTrue(got is None or got["head"] == HEAD)
        g, _ = self.gather({"1": qa_row([line("ci", "pass", run_id=float("inf")), line("ci", "fail", run_id=1)])})
        self.assertIsNone(g("checks", "1"))


class Checks(Base):
    def test_head_and_newest_results_come_from_the_row(self):
        lines = [line("ci", "fail", run_id=1, at="2026-12-01T10:00:00"), line("ci", "pass", run_id=2, at="2026-12-01T11:00:00"), line("scope", "pass"), line("ci", "fail", head=OTHER, run_id=9, at="2026-12-02T10:00:00")]
        g, _ = self.gather({"1": qa_row(lines)})
        self.assertEqual(g("checks", "1"), {"head": HEAD, "results": {"ci": "pass", "scope": "pass"}})
        g, _ = self.gather({"1": row(3, gh_state={"head_sha": HEAD})})      # checks not started: read, with nothing
        self.assertEqual(g("checks", "1"), {"head": HEAD, "results": {}})
        g, _ = self.gather({"1": row(3, gh_state={"head_sha": HEAD}, qa={OTHER[:8]: [line("ci", "pass", head=OTHER)]})})
        self.assertEqual(g("checks", "1"), {"head": HEAD, "results": {}})
        for bad in (None, "abc", "A" * 40, HEAD[:39], 5):
            g, _ = self.gather({"1": row(3, gh_state={"head_sha": bad})})
            self.assertIsNone(g("checks", "1"), repr(bad))
        g, _ = self.gather({"1": row(3)})
        self.assertIsNone(g("checks", "1"))

    def test_missing_blocking_check_is_a_fail_and_all_present_is_no_verdict(self):
        v = sweep_tick.default_verify
        full = {"test_honesty": "pass", "scope": "pass", "ci": "pass"}
        self.assertIsNone(v("blocking_checks_have_result", "1", {"head": HEAD, "results": full}))      # read / by_eye owed: not on the row
        for c in full:
            r = dict(full)
            del r[c]
            self.assertIs(v("blocking_checks_have_result", "1", {"head": HEAD, "results": r}), False, c)
            r[c] = "not checked"
            self.assertIs(v("blocking_checks_have_result", "1", {"head": HEAD, "results": r}), False, c)
        self.assertIs(v("blocking_checks_have_result", "1", {"head": HEAD, "results": {}}), False)
        self.assertIsNone(v("blocking_checks_have_result", "1", None))
        # a line of another head never counts, through the whole sweep
        lines = [line("test_honesty", "pass"), line("scope", "pass"), line("ci", "pass", head=OTHER)]
        ev = {"1": [{"event": "BUILD_EXIT_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}]}
        self.go({"1": qa_row(lines)}, events=ev)
        self.assertIn("sweep 1 stage 3 hour 2 rung checks fail", self.lines)
        lines.append(line("ci", "pass"))
        self.go({"1": qa_row(lines)}, events=ev)
        self.assertIn("sweep 1 stage 3 hour 2 rung checks not checked", self.lines)
        self.assertIn("NOT CHECKED: ticket 1: no verdict for blocking_checks_have_result: reason not known", self.lines)


class Hostile(Base):
    def test_bad_files_and_rows_are_not_read_and_interrupts_propagate(self):
        rows = {"1": row(2)}
        p = os.path.join(self.sd, "r.json")
        # files
        os.mkfifo(os.path.join(self.sd, "fifo.json"))
        os.symlink(self.results({"1": entry(1)}, "real.json"), os.path.join(self.sd, "link.json"))
        os.mkdir(os.path.join(self.sd, "dir.json"))
        with open(os.path.join(self.sd, "big.json"), "wb") as f:
            f.truncate(70 * 1024 * 1024)
        with open(os.path.join(self.sd, "utf.json"), "wb") as f:
            f.write(b'{"1": "\xff\xfe"}')
        with open(os.path.join(self.sd, "nest.json"), "w") as f:
            f.write("[" * 100000)
        with open(os.path.join(self.sd, "list.json"), "w") as f:
            f.write("[1]")
        for name in ("fifo.json", "link.json", "dir.json", "big.json", "utf.json", "nest.json", "list.json", "missing.json"):
            self.assertIsNone(sweep_tick.build_results_of(os.path.join(self.sd, name))[0], name)
        # entries
        e = entry(2)
        bad = [dict(e, named="x"), dict(e, named=[1, 2]), dict(e, history=[True]), dict(e, history=[math.nan]), dict(e, history="x"), dict(e, hour=True), dict(e, hour=1.5),
               dict(e, results=[1]), dict(e, results={"tests/t.py::A": ["pass"]}), [1], "x", None, 5]
        for b in bad:
            g, _ = self.gather(rows, {"1": b})
            try:
                got = g("build_progress", "1")
            except Exception as ex:      # noqa: BLE001
                self.fail("%r raised %r" % (b, ex))
            if got is not None:       # a result map of lists is read as nothing passing: still data, never a traceback
                self.assertEqual(sorted(got), ["action", "count", "last", "moved"])
        # rows
        qa_bad = [{"qa": "x"}, {"qa": []}, {"qa": {HEAD[:8]: "x"}}, {"qa": {HEAD[:8]: {"a": 1}}}, {"qa": {HEAD[:8]: [1, "x", None, []]}},
                  {"qa": {HEAD[:8]: [line("ci", ["pass"]), line(["ci"], "pass"), line("scope", None), {"head": HEAD}]}}, {"qa": {HEAD[:8]: [line("ci", "pass", run_id="9" * 6000, at=float("nan"))]}}]
        for q in qa_bad:
            g, _ = self.gather({"1": row(3, gh_state={"head_sha": HEAD}, **q)})
            try:
                got = g("checks", "1")
            except Exception as ex:      # noqa: BLE001
                self.fail("%r raised %r" % (q, ex))
            if got is not None:
                self.assertEqual(got["head"], HEAD)
                self.assertTrue(all(isinstance(c, str) and isinstance(r, str) for c, r in got["results"].items()), got)
        for gh in ("x", [], {"head_sha": [HEAD]}):
            g, _ = self.gather({"1": row(3, gh_state=gh, qa={})})
            self.assertIsNone(g("checks", "1"))
        # interrupts propagate
        for exc in (KeyboardInterrupt, SystemExit):
            def boom(*a, **k):
                raise exc()
            orig = sweep_readers.build_progress_of
            sweep_readers.build_progress_of = boom
            try:
                g, _ = self.gather(rows, {"1": entry(1)})
                with self.assertRaises(exc):
                    g("build_progress", "1")
            finally:
                sweep_readers.build_progress_of = orig
        del p

    def test_a_bad_results_file_through_main_is_a_line_not_a_traceback(self):
        with open(os.path.join(self.sd, "bad.json"), "w") as f:
            f.write("{nope")
        rc = self.go({"1": row(2)}, "--build-results", os.path.join(self.sd, "bad.json"), events=BUILD_EV)
        self.assertEqual(rc, 2)
        self.assertTrue(any(ln.startswith("NOT CHECKED: --build-results ") for ln in self.lines), self.lines)
        self.assertIn("NOT CHECKED: ticket 1: gather build_progress was not read: reason not known", self.lines)


class Regress(Base):
    def test_default_run_and_cron_line_are_unchanged(self):
        ev = {"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}], "2": [{"event": "BUILD_EXIT_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}]}
        rc = self.go({"1": row(2), "2": row(3)}, events=ev)
        self.assertEqual(rc, 2)
        self.go({"1": row(2), "2": row(3)}, events={"1": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}], "2": [{"event": "BUILD_EXIT_CHECKED", "ts": NOW, "entered": NOW, "written": NOW}]})
        self.assertIn("NOT CHECKED: ticket 1: gather build_progress was not read: reason not known", self.lines)
        self.assertIn("NOT CHECKED: ticket 2: gather checks was not read: reason not known", self.lines)
        self.assertIn("would_write=0 shadow=True", self.lines[-1])
        self.assertEqual(sorted(os.listdir(self.sd)), ["closed-by-hand.jsonl", "sweep-tick.lock"])
        self.assertEqual(sweep_tick.ALLOWED, frozenset())
        base = ["--print-cron", "--state-dir", "/s", "--python", "py", "--checkout", "/c"]
        out = []
        sweep_tick.main(base, out=out.append)
        self.assertNotIn("--build-results", out[1])
        self.assertTrue(out[1].endswith(">> /s/logs/sweep-tick.out 2>&1"))
        out2 = []
        sweep_tick.main(base + ["--build-results", "/s/b.json"], out=out2.append)
        self.assertEqual(out2[1].replace(" --build-results /s/b.json", ""), out[1])

    def test_build_progress_tick_lines_are_unchanged(self):
        cases = {"10": entry(2, hour=2, history=[1]), "20": entry(1, hour=5, history=[1]), "30": entry(1, hour=0, history=[]), "40": entry(3, hour=0, history=[]), "50": {"named": NAMED, "results": 5, "hour": 1, "history": []}, "60": dict(entry(1), history=[True])}
        rows = {t: {"stage": 2, "stage_numbering": 2, "entered": 1} for t in cases}
        rows["70"] = {"stage": 2, "stage_numbering": 2, "entered": 1}
        p = os.path.join(self.sd, "res.json")
        with open(p, "w") as f:
            json.dump(cases, f)
        out = []
        rc = build_progress_tick.main(["--results", p], reader=lambda: (rows, []), out=out.append)
        self.assertEqual(rc, 0)      # row 2365: NOT CHECKED rows beside checked ones are skipped
        self.assertEqual(out, [
            "ticket 10 movement count 2 last 1", "ticket 20 no movement count 1 last 1", "ticket 20 NOT CHECKED: a stop needs `since`, the window start as whole seconds", "ticket 30 baseline count 1", "ticket 40 already done count 3",
            "ticket 50 NOT CHECKED: the named-test results were not read", "ticket 60 NOT CHECKED: history is not a list of counts", "ticket 70 NOT CHECKED: no entry in the results file", "build-progress tickets=7 not_checked=4"])
        self.assertEqual(build_progress_tick.judge(cases["10"]), "movement count 2 last 1")


class Lines(Base):
    def test_verbose_gather_lines(self):
        path = self.results({"1": fresh(2, 2, [1]), "2": fresh(1, 2, [])})
        self.go({"1": rowh(2), "2": rowh(2)}, "--verbose", "--build-results", path, events={t: [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}] for t in ("1", "2")})
        self.assertIn("sweep gather 1 build_progress count=2 last=1", self.lines)
        self.assertIn("sweep gather 2 build_progress count=1 last=-", self.lines)
        self.go({"1": qa_row([line("ci", "pass"), line("scope", "pass")])}, "--verbose", events=QA_EV)
        self.assertIn("sweep gather 1 checks head=%s results=2" % HEAD[:8], self.lines)
        self.go({"1": row(2), "2": row(2)}, events={t: [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 2 * H, "entered": NOW - 2 * H, "written": NOW - 2 * H}] for t in ("1", "2")})
        self.assertEqual([ln for ln in self.lines if ln.startswith("sweep gather")], [])      # verbose only

    def test_every_printed_line_is_escaped(self):
        path = self.results({"1\nforged": entry(1)})
        out = io.StringIO()
        with redirect_stdout(out):
            sweep_tick.main(["--state-dir", self.sd, "--build-results", os.path.join(self.sd, "nope\nx.json")], opener=lambda by: Stub({"1": row(2)}), now=NOW, env={}, events=BUILD_EV)
        self.assertNotIn("nope\nx", out.getvalue())
        del path


if __name__ == "__main__":
    unittest.main()
