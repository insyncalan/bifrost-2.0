"""P2-18a-9: the operator commands move off the old modules; cli.py and views_build.py import none of them.
Run: cd engine && python3 -m unittest tests.test_p2_18a_commands

TestNoOldImports reads the real source files and lists every import statement in them (also the
ones inside a function), resolved to the full module name. A file passes when none of xengine,
rulesets, scheduler, bifrost.lint, bifrost.diagram is imported from it.
TestOperatorCommands (one case per command, ported or refused with a retire line) is NOT written
here: the row does not say what a port looks like, so that part waits for the build."""
import ast
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
CLI = ENGINE / "bifrost" / "cli.py"
VIEWS = ENGINE / "tower" / "views_build.py"
OLD = ("xengine", "rulesets", "scheduler", "lint", "diagram")


def imported(path, package):
    """Every module name a file imports, in full (bifrost.xengine), in source order.
    `from . import a` gives package.a; `from .m import x` gives package.m; `import a.b` gives a.b."""
    names = []
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package + ("." + node.module if node.module else "")
                names += [base + "." + a.name for a in node.names] if not node.module else [base]
            else:
                mod = node.module
                names += [mod + "." + a.name for a in node.names] if mod == "bifrost" else [mod]
    return names


def old_ones(path, package, name):
    return [m for m in imported(path, package) if m == "bifrost." + name or m.startswith("bifrost." + name + ".")]


class TestNoOldImports(unittest.TestCase):
    def test_the_two_files_exist(self):
        self.assertEqual((CLI.is_file(), VIEWS.is_file()), (True, True))

    def test_the_scan_sees_the_real_imports(self):
        got = imported(CLI, "bifrost")
        for want in ("bifrost.db", "bifrost.envelope", "bifrost.ledger", "bifrost.readapi", "bifrost.roles", "bifrost.common"):
            self.assertIn(want, got)
        self.assertEqual([m for m in imported(VIEWS, "tower") if m.startswith("bifrost")], ["bifrost.dume", "bifrost.readapi"])

    def test_cli_imports_no_old_module(self):
        for name in OLD:
            with self.subTest(module=name):
                self.assertEqual(old_ones(CLI, "bifrost", name), [])

    def test_views_build_imports_no_old_module(self):
        for name in OLD:
            with self.subTest(module=name):
                self.assertEqual(old_ones(VIEWS, "tower", name), [])


if __name__ == "__main__":
    unittest.main()
