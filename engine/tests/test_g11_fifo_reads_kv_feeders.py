"""Row 2054 group 2 part F2c: the KV feeder tools (feed_events --events, live_gates_write --facts, make_rows --rows-in/--merged-in, merge_tick --events, read_record_write --reads,
reentry_tick --queue/--facts, merge_failed_tick --events) refuse a non-regular input file (a FIFO, a symlink to one) through exit_tick.open_regular BEFORE open, exit 2, with the line each tool
already prints for an unreadable input, instead of blocking in open() for ever. A file over 8 MB is one line, no traceback. A valid file is read as before.
Every run is a subprocess under a 20 second timeout (a hang fails fast). HOME is an empty folder: no KV is ever reached."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
NOKV = "live KV not reachable"
# (site name, tool, argv before the input path(s), which input is under test, expected refusal word, valid content)
SITES = [
    ("feed_events --events", "feed_events.py", ["--kv", "--events", "@"], "NOT CHECKED: the events file could not be read", "[]"),
    ("live_gates_write --facts", "live_gates_write.py", ["--kv", "--facts", "@"], "NOT CHECKED: facts file: ff is not a regular file", "{}"),
    ("make_rows --rows-in", "make_rows.py", ["--rows-in", "@", "--merged-in", "%", "--out", "OUT"], "NOT CHECKED: PATH: OSError", "[]"),
    ("make_rows --merged-in", "make_rows.py", ["--rows-in", "%", "--merged-in", "@", "--out", "OUT"], "NOT CHECKED: PATH: OSError", "[]"),
    ("merge_tick --events", "merge_tick.py", ["--kv", "--events", "@"], "NOT CHECKED: events file: ff is not a regular file", "[]"),
    ("read_record_write --reads", "read_record_write.py", ["--kv", "--reads", "@"], "NOT CHECKED: reads file: ff is not a regular file", "[]"),
    ("reentry_tick --queue", "reentry_tick.py", ["--kv", "--queue", "@"], "not checked: ff is not a regular file", "[]"),
    ("reentry_tick --facts", "reentry_tick.py", ["--kv", "--facts", "@"], "not checked: ff is not a regular file", "{}"),
    ("merge_failed_tick --events", "merge_failed_tick.py", ["--kv", "--events", "@"], "NOT CHECKED: the events file could not be read", "[]"),
]
WRAP = """
import os, runpy, sys
tool, target, away = sys.argv[1], sys.argv[2], sys.argv[3]
real = os.open
state = {"n": 0}
def swap(path, *a, **k):
    if state["n"] == 0 and os.fspath(path) == target:
        state["n"] = 1
        os.rename(target, away)
        os.mkfifo(target)
    return real(path, *a, **k)
