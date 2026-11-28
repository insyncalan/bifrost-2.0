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
from xhelpers import XE, XT  # noqa: E402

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

    def test_a_flag_before_the_command_is_still_retired(self):
        con = seeded()
        before = events(con)
        rc, lines = run(con, ["--db", "never-opened.db", "correct", "1500", "1", "--pin", "--reason", "r", "--expires", "9999999999", "--by", "x", "--apply"])
        self.assertEqual((rc, len(lines), lines[0].startswith("RETIRED: correct "), events(con)), (1, 1, True, before), lines)
        self.assertFalse(Path("never-opened.db").exists())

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


REL = ["release", "1500", "1.3.9", "--by", "w"]
DIS = ["dispose", "1500", "shipped", "--ref", "f", "--reason", "r", "--by", "w"]
UNDO = {"release": {"kind": "RELEASE_SET", "release": "none"}, "dispose": {"kind": "DISPOSED", "disposition": "superseded", "ref": "g", "reason": "x"}}


def stage3(path=None):
    con = db.migrate(db.connect(path) if path else db.connect())
    for n, (by, ev, ts) in enumerate(XT(3).log):
        assert ledger.submit(con, {"ticket": "1500", "event": ev, "signed_by": by, "order_ref": "o%d" % n, "ts": ts}, XE)["status"] == "accepted"
    return con


def send(con, by, ev, ref, ts):
    assert ledger.submit(con, {"ticket": "1500", "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)["status"] == "accepted"


class TestGenericOnReleaseDispose(unittest.TestCase):
    """What the CLI does for any command, kept alive on the two commands that stay (release, dispose): retry, two writers, saved file, dry-run copy, dead worker."""

    def apply(self, con, argv, engine=XE, now=1_700_100_000):
        out = []
        rc = cli.main(list(argv) + ["--apply"], con=con, engine=engine, out=out.append, now=now)
        return rc, " ".join(out)

    def test_retry_is_already_applied_and_a_command_undone_since_is_applied_again(self):
        for name, argv in (("release", REL), ("dispose", DIS)):
            with self.subTest(name):
                con = stage3()
                self.assertEqual(self.apply(con, argv, now=1_700_100_060)[0], 0)
                n = events(con)
                rc, out = self.apply(con, argv, now=1_700_100_120)
                self.assertEqual((rc, events(con), "already applied" in out), (0, n, True), out)
                send(con, "Head", UNDO[name], "u1", 1_700_100_180)
                rc, out = self.apply(con, argv, now=1_700_100_240)
                self.assertEqual((rc, events(con), "already applied" in out), (0, n + 2, False), out)

    def test_two_writers_another_event_between_read_and_write_is_exit_3_and_nothing_of_ours_is_written(self):
        class Slow:
            versions = XE.versions

            def __init__(me, fn):
                me.fn = fn

            def decide(me, *a, **k):
                got = XE.decide(*a, **k)
                fn, me.fn = me.fn, None
                if fn:
                    fn()
                return got
        for name, argv in (("release", REL), ("dispose", DIS)):
            with self.subTest(name):
                con = stage3()
                n = events(con)
                rc, out = self.apply(con, argv, Slow(lambda: send(con, "FDE", {"kind": "ACTIVITY", "what": "a push"}, "a1", 1_700_100_030)), now=1_700_100_060)
                self.assertEqual((rc, events(con)), (3, n + 1), out)
                self.assertIn("row 1500 changed while writing", out)
                self.assertEqual(self.apply(con, argv, now=1_700_100_120)[0], 0)
                self.assertEqual(events(con), n + 2)

    def test_the_cli_works_on_a_saved_file_call_after_call(self):
        with tempfile.TemporaryDirectory() as d:
            f = str(Path(d) / "s.db")
            stage3(f).close()
            for argv in (REL, DIS):
                out = []
                self.assertEqual(cli.main(argv + ["--apply", "--db", f], engine=XE, out=out.append, now=1_700_100_000), 0, out)
            con = db.migrate(db.connect(f))
            self.assertEqual(con.execute("SELECT COUNT(*) FROM events WHERE order_ref LIKE 'CLI-1500-%'").fetchone()[0], 2)

    def test_a_dry_run_makes_no_file_and_changes_none(self):
        with tempfile.TemporaryDirectory() as d:
            gone = Path(d) / "typo.db"
            out = []
            rc = cli.main(REL + ["--db", str(gone)], engine=XE, out=out.append, now=1000)
            self.assertEqual((rc, out[0].startswith("database could not be opened, NOT CHECKED ("), sorted(p.name for p in Path(d).iterdir())), (2, True, []), out)
            f = Path(d) / "l.db"
            stage3(str(f)).close()
            before = f.read_bytes()
            out = []
            self.assertEqual(cli.main(REL + ["--db", str(f)], engine=XE, out=out.append, now=1000), 0)
            self.assertTrue(out[0].startswith("DRY RUN row 1500 release"), out)
            self.assertEqual(f.read_bytes(), before)

    def test_a_dead_worker_is_exit_2_and_nothing_is_written(self):
        class Dies:
            versions = XE.versions

            def decide(me, *a, **k):
                raise RuntimeError("the xstate worker died")
        con = stage3()
        n = events(con)
        for argv in (REL, DIS):
            for flag in ((), ("--apply",)):
                out = []
                rc = cli.main(list(argv) + list(flag), con=con, engine=Dies(), out=out.append, now=1000)
                self.assertEqual((rc, events(con), out[0].startswith("the machine did not answer, NOT CHECKED")), (2, n, True), out)


if __name__ == "__main__":
    unittest.main()
