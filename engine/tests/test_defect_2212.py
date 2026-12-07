"""Row 2212: tools/entered_backfill.py gets a command line. No flags = a DRY run (reads, prints one line per row and one count line, writes nothing); --apply writes only the planned `entered` values through the guarded path (guard.write), one row at a time, only for --rows LIST or --all, and only with an --allow-file that is a regular non-empty file (lstat, checked at run time).
Stubs and tmp dirs only: a fake KVLedger (rows/get/guard.write), nothing live, no network, no real ledger. A test that cannot run prints NOT CHECKED and returns (no skipTest)."""
import asyncio
import contextlib
import copy
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))

NOW = 1796100000
TS = 1796097600


def mod():
    return importlib.import_module("entered_backfill_cli")


def row0(**more):
    r = {"row": 1, "stage": 0, "stage_numbering": 2, "title": "t", "release": "", "owner": "o", "pr": None, "hold": "", "src": "s", "by": "b", "ts": TS}
    r.update(more)
    return r


class Guard:
    """A fake ledger_guard: records every write; fail_on = a key whose write raises; hook runs after a recorded write."""

    def __init__(self, fail_on=None, hook=None):
        self.calls, self.fail_on, self.hook = [], fail_on, hook

    async def write(self, b, key, new, *, by, cmd, mode="update", last=None, old=None, reason="", log_path=None, **kw):
        if key == self.fail_on:
            raise RuntimeError("wrong last sequence")
        self.calls.append({"key": key, "mode": mode, "last": last, "old": copy.deepcopy(old), "new": copy.deepcopy(new), "by": by, "cmd": cmd})
        if self.hook:
            self.hook()
        return 7


class Kvl:
    def __init__(self, rows, fail_on=None, hook=None):
        self.store, self.guard = rows, Guard(fail_on, hook)
        self.b, self.log_path, self.closed = None, None, False
        self.loop = asyncio.new_event_loop()

    def _run(self, c):
        return self.loop.run_until_complete(c)

    def rows(self):
        return copy.deepcopy(self.store)

    def failed_lines(self):
        return []

    def get(self, t):
        return (copy.deepcopy(self.store[t]), 3) if t in self.store else None

    def close(self):
        self.closed = True


def run(argv, kvl=None, now=NOW):
    buf = []
    rc = mod().main(argv, out=buf.append, kvl=kvl, now=now)
    return rc, buf


def allow_file(d):
    p = os.path.join(d, "allow.txt")
    Path(p).write_text("allow 2212 backfill\n")
    return p


