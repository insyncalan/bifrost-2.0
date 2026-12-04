"""FIFO group 2 part F2c: the three plain open() reads of the stage-event tools refuse a non-regular input BEFORE opening it
(open() on a FIFO with no writer blocks forever): the cut file (stage_events.cut_time), the mode file (stage_events_cleanup.run),
the cred file (stage_events_store.connect and `ensure`). Each call runs as a subprocess under a 5 s timeout. Fakes only; no git, no sleep."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIG = 8 * 1024 * 1024 + 1


def run(code, *args, env=None):
    try:
        return subprocess.run([sys.executable, "-c", "import sys, json\nsys.path.insert(0, %r)\n%s" % (ENGINE, code)] + list(args),
                              cwd=ENGINE, capture_output=True, text=True, timeout=5, env=env)
    except subprocess.TimeoutExpired:
        raise AssertionError("HANG (timeout 5 s): " + code.splitlines()[0])


CUT = "from bifrost import stage_events as se\nprint(json.dumps(se.cut_time(sys.argv[1])))"
CLEAN = "from bifrost import stage_events_cleanup as c\nrc, rep = c.run(sys.argv[1], 1800000000.0)\nprint(json.dumps([rc, rep['why']]))"
CRED = ("import asyncio\nfrom bifrost import stage_events_store as st\n"
        "class N:\n    async def connect(self, url, **kw):\n        print(json.dumps([kw['user'], kw['password']]))\n"
        "        class C:\n            def jetstream(s):\n                return 1\n        return C()\n"
        "asyncio.run(st.connect(N(), cred=sys.argv[1], environ={}))")
ENSURE = "import types\nsys.modules['nats'] = types.ModuleType('nats')      # no real nats needed: the cred read comes first\nfrom bifrost import stage_events_store as st\nsys.exit(st.main(['ensure']))"


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.d = self._td.name
        self.fifo = os.path.join(self.d, "fifo")
        os.mkfifo(self.fifo)
        self.link = os.path.join(self.d, "link")
        os.symlink(self.fifo, self.link)

    def put(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, "wb") as fh:
            fh.write(data)
        return p

    def sparse(self, name):
        p = os.path.join(self.d, name)
        with open(p, "wb") as fh:
            fh.truncate(BIG)
        return p

    def state(self, kind, source):
        """A state folder whose file `kind` is a symlink or copy of `source` (a fifo path, or a file path)."""
        st = os.path.join(self.d, "st_" + kind + str(abs(hash(source)) % 10**6))
        os.mkdir(st)
        os.symlink(source, os.path.join(st, kind))
        return st


class CutFile(Base):
    NC = [None, "the cut file could not be read: OSError"]

    def test_cut_time_refuses_a_fifo_and_a_symlink_to_a_fifo(self):
        for f in (self.fifo, self.link):
            st = self.state("stage_events_cut.json", f)
            r = run(CUT, st)
            self.assertEqual((r.returncode, json.loads(r.stdout), r.stderr), (0, self.NC, ""), f)

    def test_cut_time_refuses_an_over_cap_file_and_bad_utf8(self):
        st = os.path.join(self.d, "big")
        os.mkdir(st)
        os.rename(self.sparse("x"), os.path.join(st, "stage_events_cut.json"))
        self.assertEqual(json.loads(run(CUT, st).stdout), [None, "the cut file could not be read: ValueError"])
        bad = os.path.join(self.d, "bad")
        os.mkdir(bad)
        with open(os.path.join(bad, "stage_events_cut.json"), "wb") as fh:
            fh.write(b'{"ts": 1\xff}')
        self.assertEqual(json.loads(run(CUT, bad).stdout), [None, "the cut file could not be read: UnicodeDecodeError"])

    def test_cut_time_valid_file_unchanged(self):
        st = os.path.join(self.d, "ok")
        os.mkdir(st)
        with open(os.path.join(st, "stage_events_cut.json"), "w") as fh:
            fh.write('{"ts": 1700000000.5, "x": "\u00e9"}\n')
        self.assertEqual(json.loads(run(CUT, st).stdout), [1700000000.5, None])


class ModeFile(Base):
    DUAL = [1, "REFUSED: the mode is dual, not log: there is no cut and the old files stay"]

    def mode_dir(self, source):
        st = os.path.join(self.d, "m" + str(abs(hash(source)) % 10**6))
        os.mkdir(st)
        os.symlink(source, os.path.join(st, "stage_events.mode"))
        return st

    def test_mode_file_fifo_and_symlink_to_fifo_count_as_dual(self):
        for f in (self.fifo, self.link):
            r = run(CLEAN, self.mode_dir(f))
            self.assertEqual((r.returncode, json.loads(r.stdout), r.stderr), (0, self.DUAL, ""), f)

    def test_mode_file_over_cap_and_bad_utf8_count_as_dual_not_a_traceback(self):
        for f in (self.sparse("big"), self.put("bad", b"log\xff")):
            r = run(CLEAN, self.mode_dir(f))
            self.assertEqual((r.returncode, json.loads(r.stdout), r.stderr), (0, self.DUAL, ""), f)

    def test_mode_file_valid_log_still_reaches_the_cut_check(self):
        st = os.path.join(self.d, "ok")
        os.mkdir(st)
        with open(os.path.join(st, "stage_events.mode"), "w") as fh:
            fh.write(" log\r\n")
        self.assertEqual(json.loads(run(CLEAN, st).stdout), [2, "NOT CHECKED: the cut file could not be read: FileNotFoundError"])


class CredFile(Base):
    def test_cred_file_fifo_and_symlink_to_fifo_are_refused(self):
        for f in (self.fifo, self.link):
            r = run(CRED, f)
            self.assertNotEqual(r.returncode, 0, f)
            self.assertIn("OSError: fifo is not a regular file" if f == self.fifo else "OSError: link is not a regular file", r.stderr)

    def test_cred_file_over_cap_and_bad_utf8_are_refused(self):
        r = run(CRED, self.sparse("big"))
        self.assertIn("ValueError: file too big", r.stderr)
        r = run(CRED, self.put("bad", b"user:pa\xffss"))
        self.assertIn("UnicodeDecodeError", r.stderr)

    def test_cred_file_valid_unchanged(self):
        r = run(CRED, self.put("cred", b" bot:p:ss \n"))
        self.assertEqual((r.returncode, json.loads(r.stdout)), (0, ["bot", "p:ss"]))

    def test_ensure_with_a_fifo_cred_prints_one_not_checked_line_exit_2(self):
        os.makedirs(os.path.join(self.d, "wo"))
        os.mkfifo(os.path.join(self.d, "wo", "nats.cred"))
        env = dict(os.environ, HOME=self.d)
        r = run(ENSURE, env=env)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (2, "NOT CHECKED: stage stream not checked: OSError\n", ""))


class PureModule(unittest.TestCase):
    """The tower copies stage_events.py ALONE next to ledger_guard.py (tower-patch/test_ledger_guard_stage_events.py does the same): it must import without regfile."""
    def test_stage_events_imports_standalone_without_regfile(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(ENGINE, "bifrost", "stage_events.py"), "rb") as src, open(os.path.join(d, "stage_events.py"), "wb") as dst:
            dst.write(src.read())
        try:
            r = subprocess.run([sys.executable, "-c", "import sys\nsys.path.insert(0, %r)\nimport stage_events\nprint(stage_events.cut_time(%r)[0] is None)" % (d, d)],
                               cwd=d, capture_output=True, text=True, timeout=5)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        self.assertEqual((r.returncode, r.stdout.strip(), r.stderr.strip()), (0, "True", ""))


if __name__ == "__main__":
    unittest.main()
