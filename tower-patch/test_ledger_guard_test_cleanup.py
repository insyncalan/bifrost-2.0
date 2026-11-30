"""ledger_guard_test_cleanup.patch applied to a temp copy of tower-ref/ledger_guard.py: the pure refusal rules of remove_test_key, no bucket."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref")
OK = {"title": "check_moves test key"}
class T(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.f = os.path.join(c.tmp, "ledger_guard.py"); shutil.copy(os.path.join(REF, "ledger_guard.py"), c.f)
        subprocess.run(["patch", "-s", c.f, os.path.join(HERE, "ledger_guard_test_cleanup.patch")], check=True)
        sys.modules.pop("ledger_guard", None); sys.path.insert(0, c.tmp)
        import importlib; c.m = importlib.import_module("ledger_guard")
    @classmethod
    def tearDownClass(c):
        sys.path.remove(c.tmp); sys.modules.pop("ledger_guard", None); shutil.rmtree(c.tmp, ignore_errors=True)
    def test_ok(self):
        self.assertIsNone(self.m.test_key_refusal("_test/step1", "Hawkeye", "cleanup", OK))
    def test_refused(self):
        r = self.m.test_key_refusal
        for key, by, why, row in (("12", "x", "r", OK), ("_keeper_prs", "x", "r", OK), ("_test/a/b", "x", "r", OK), ("_test/", "x", "r", OK),
                                  ("_test/s", "", "r", OK), ("_test/s", "  ", "r", OK), ("_test/s", "x", "", OK),
                                  ("_test/s", "x", "r", {"title": "other"}), ("_test/s", "x", "r", {}), ("_test/s", "x", "r", None)):
            self.assertIsInstance(r(key, by, why, row), str, (key, by, why, row))
    def test_function_refuses_before_any_bucket_use(self):
        import asyncio
        for key, by in (("12", "x"), ("_keeper_prs", "x"), ("_test/a/b", "x"), ("_test/s", "")):
            with self.assertRaises(self.m.DirectWriteRefused):
                asyncio.run(self.m.remove_test_key(None, key, by=by, reason="r"))
if __name__ == "__main__": unittest.main()