os.open = swap
sys.argv = [tool] + sys.argv[4:]
sys.path.insert(0, os.path.dirname(tool))
runpy.run_path(tool, run_name="__main__")
"""


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "home").mkdir()
        self.env = dict(os.environ, HOME=str(self.d / "home"), BIFROST_HEARTBEATS=str(self.d / "beats.jsonl"))
        os.mkfifo(self.d / "ff")
        os.symlink(self.d / "ff", self.d / "ln")
        (self.d / "okfile").write_text("[]")

    def argv(self, site, path, n=0):
        out = []
        for x in site[2]:
            out.append(path if x == "@" else str(self.d / "okfile") if x == "%" else str(self.d / ("out%d" % n)) if x == "OUT" else x)
        return out

    def run_site(self, site, path, pre=None, n=0):
        cmd = [sys.executable] + (["-c", WRAP, str(TOOLS / site[1]), path, str(self.d / "away")] if pre else [str(TOOLS / site[1])]) + self.argv(site, path, n)
        try:
            p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=20, env=self.env)
        except subprocess.TimeoutExpired:
            self.fail("%s hung for 20 seconds on a non-regular input file (open() blocked)" % site[0])
        return p.returncode, (p.stdout + p.stderr)

    def want(self, site, path):
        return site[3].replace("PATH", path).replace("ff is", os.path.basename(path) + " is")

    def one_line(self, site, rc, text, word):
        self.assertEqual(rc, 2, site[0] + ": " + text)
        self.assertEqual(text.strip().count("\n"), 0, site[0] + ": " + text)
        self.assertNotIn("Traceback", text, site[0])
        if word:
            self.assertEqual(text.strip(), word, site[0])


class Feed(Base):
    def fifo_refused(self, idx):
        for s in [SITES[i] for i in idx]:
            with self.subTest(s[0]):
                rc, text = self.run_site(s, str(self.d / "ff"))
                self.one_line(s, rc, text, self.want(s, str(self.d / "ff")))

    def test_feed_events_events_refuses_a_fifo(self):
        self.fifo_refused([0])

    def test_live_gates_write_refuses_a_fifo(self):
        self.fifo_refused([1])

    def test_make_rows_refuses_a_fifo_on_either_input(self):
        self.fifo_refused([2, 3])

    def test_merge_tick_refuses_a_fifo(self):
        self.fifo_refused([4])

    def test_read_record_write_refuses_a_fifo(self):
        self.fifo_refused([5])

    def test_reentry_tick_refuses_a_fifo_on_queue_and_facts(self):
        self.fifo_refused([6, 7])

    def test_merge_failed_tick_refuses_a_fifo(self):
        self.fifo_refused([8])

    def test_feed_events_read_json_refuses_a_fifo(self):
        code = ("import sys; sys.path.insert(0, %r); import feed_events\n"
                "try:\n    feed_events._read_json(sys.argv[1])\nexcept OSError as e:\n    print('OSError')\n"
                "else:\n    print('READ')" % str(TOOLS))
        ok = self.d / "state.json"
        ok.write_text('{"last_id": 3}')
        for name, want in (("ff", "OSError"), ("ln", "OSError"), ("state.json", "READ")):
            with self.subTest(name):
                try:
                    p = subprocess.run([sys.executable, "-c", code, str(self.d / name)], cwd=str(ROOT), capture_output=True, text=True, timeout=5, env=self.env)
                except subprocess.TimeoutExpired:
                    self.fail("feed_events._read_json hung for 5 seconds on %s (open() blocked)" % name)
                self.assertEqual((p.returncode, p.stdout.strip()), (0, want), p.stderr)

    def test_symlink_to_fifo_refused(self):
        for s in SITES:
            with self.subTest(s[0]):
                rc, text = self.run_site(s, str(self.d / "ln"))
                self.one_line(s, rc, text, self.want(s, str(self.d / "ln")))

    def test_symlink_to_regular_file_refused(self):
        os.symlink(self.d / "okfile", self.d / "lr")
        for s in SITES:
            with self.subTest(s[0]):
                rc, text = self.run_site(s, str(self.d / "lr"))
                self.one_line(s, rc, text, self.want(s, str(self.d / "lr")))

    def test_over_8mb_is_one_line(self):
        with open(self.d / "big", "wb") as f:
            f.truncate(9 * 1024 * 1024)
        for s in SITES:
            with self.subTest(s[0]):
                rc, text = self.run_site(s, str(self.d / "big"))
                self.one_line(s, rc, text, None)
                self.assertTrue("could not be read" in text or "OSError" in text or "ValueError" in text or "too big" in text, text)

    def test_valid_file_is_read_as_before(self):
        for i, s in enumerate(SITES):
            with self.subTest(s[0]):
                (self.d / "good").write_text(s[4])
                rc, text = self.run_site(s, str(self.d / "good"), n=i)
                if s[1] == "make_rows.py":
                    self.assertEqual((rc, text.strip()), (0, "rows=0 old_merged=0"), s[0])
                else:
                    self.assertEqual(rc, 2, s[0])
                    if s[1] == "merge_tick.py":      # row 2361: merge_tick always writes, so it loads the tower Dum-E client before it opens the KV; with an empty HOME that is the first NOT CHECKED
                        self.assertTrue(NOKV in text or "Dum-E cannot be reached" in text, text)
                    else:
                        self.assertIn(NOKV, text, s[0])

    def test_big_boundary_exact_8mb_is_read(self):
        pad = " " * (8 * 1024 * 1024 - 2)
        (self.d / "edge").write_text("[]" + pad)
        rc, text = self.run_site(SITES[2], str(self.d / "edge"))
        self.assertEqual((rc, text.strip()), (0, "rows=0 old_merged=0"))


class Race(Base):
    def test_swap_to_fifo_between_check_and_open(self):
        for i, s in enumerate(SITES):
            with self.subTest(s[0]):
                p = self.d / ("race%d" % i)
                p.write_text(s[4])
                rc, text = self.run_site(s, str(p), pre=True, n=i)
                self.one_line(s, rc, text, None)
                self.assertTrue((self.d / "away").exists(), s[0] + ": the swap did not run")
                (self.d / "away").unlink()


if __name__ == "__main__":
    unittest.main()
