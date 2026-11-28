"""P2-18a-9: the operator commands move off the old modules; cli.py and views_build.py import none of them.
Run: cd engine && python3 -m unittest tests.test_p2_18a_commands

TestNoOldImports reads the real source files and lists every import statement in them (also the
ones inside a function), resolved to the full module name. A file passes when none of xengine,
rulesets, scheduler, bifrost.lint, bifrost.diagram is imported from it.
TestOperatorCommands: correct, unpin, own, setpr, verdict, sizereason are retired (one `RETIRED: <cmd> ...`
line, exit 1, no event, also with --apply); release and dispose are left as they are for P2-18a-6."""
import ast
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
CLI = ENGINE / "bifrost" / "cli.py"
VIEWS = ENGINE / "tower" / "views_build.py"
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger  # noqa: E402
from xhelpers import XE  # noqa: E402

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


RETIRED = {
    "correct": ["correct", "1500", "1", "--pin", "--reason", "r", "--expires", "9999999999", "--by", "x"],
    "unpin": ["unpin", "1500", "--reason", "r", "--by", "x"],
    "own": ["own", "1500", "cap", "--by", "x"],
    "setpr": ["setpr", "1500", "100", "--reason", "r", "--by", "x"],
    "verdict": ["verdict", "1500", "DONE", "--ref", "x", "--by", "x"],
    "sizereason": ["sizereason", "1500", "--reason", "big", "--by", "x"],
}


def seeded(path=None):
    con = db.migrate(db.connect(path) if path else db.connect())
    ledger.submit(con, {"ticket": "1500", "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"], "author_actor": "pm"}, "signed_by": "Head", "order_ref": "o1", "ts": 100}, XE)
    return con


def run(con, argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli.main(list(argv), con=con, engine=XE, out=print, now=1000)
    return rc, buf.getvalue().splitlines()


def events(con):
    return con.execute("SELECT COUNT(*) FROM events").fetchone()[0]


class TestOperatorCommands(unittest.TestCase):
    def check(self, cmd, extra=()):
        con = seeded()
        before = events(con)
        rc, lines = run(con, RETIRED[cmd] + list(extra))
        self.assertEqual(rc, 1)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("RETIRED: %s " % cmd), lines[0])
        self.assertNotIn("DRY RUN", lines[0])
        self.assertEqual(events(con), before)

    def test_correct_retired(self):
        self.check("correct")

    def test_unpin_retired(self):
        self.check("unpin")

    def test_own_retired(self):
        self.check("own")

    def test_setpr_retired(self):
        self.check("setpr")

    def test_verdict_retired(self):
        self.check("verdict")

    def test_sizereason_retired(self):
        self.check("sizereason")

    def test_sizereason_clear_retired(self):
        con = seeded()
        rc, lines = run(con, ["sizereason", "1500", "--clear", "--by", "x"])
        self.assertEqual((rc, lines[0].startswith("RETIRED: sizereason ")), (1, True), lines)

    def test_apply_writes_no_event_for_a_retired_command(self):
        for cmd in RETIRED:
            with self.subTest(cmd=cmd), tempfile.TemporaryDirectory() as d:
                f = str(Path(d) / "b.db")
                con = seeded(f)
                before = events(con)
                rc, lines = run(con, RETIRED[cmd] + ["--apply", "--db", f])
                self.assertEqual(rc, 1)
                self.assertTrue(lines[0].startswith("RETIRED: %s " % cmd), lines)
                self.assertEqual(events(con), before)

    def test_release_and_dispose_still_work_as_before(self):
        con = seeded()
        rc, lines = run(con, ["release", "1500", "1.3.9", "--by", "w"])
        self.assertEqual(rc, 0, lines)
        self.assertTrue(lines[0].startswith("DRY RUN"), lines)
        rc, lines = run(con, ["dispose", "1500", "superseded", "--ref", "x", "--reason", "r", "--by", "w"])
        self.assertTrue(lines[0].startswith("DRY RUN") or lines[0].startswith("REFUSED"), lines)
        self.assertFalse(lines[0].startswith("RETIRED"))


if __name__ == "__main__":
    unittest.main()
