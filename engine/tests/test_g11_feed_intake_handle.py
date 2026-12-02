"""Row 1948: the live ticket intake closes the state file it reads (follow-up of Row 1918).
Reuses the fakes of test_g11_feed_intake.py (no edit of that file); the old fake loop is closed here in cleanup only."""
import gc
import os
import sys
import unittest
import warnings
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(HERE, "..")
TOOL = os.path.join(ENGINE, "..", "tools", "feed_events.py")
sys.path.insert(0, HERE)
from bifrost import kv_ledger  # noqa: E402
import test_g11_feed_intake as base  # noqa: E402


class Handle(base.Env):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.kvl.loop.close)

    def state_warnings(self, fn):
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            res = fn()
            gc.collect()
        return res, [x for x in w if issubclass(x.category, ResourceWarning) and self.state in str(x.message)]

    def test_the_state_read_leaves_no_resource_warning_on_a_normal_run(self):
        (res, bad) = self.state_warnings(lambda: self.apply([base.opened(2, 7)]))
        self.assertEqual(res[0], 0, res[1])
        self.assertEqual([str(x.message) for x in bad], [])

    def test_an_unreadable_state_file_is_not_checked_and_leaves_no_resource_warning(self):
        with open(self.state, "w") as f:
            f.write("[1]")

        def go():
            return self.run_main(["--kv", "--apply", "--state-file", self.state], fetch=self.boom, send=self.boom)
        (res, bad) = self.state_warnings(go)
        self.assertEqual(res[0], 2)
        self.assertIn("NOT CHECKED: the state file is not readable", res[1])
        self.assertEqual([str(x.message) for x in bad], [])

    def test_the_lock_handle_is_closed_on_a_normal_run_and_on_a_busy_run(self):
        import builtins
        import fcntl
        seen = []
        real = builtins.open

        def rec(file, *a, **k):
            fh = real(file, *a, **k)
            if str(file).endswith(".lock"):
                seen.append(fh)
            return fh
        with mock.patch.object(builtins, "open", rec):
            rc, out, err = self.apply([base.opened(2, 7)])
        self.assertEqual(rc, 0, out)
        holder = open(self.state + ".lock", "a")
        self.addCleanup(holder.close)
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with mock.patch.object(builtins, "open", rec):
            rc2, out2, err2 = self.run_main(["--kv", "--apply", "--state-file", self.state], fetch=self.boom, send=self.boom)
        self.assertEqual(rc2, 0)
        self.assertIn("feed intake busy", out2)
        self.assertEqual(len(seen), 2)
        self.assertEqual([f.closed for f in seen], [True, True])

    def test_no_open_call_is_nested_in_json_load_in_feed_events(self):
        import ast
        with open(TOOL) as f:
            tree = ast.parse(f.read())
        nested, loads = [], 0
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "load" \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "json":
                loads += 1
                for m in ast.walk(n):
                    if isinstance(m, ast.Call) and isinstance(m.func, ast.Name) and m.func.id == "open":
                        nested.append(m.lineno)
        self.assertGreaterEqual(loads, 1)
        self.assertEqual(nested, [])

    def test_the_two_old_tests_pass_under_python_m_unittest(self):
        import subprocess
        ids = ["tests.test_g11_feed_intake.Apply.test_create_goes_through_guard_write_create_only",
               "tests.test_g11_feed_intake.OneLedger.test_no_sqlite_and_no_fallback"]
        p = subprocess.run([sys.executable, "-m", "unittest", *ids], cwd=ENGINE, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Ran 2 tests", p.stderr)
        self.assertTrue(p.stderr.rstrip().endswith("OK"), p.stderr)

    def test_the_production_kvledger_close_closes_its_event_loop(self):
        kv = kv_ledger.KVLedger(object(), object(), "x")
        self.addCleanup(lambda: kv.loop.is_closed() or kv.loop.close())
        self.assertFalse(kv.loop.is_closed())
        kv.close()
        self.assertTrue(kv.loop.is_closed())


if __name__ == "__main__":
    unittest.main()
