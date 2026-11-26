"""25-11 07:43, the reader of 63e9784: 1 an interrupt just after the COMMIT was told as 'cannot rollback', with one stored event too few in the count (and in the CLI as 'nothing written'): it is an interrupt, and what is written is written;
6 a database that is a loop of links, 7 one that is no file (a FIFO): NOT CHECKED and exit 2, never a traceback, never a wait without an end. The others of that list are named in the CHECKLIST."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, importer, ledger  # noqa: E402
from xhelpers import XE, XT  # noqa: E402


class After:
    """A connection that is interrupted just after its n-th COMMIT."""

    def __init__(self, con, n=1):
        self.con, self.n = con, n

    def __getattr__(self, name):
        return getattr(self.con, name)

    def execute(self, sql, *a):
        r = self.con.execute(sql, *a)
        if sql == "COMMIT":
            self.n -= 1
            if self.n == 0:
                raise KeyboardInterrupt
        return r


def ledger_of(step=4):
    t = XT(step)
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        ledger.submit(con, {"ticket": "7", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)
    return con, t


class Interrupt(unittest.TestCase):
    def test_1_submit_says_the_interrupt_and_the_event_is_there(self):
        con, t = ledger_of()
        n = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        with self.assertRaises(KeyboardInterrupt):
            ledger.submit(After(con), {"ticket": "7", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "z", "ts": t.ts + 60}, XE)
        self.assertEqual((con.execute("SELECT COUNT(*) FROM events").fetchone()[0], con.in_transaction), (n + 1, False))

    def test_1_a_rebuild_too(self):
        con, t = ledger_of()
        with self.assertRaises(KeyboardInterrupt):
            ledger.rebuild(After(con), XE)
        self.assertFalse(con.in_transaction)

    def test_1_the_cli_does_not_say_that_nothing_was_written(self):
        con, t = ledger_of()
        said = []
        with self.assertRaises(KeyboardInterrupt):
            cli.main(["own", "7", "banner", "--by", "x", "--apply"], con=After(con), engine=XE, out=said.append, now=t.ts + 900)
        self.assertEqual(said, [])

    def test_1_before_the_commit_nothing_is_there(self):
        con, t = ledger_of()
        n = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]

        class Dies:
            versions = XE.versions

            def decide(self, *a, **k):
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            ledger.submit(con, {"ticket": "7", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "z", "ts": t.ts + 60}, Dies())
        self.assertEqual((con.execute("SELECT COUNT(*) FROM events").fetchone()[0], con.in_transaction), (n, False))


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / "c.json").write_text(json.dumps([{"row": 9, "stage": 5, "title": "t", "owner": "cap", "release": "1.3.6", "src": "x", "pr": 5}]))

    def tearDown(self):
        self.tmp.cleanup()

    def run_(self, *argv):
        import subprocess
        build = Path(__file__).resolve().parent.parent
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(build), str(build.parent / "src")]))
        r = subprocess.run([sys.executable, "-W", "ignore", "-m", *argv], cwd=build, env=env, capture_output=True, text=True, timeout=25)
        return r.returncode, r.stdout + r.stderr

    def check(self, *argv):
        rc, out = self.run_(*argv)
        self.assertEqual((rc, "Traceback" in out, "NOT CHECKED" in out), (2, False, True), (argv, out[-300:]))

    def test_6_a_loop_of_links(self):
        os.symlink(self.d / "b.db", self.d / "a.db")
        os.symlink(self.d / "a.db", self.d / "b.db")
        for more in ((), ("--apply",)):
            self.check("bifrost.importer", str(self.d / "c.json"), "--db", str(self.d / "a.db"), *more)
        self.check("bifrost.cli", "own", "9", "hill", "--by", "w", "--db", str(self.d / "a.db"))

    def test_7_a_fifo(self):
        os.mkfifo(self.d / "f.db")
        self.check("bifrost.importer", str(self.d / "c.json"), "--db", str(self.d / "f.db"))
        self.check("bifrost.cli", "own", "9", "hill", "--by", "w", "--db", str(self.d / "f.db"))


if __name__ == "__main__":
    unittest.main()
