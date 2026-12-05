"""Row 2041 (D3): db.connect makes the TARGET of a symlinked ledger path private (0600)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db  # noqa: E402


class SymlinkPerms(unittest.TestCase):
    def setUp(self):
        self.old = os.umask(0o022)
        self.addCleanup(os.umask, self.old)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_existing_symlink_to_a_0644_db(self):
        target = os.path.join(self.tmp.name, "real.db")
        db.connect(target).close()
        os.chmod(target, 0o644)
        link = os.path.join(self.tmp.name, "link.db")
        os.symlink(target, link)
        db.connect(link).close()
        self.assertEqual(os.stat(target).st_mode & 0o077, 0)

    def test_dangling_symlink(self):
        target = os.path.join(self.tmp.name, "new.db")
        link = os.path.join(self.tmp.name, "dangling.db")
        os.symlink(target, link)
        con = db.connect(link)
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("CREATE TABLE t (a)")
        self.assertEqual(os.stat(target).st_mode & 0o077, 0)
        for ext in ("-wal", "-shm"):
            if os.path.exists(target + ext):
                self.assertEqual(os.stat(target + ext).st_mode & 0o077, 0, ext)
        con.close()

    def test_plain_path_still_0600(self):
        p = Path(self.tmp.name, "plain.db")
        db.connect(p).close()
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
