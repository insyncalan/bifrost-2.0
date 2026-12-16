"""Row 2093 (row 2054 group 2 part F2e): release_tick --state (both reads), --send (the read and the append open) and --lock-file refuse a non-regular file
(a FIFO, a symlink to a FIFO, a symlink to a regular file) instead of blocking in open(). Every run is a subprocess under a 20 second timeout, so a regression fails fast.
A race test swaps the path to a FIFO inside the Nth os.open of the path (the lstat saw a regular file); the real os.open then runs."""
import ast
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = str(Path(__file__).resolve().parents[2] / "tools" / "release_tick.py")
STATE_NC = "release_tick not_checked (the state file is not readable)\n"
DRIVER = r'''
import json, os, runpy, sys, importlib.util
spec = json.loads(sys.argv[1])
if spec["nth"]:
    real, n = os.open, [0]
    def swap(p, *a, **k):
        if str(p) == spec["target"]:
            n[0] += 1
            if n[0] == spec["nth"]:
                os.rename(spec["target"], spec["target"] + ".gone")
                os.mkfifo(spec["target"])
        return real(p, *a, **k)
    os.open = swap
if spec["kind"] == "cli":
    sys.argv = [spec["tool"]] + spec["argv"]
    runpy.run_path(spec["tool"], run_name="__main__")
else:
    m = importlib.util.spec_from_file_location("tool_under_test", spec["tool"])
    mod = importlib.util.module_from_spec(m)
    m.loader.exec_module(mod)
    try:
        mod.append_send(spec["target"], [{"k": 1}, {"k": 2}])
        print("APPENDED")
    except OSError as e:
        print("REFUSED %s" % e)
'''