class Defect2212(unittest.TestCase):
    def test_the_default_run_is_dry_and_writes_nothing(self):
        rows = {"1": row0(), "2": row0(ts=TS + 5), "3": {"stage": 3, "stage_numbering": 2, "ts": TS}, "4": row0(entered=TS)}
        k = Kvl(rows)
        rc, out = run([], k)
        self.assertEqual(k.guard.calls, [])
        self.assertEqual(rows, k.store)
        self.assertEqual(rc, 0, out)
        self.assertTrue(out[0].startswith("entered_backfill: mode dry"), out[0])
        row_lines = [x for x in out if x.startswith("ticket ")]
        self.assertEqual(len(row_lines), 4, out)
        self.assertIn("ticket 1: planned entered %d" % TS, row_lines)
        self.assertIn("ticket 2: planned entered %d" % (TS + 5), row_lines)
        self.assertEqual(len([x for x in out if x.startswith("count:")]), 1, out)
        self.assertIn("count: planned 2, kept 1, ignored 1, NOT CHECKED 0, written 0", out)
        # the same from a rows file (the injectable reader)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rows.json")
            Path(p).write_text(json.dumps(rows))
            rc2, out2 = run(["--rows-file", p], None)
        self.assertEqual((rc2, out2[1:]), (0, out[1:]))
        # --apply asked with nothing else = still dry, nothing written
        k2 = Kvl(rows)
        rc3, out3 = run(["--apply", "--all"], k2)
        self.assertEqual(k2.guard.calls, [])
        self.assertIn("mode dry", out3[0])

    def test_a_missing_stage_numbering_is_named_not_guessed(self):
        # Hawkeye's 228: stage 0 rows with no stage_numbering (the OLD numbering) print "stage_numbering None is not 2" from kv_ledger.row_engine_stage; absent and null both print None
        rows = {"1": {"stage": 0, "ts": TS}, "2": {"stage": 0, "ts": TS, "stage_numbering": None}, "3": {"stage": 0, "ts": TS, "stage_numbering": 1}, "4": {"stage": 0, "ts": TS, "stage_numbering": 3}}
        rc, out = run([], Kvl(rows))
        lines = {x.split(":")[0]: x for x in out if x.startswith("ticket ")}
        self.assertEqual(rc, 2)
        self.assertEqual(len(lines), 4, out)
        for x in lines.values():
            self.assertIn("NOT CHECKED", x)
            self.assertNotIn("planned entered", x)
            self.assertNotIn("stage_numbering None", x)
        self.assertIn("stage_numbering is absent", lines["ticket 1"])
        self.assertIn("tools/stage_renumber.py", lines["ticket 1"])
        self.assertIn("stage_numbering is null", lines["ticket 2"])
        self.assertIn("stage_numbering is 1", lines["ticket 3"])
        self.assertIn("stage_numbering is 3", lines["ticket 4"])
        self.assertIn("count: planned 0, kept 0, ignored 0, NOT CHECKED 4, written 0", out)

    def test_apply_writes_only_entered_through_the_guarded_path(self):
        with tempfile.TemporaryDirectory() as d:
            a = allow_file(d)
            rows = {"1": row0(), "2": row0(ts=TS + 1), "3": row0(ts=TS + 2), "4": row0(ts=TS + 3), "9": row0(ts=TS + 4)}
            k = Kvl(rows, fail_on="3")
            rc, out = run(["--apply", "--allow-file", a, "--rows", "1,2,3,4"], k)
            self.assertEqual(rc, 2, out)
            self.assertIn("mode LIVE apply", out[0])
            self.assertEqual([c["key"] for c in k.guard.calls], ["1", "2"])      # 2 applied, row 3 failed and stopped the run, 4 and 9 never tried
            for c in k.guard.calls:
                self.assertEqual((c["mode"], c["last"], c["cmd"]), ("update", 3, "entered-backfill"))
                self.assertEqual({f for f in set(c["new"]) | set(c["old"]) if c["new"].get(f) != c["old"].get(f)}, {"entered"})      # 0 other fields changed
                self.assertEqual(c["new"]["entered"], c["old"]["ts"])
            self.assertTrue(any("ticket 3" in x and "NOT CHECKED" in x for x in out), out)
            self.assertEqual(rows, k.store)
            # --all writes every planned row; no --rows and no --all is a usage error, nothing written
            k2 = Kvl(rows)
            rc2, _ = run(["--apply", "--allow-file", a, "--all"], k2)
            self.assertEqual((rc2, [c["key"] for c in k2.guard.calls]), (0, ["1", "2", "3", "4", "9"]))
            k3 = Kvl(rows)
            try:
                rc3, _ = run(["--apply", "--allow-file", a], k3)
            except SystemExit as e:
                rc3 = e.code
            self.assertEqual((rc3, k3.guard.calls), (2, []))
            # a row that is not named is not written; a named row that is not planned is NOT CHECKED
            k4 = Kvl(dict(rows, **{"5": {"stage": 0, "ts": TS}}))
            rc4, out4 = run(["--apply", "--allow-file", a, "--rows", "2,5"], k4)
            self.assertEqual((rc4, [c["key"] for c in k4.guard.calls]), (2, ["2"]))

    def test_rows_list_takes_only_plain_ascii_numbers(self):
        for bad in ("1\n", " 1", "1 ,2", "1,", ",1", "\u0661", "", "1;2", "-1", "1.0"):
            with self.assertRaises(SystemExit, msg=repr(bad)), contextlib.redirect_stderr(io.StringIO()):
                mod().main(["--rows", bad], out=lambda *_a: None)
        self.assertEqual(mod()._row_list("1,22"), ["1", "22"])

    def test_an_existing_or_bad_entered_is_never_written(self):
        with tempfile.TemporaryDirectory() as d:
            a = allow_file(d)
            rows = {"1": row0(entered=TS), "2": row0(entered=True), "3": row0(entered="5"), "4": row0(entered=NOW + 1000), "5": row0(entered=TS - 10), "6": row0(ts=True), "7": row0(ts=NOW + 99)}
            k = Kvl(rows)
            rc, out = run(["--apply", "--allow-file", a, "--all"], k)
            self.assertEqual(k.guard.calls, [])
            self.assertEqual(rc, 2)
            bad = [x for x in out if x.startswith("ticket ") and "NOT CHECKED" in x]
            self.assertEqual(sorted(x.split(":")[0] for x in bad), ["ticket 2", "ticket 3", "ticket 4", "ticket 5", "ticket 6", "ticket 7"], out)
            self.assertIn("ticket 1: kept entered %d" % TS, out)
            self.assertIn("future", [x for x in bad if x.startswith("ticket 4")][0])
            self.assertIn("older", [x for x in bad if x.startswith("ticket 5")][0])
            # a row that got a valid entered between the read and the write is not overwritten (re-read at write time)
            late = Kvl({"1": row0()})
            real_get = late.get
            late.get = lambda t: (dict(row0(), entered=TS - 0), 4)
            rc2, out2 = run(["--apply", "--allow-file", a, "--rows", "1"], late)
            self.assertEqual(late.guard.calls, [], out2)
            late.get = real_get

    def test_live_needs_apply_and_an_explicit_allow(self):
        with tempfile.TemporaryDirectory() as d:
            good = allow_file(d)
            empty = os.path.join(d, "empty.txt")
            Path(empty).write_text("")
            adir = os.path.join(d, "adir")
            os.mkdir(adir)
            link = os.path.join(d, "link.txt")
            os.symlink(good, link)
            rows = {"1": row0()}
            cases = [([], 0), (["--all", "--apply"], 0), (["--all", "--apply", "--allow-file", link], 0), (["--all", "--apply", "--allow-file", adir], 0),
                     (["--all", "--apply", "--allow-file", empty], 0), (["--all", "--apply", "--allow-file", os.path.join(d, "none")], 0), (["--all", "--allow-file", good], 0),
                     (["--all", "--apply", "--allow-file", good], 1)]
            for argv, writes in cases:
                k = Kvl(rows)
                rc, out = run(argv, k)
                self.assertEqual(len(k.guard.calls), writes, (argv, out))
                self.assertIn("mode LIVE apply" if writes else "mode dry", out[0], argv)
                self.assertEqual("mode LIVE apply" in out[0], bool(writes))
            # the allow is checked at run time: removed after the first write, the second row is not written, rc 2
            rows2 = {"1": row0(), "2": row0(ts=TS + 1)}
            k = Kvl(rows2, hook=lambda: os.unlink(good))
            rc, out = run(["--all", "--apply", "--allow-file", good], k)
            self.assertEqual((rc, [c["key"] for c in k.guard.calls]), (2, ["1"]), out)
            self.assertTrue(any("allow" in x and "NOT CHECKED" in x for x in out), out)

    def test_hostile_ledger_input_is_not_checked_without_a_crash(self):
        deep = []
        for _ in range(100000):
            deep = [deep]
        cases = {"ledger list": ["x"], "ledger none": None, "ledger str": "x", "row not dict": {"1": "x", "2": None},
                 "stage bool": {"1": row0(stage=True), "2": row0(stage=False)}, "stage list": {"1": row0(stage=[0])}, "stage deep": {"1": row0(stage=deep)},
                 "numbering deep": {"1": row0(stage_numbering=deep)}, "ts deep": {"1": row0(ts=deep)}, "entered deep": {"1": row0(entered=deep)}, "row deep": {"1": deep},
                 "key not digits": {"x1": row0()}}
        for name, led in cases.items():
            k = Kvl(led)
            try:
                rc, out = run(["--all", "--apply"], k)
            except BaseException as e:      # noqa: BLE001
                self.fail("%s raised %s" % (name, type(e).__name__))
            text = "\n".join(out)
            self.assertEqual(rc, 2, (name, out))
            self.assertIn("NOT CHECKED", text, name)
            self.assertNotIn("Traceback", text, name)
            self.assertEqual(k.guard.calls, [], name)
            self.assertLess(len(text), 5000, name)
        # a rows file that is not an object, or 100000 deep (the parser may or may not recurse: either way NOT CHECKED, rc 2)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "rows.json")
            for txt in ("[1]", "{", "[" * 100000 + "]" * 100000, '{"1": ' + "[" * 100000 + "]" * 100000 + "}"):
                Path(p).write_text(txt)
                rc, out = run(["--rows-file", p], None)
                self.assertEqual(rc, 2, txt[:20])
                self.assertIn("NOT CHECKED", "\n".join(out))


if __name__ == "__main__":
    unittest.main()
