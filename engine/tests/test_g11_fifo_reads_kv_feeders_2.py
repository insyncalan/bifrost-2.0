"""Row 2101 (F2c2): backfill_gates --github-json and gh_state_write --facts refuse a non-regular input file (a FIFO, a symlink to one) with ONE NOT CHECKED line and exit 2,
instead of blocking in open() for ever. A valid file is read as before. Every run is a subprocess under timeout 5 (a hang fails fast). HOME is an empty folder: no KV is reached.
DoD-1..3 are the three tests (test_dod_1_..., test_dod_2_..., test_dod_3_...)."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
NOKV = "live KV not reachable"


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "home").mkdir()
        self.env = dict(os.environ, HOME=str(self.d / "home"))
        os.mkfifo(self.d / "ff")
        os.symlink(self.d / "ff", self.d / "ln")

    def run_tool(self, tool, opt, path):
        cmd = [sys.executable, str(TOOLS / tool), "--kv", opt, str(path)]
        try:
            p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=5, env=self.env)
        except subprocess.TimeoutExpired:
            self.fail("%s %s hung for 5 seconds on a non-regular input file (open() blocked)" % (tool, opt))
        return p.returncode, (p.stdout + p.stderr).strip()

    def refused(self, tool, opt, name, word):
        rc, text = self.run_tool(tool, opt, self.d / name)
        self.assertEqual(rc, 2, text)
        self.assertEqual(text.count("\n"), 0, text)
        self.assertNotIn("Traceback", text)
        self.assertEqual(text, "NOT CHECKED: %s: %s is not a regular file" % (word, name))


class Fifo(Base):
    def test_dod_1_backfill_gates_github_json_fifo_refused(self):
        self.refused("backfill_gates.py", "--github-json", "ff", "github-json file")
        self.assertEqual(sorted(os.listdir(self.d)), ["ff", "home", "ln"])

    def test_dod_2_gh_state_write_facts_fifo_refused(self):
        self.refused("gh_state_write.py", "--facts", "ff", "facts file")
        self.assertEqual(sorted(os.listdir(self.d)), ["ff", "home", "ln"])

    def test_dod_3_valid_file_still_read_and_symlink_to_fifo_refused(self):
        (self.d / "good").write_text('{"prs": []}')
        rc, text = self.run_tool("backfill_gates.py", "--github-json", self.d / "good")
        self.assertEqual(rc, 2)
        self.assertIn(NOKV, text)
        (self.d / "good").write_text("{}")
        rc, text = self.run_tool("gh_state_write.py", "--facts", self.d / "good")
        self.assertEqual(rc, 2)
        self.assertIn(NOKV, text)
        self.refused("backfill_gates.py", "--github-json", "ln", "github-json file")
        self.refused("gh_state_write.py", "--facts", "ln", "facts file")


if __name__ == "__main__":
    unittest.main()
