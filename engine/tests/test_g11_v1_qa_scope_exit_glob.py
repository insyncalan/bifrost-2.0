"""Follow-up of row 2012 (G11): qa_scope guards the glob tools/exit_tick*.py, not only tools/exit_tick.py. Reads the tools folder and calls the pure guarded(); no tool run, no git, no KV, no clock."""
import os
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import qa_scope  # noqa: E402


class ExitTickGlob(unittest.TestCase):
    def test_every_exit_tick_file_on_disk_is_guarded(self):
        names = sorted(f for f in os.listdir(ROOT / "tools") if re.fullmatch(r"exit_tick[^/]*\.py", f))
        self.assertIn("exit_tick.py", names)
        self.assertIn("exit_tick_kv.py", names)
        self.assertEqual([n for n in names if not qa_scope.guarded("tools/" + n)], [])

    def test_a_future_exit_tick_file_and_only_that_glob(self):
        self.assertTrue(qa_scope.guarded("tools/exit_tick_future.py"))
        for p in ("tools/exit_ticker.txt", "tools/exit_tick/x.py", "docs/exit_tick_kv.py", "tools/other_exit_tick.py", "tools/exit_tick_kv.pyc"):
            self.assertFalse(qa_scope.guarded(p), p)

    def test_the_doc_names_the_glob(self):
        self.assertIn("`tools/exit_tick*.py`", (ROOT / "docs" / "qa-scope-install.md").read_text())


if __name__ == "__main__":
    unittest.main()
