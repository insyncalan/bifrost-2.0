"""G11 v1 row NEW-N9: engine/bifrost/merge_driver.py is marked unused and pinned, not wired. Mergify does the batching and the halving; queue_tick only labels. Reads files and runs the old tests; nothing is written."""
import ast
import hashlib
import inspect
import os
import re
import unittest

from bifrost import merge_driver as m

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
UNUSED = "UNUSED (row NEW-N9): no tool calls this module; Mergify does the batching and the halving, tools/queue_tick.py only labels, tools/merge_failed_tick.py takes MERGE_FAILED."
REST_SHA256 = "d9bdbfc132f6f34a79024a4d5b1a2c8a911e8088d3be221597c72604133960e9"   # the docstring of main c92ea03f
NAMES = ("drive_halving", "drive_merge", "drive_merge_failed")
OPS = {"pr.get", "commit.checks", "issue.comments.list", "issue.label.add"}


def _py_files(*dirs):
    for d in dirs:
        for base, _, files in os.walk(os.path.join(ROOT, d)):
            for f in sorted(files):
                if f.endswith(".py"):
                    yield os.path.join(base, f)


def _tree(path):
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), path)


def _imports(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            out.add(n.module or "")
            out.update(a.name for a in n.names)
    return out


class Marked(unittest.TestCase):
    def test_docstring_starts_with_the_unused_line_and_keeps_the_rest(self):
        first, rest = m.__doc__.split("\n", 1)
        self.assertEqual(first, UNUSED)
        self.assertEqual(hashlib.sha256(rest.encode()).hexdigest(), REST_SHA256)
        self.assertIn("LIMIT: the halving has no done set", rest)

    def test_the_old_driver_and_batching_tests_still_pass(self):
        suite = __import__("unittest").defaultTestLoader.loadTestsFromNames(["tests.test_c8_merge_driver", "tests.test_w6_0_batching"])
        res = unittest.TestResult()
        suite.run(res)
        self.assertGreater(res.testsRun, 0)
        self.assertEqual((len(res.failures), len(res.errors)), (0, 0), [str(x[0]) for x in res.failures + res.errors])

    def test_live_defaults_and_refusals_are_unchanged(self):
        for name, live_kw in (("drive_halving", "write"), ("drive_merge", "write"), ("drive_merge_failed", "rework")):
            fn = getattr(m, name)
            self.assertIs(inspect.signature(fn).parameters["live"].default, False, name)
            args = {"drive_halving": ([], lambda g: None, lambda p: None), "drive_merge": ([], lambda t: None), "drive_merge_failed": ([], lambda t: None)}[name]
            with self.assertRaises(m.DriverError, msg=name):
                fn(*args, live=True)
            with self.assertRaises(m.DriverError, msg=name):
                fn(*args, live=True, **{live_kw: None})


class Pin(unittest.TestCase):
    def test_no_tool_or_engine_module_imports_the_merge_driver(self):
        own = os.path.join(ROOT, "engine", "bifrost", "merge_driver.py")
        seen = 0
        for path in _py_files("tools", os.path.join("engine", "bifrost")):
            if path == own:
                continue
            seen += 1
            tree = _tree(path)
            self.assertFalse([i for i in _imports(tree) if "merge_driver" in i], path)
            for n in ast.walk(tree):
                name = n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None
                self.assertNotIn(name, NAMES, "%s names %s: a caller needs this row's text changed" % (path, name))
        self.assertGreater(seen, 10)

    def test_queue_tick_stays_read_then_label_only(self):
        ops = set()
        for f in ("queue_tick.py", "queue_tick_run.py"):
            tree = _tree(os.path.join(ROOT, "tools", f))
            for i in _imports(tree):
                self.assertNotIn("merge_driver", i, f)
                self.assertNotIn("merge_path", i, f)
            if f != "queue_tick.py":
                continue
            for n in ast.walk(tree):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("call", "send") and n.args:
                    a = n.args[0]
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        ops.add(a.value)
        self.assertEqual(ops, OPS)

    def test_mergify_config_still_does_the_batching(self):
        with open(os.path.join(ROOT, ".mergify.yml"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertRegex(text, r"(?m)^queue_rules:")
        self.assertRegex(text, r"(?m)^\s+batch_size:\s*\d+")
        self.assertRegex(text, r"(?m)^\s+-\s*label = queue\s*$")


if __name__ == "__main__":
    unittest.main()