class FifoReadsReleaseTick(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.d = self._t.name

    def run_tool(self, kind, argv, target, nth=0):
        spec = {"kind": kind, "tool": TOOL, "argv": argv, "target": target, "nth": nth}
        try:
            r = subprocess.run([sys.executable, "-c", DRIVER, json.dumps(spec)], capture_output=True, text=True, timeout=20, cwd=self.d)
        except subprocess.TimeoutExpired:
            self.fail("release_tick hung (20 s) on %s" % target)
        return r.returncode, r.stdout, r.stderr

    def p(self, name, content=None):
        path = os.path.join(self.d, name)
        if content is not None:
            Path(path).write_text(content)
        return path

    def fifo(self, name):
        path = os.path.join(self.d, name)
        os.mkfifo(path)
        return path

    def link(self, name, target):
        path = os.path.join(self.d, name)
        os.symlink(target, path)
        return path

    # ---- --state (non-kv read, :776) and (kv read, :665)
    def state_argv(self, st, kv):
        if kv:
            c = self.p("cut.json", "{}")
            return ["--kv", "--cut", c, "--state", st]
        raise AssertionError("the non-kv state read was the SQLite --db path (retired, row 2336)")

    def check_state_refused(self, st, kv, nth=0):
        rc, out, err = self.run_tool("cli", self.state_argv(st, kv), st, nth)
        self.assertEqual((rc, out), (2, STATE_NC), err)

    def test_state_fifo_both_reads(self):
        for kv in (True,):      # row 2336 slice 5: the non-kv (--db) half is gone with the SQLite path
            self.check_state_refused(self.fifo("s%d" % kv), kv)

    def test_state_symlink_to_fifo(self):
        f = self.fifo("real")
        for kv in (True,):      # row 2336 slice 5: the non-kv (--db) half is gone with the SQLite path
            self.check_state_refused(self.link("l%d" % kv, f), kv)

    def test_state_symlink_to_regular_refused(self):
        r = self.p("real.json", '{"done": []}')
        for kv in (True,):      # row 2336 slice 5: the non-kv (--db) half is gone with the SQLite path
            self.check_state_refused(self.link("l%d" % kv, r), kv)

    def test_state_race_swapped_to_fifo(self):
        for kv in (True,):      # row 2336 slice 5: the non-kv (--db) half is gone with the SQLite path
            self.check_state_refused(self.p("race%d.json" % kv, '{"done": []}'), kv, nth=1)

    def test_state_valid_file_unchanged(self):
        st = self.p("ok.json", '{"done": [["T-1", "v1.0.0"]], "moved": []}')
        rc, out, err = self.run_tool("cli", self.state_argv(st, True), st)
        self.assertEqual((rc, out), (2, "NOT CHECKED: the --cut file has no tag vN.N.N or vN.N.N-rcN and is not skipped\n"), err)
        rc, out, err = self.run_tool("cli", ["--db", self.d + "/none.db", "--state", st], st)      # row 2336 slice 5: --db is refused, nothing opened, the state file is not read
        self.assertEqual((rc, out), (2, ""), err)
        self.assertIn("REFUSED: --db is retired (row 2336)", err)

    # ---- --send (append_send: the read, :359, and the append open, :373)
    def check_send_refused(self, path, nth=0):
        rc, out, err = self.run_tool("call", [], path, nth)
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("REFUSED ") and out.count("\n") == 1, out)

    def test_send_fifo_and_symlinks_refused(self):
        f = self.fifo("send.fifo")
        self.check_send_refused(f)
        self.check_send_refused(self.link("to-fifo", f))
        self.assertEqual(Path(self.link("to-reg", self.p("reg.jsonl", "")) ).resolve().read_text(), "")
        self.check_send_refused(self.d + "/to-reg")
        self.assertEqual(Path(self.d + "/reg.jsonl").read_text(), "")

    def test_send_race_read_open_swapped(self):
        self.check_send_refused(self.p("r1.jsonl", '{"k": 1}\n'), nth=1)

    def test_send_race_append_open_swapped(self):
        self.check_send_refused(self.p("r2.jsonl", '{"k": 1}\n'), nth=2)

    def test_send_valid_file_unchanged(self):
        path = self.p("ok.jsonl", '{"k": 1}\n{"torn')
        rc, out, err = self.run_tool("call", [], path)
        self.assertEqual((rc, out), (0, "APPENDED\n"), err)
        self.assertEqual(Path(path).read_text(), '{"k": 1}\n{"k": 2}\n')
        new = self.d + "/new.jsonl"
        rc, out, err = self.run_tool("call", [], new)
        self.assertEqual((rc, out, Path(new).read_text()), (0, "APPENDED\n", '{"k": 1}\n{"k": 2}\n'), err)

    # ---- --lock-file (:760)
    def lock_argv(self, lock):
        return ["--kv", "--state", self.d + "/st.json", "--lock-file", lock]      # row 2336 slice 5: was --db /none.db

    def check_lock_refused(self, lock, name, nth=0):
        rc, out, err = self.run_tool("cli", self.lock_argv(lock), lock, nth)
        self.assertEqual((rc, out), (2, "NOT CHECKED: %s is not a regular file\n" % name), err)

    def test_lock_fifo_and_symlinks_refused(self):
        f = self.fifo("lock.fifo")
        self.check_lock_refused(f, "lock.fifo")
        self.check_lock_refused(self.link("lk1", f), "lk1")
        self.check_lock_refused(self.link("lk2", self.p("reg.lock", "")), "lk2")

    def test_lock_race_swapped_to_fifo(self):
        self.check_lock_refused(self.p("race.lock", ""), "race.lock", nth=1)

    def test_lock_valid_file_unchanged(self):
        lock = self.d + "/new.lock"
        rc, out, err = self.run_tool("cli", self.lock_argv(lock), lock)
        self.assertEqual((rc, out), (2, "NOT CHECKED: no --cut file (and no --published file): the cut and the published tag are not in the KV, nothing evaluated\n"), err)      # row 2336 slice 5: was the --db "ledger file is not there" line
        self.assertTrue(os.path.isfile(lock))

    # ---- meta test (AP6) and the mode of a new send file (AP7)
    def test_every_case_has_a_timeout_and_a_fifo(self):
        tree = ast.parse(Path(__file__).read_text())
        funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}

        def calls(fn):
            out = set()
            for n in ast.walk(fn):
                if isinstance(n, ast.Call):
                    f = n.func
                    out.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
            return out
        runs = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "run"
                and getattr(n.func.value, "id", "") == "subprocess"]
        self.assertGreaterEqual(len(runs), 1)
        for r in runs:
            self.assertIn("timeout", [k.arg for k in r.keywords], "a subprocess.run without timeout= at line %d" % r.lineno)
        timed = {"run_tool"}
        for _ in range(5):          # a function that reaches the timed helper is timed too
            timed |= {name for name, fn in funcs.items() if calls(fn) & timed}
        makers = {name for name, fn in funcs.items() if "mkfifo" in calls(fn)}
        self.assertIn("fifo", makers)
        cases = [name for name, fn in funcs.items() if name.startswith("test_") and (name in timed or calls(fn) & makers)]
        self.assertGreaterEqual(len(cases), 12)
        for name in cases:
            self.assertIn(name, timed, "%s runs without a subprocess timeout" % name)

    def test_send_new_file_is_mode_0600(self):
        code = ("import os, sys, importlib.util\n"
                "os.umask(int(sys.argv[3], 8))\n"
                "m = importlib.util.spec_from_file_location('t', sys.argv[1]); mod = importlib.util.module_from_spec(m); m.loader.exec_module(mod)\n"
                "mod.append_send(sys.argv[2], [{'k': 1}])\n")
        for umask in ("022", "000"):
            path = os.path.join(self.d, "new%s.jsonl" % umask)
            r = subprocess.run([sys.executable, "-c", code, TOOL, path, umask], capture_output=True, text=True, timeout=20)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600, umask)
            self.assertEqual(Path(path).read_text(), '{"k": 1}\n')
        old = self.p("old.jsonl", '{"k": 0}\n')
        os.chmod(old, 0o640)
        r = subprocess.run([sys.executable, "-c", code, TOOL, old, "000"], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(stat.S_IMODE(os.stat(old).st_mode), 0o640)
        self.assertEqual(Path(old).read_text(), '{"k": 0}\n{"k": 1}\n')


if __name__ == "__main__":
    unittest.main()
