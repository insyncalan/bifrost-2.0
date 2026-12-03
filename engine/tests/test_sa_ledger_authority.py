"""Row 2041 (Bifrost SA, BIF-02/06/07). AP3 first: a ledger db file is created with mode 0600. (AP1, AP2, AP4-AP6 wait for the rulings asked of Wanda.)"""
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db  # noqa: E402


class DbMode(unittest.TestCase):
    def test_ledger_db_is_mode_0600(self):
        old = os.umask(0o022)
        try:
            with tempfile.TemporaryDirectory() as d:
                p = os.path.join(d, "ledger.sqlite")
                con = db.migrate(db.connect(p))
                con.close()
                self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        finally:
            os.umask(old)

    def test_an_existing_db_keeps_its_mode_and_memory_makes_no_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "old.sqlite")
            open(p, "w").close()
            os.chmod(p, 0o640)
            db.connect(p).close()
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)
            here = os.getcwd()
            os.chdir(d)
            try:
                db.connect().close()
                self.assertEqual(sorted(os.listdir(d)), ["old.sqlite"])
            finally:
                os.chdir(here)


if __name__ == "__main__":
    unittest.main()
