"""P8 D7: install.md names the command that builds the snapshot from the ledger, and that command exists (its --help lists --ledger and --out)."""
import os
import re
import subprocess
import sys
import unittest

ENGINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALL = os.path.join(os.path.dirname(ENGINE), "docs", "p8-release", "install.md")


class InstallNamesTheSnapshotCommand(unittest.TestCase):
    def test_1_the_documented_snapshot_command_exists_and_takes_ledger_and_out(self):
        with open(INSTALL, encoding="utf-8") as f:
            text = f.read()
        m = re.search(r"python3 (release/cut_snapshot\.py) --ledger", text)
        self.assertIsNotNone(m, "install.md does not name the standalone snapshot command (release/cut_snapshot.py --ledger ...)")
        r = subprocess.run([sys.executable, m.group(1), "--help"], cwd=ENGINE, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        for flag in ("--ledger", "--out"):
            self.assertIn(flag, r.stdout)


if __name__ == "__main__":
    unittest.main()
