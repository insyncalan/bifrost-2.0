"""G13 (plan C12): tools/reentry_tick.py is the dry caller for reentry_queue + pickup_plan. It writes nothing."""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from bifrost import db, red_marker
from tests.test_p2_reentry import seed, stop

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import reentry_tick  # noqa: E402

HEAD = "a" * 40


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = reentry_tick.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Tick(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db = os.path.join(self.d.name, "l.sqlite")

    def ledger(self, stopped=()):
        con = db.migrate(db.connect(self.db))
        for i, t in enumerate(stopped):
            seed(con, t)
            stop(con, t, 2000 + i)
        con.close()

    def file(self, name, obj):
        p = os.path.join(self.d.name, name)
        with open(p, "w") as fh:
            json.dump(obj, fh)
        return p

    def digest(self):
        with open(self.db, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()

    def test_a_stopped_ticket_comes_first(self):
        self.ledger(["7"])
        q = self.file("q.json", ["3", "7"])
        code, out, _ = run("--db", self.db, "--queue", q)
        got = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(got["queue"], ["7", "3"])
        self.assertEqual(got["stopped"], ["7"])

    def test_a_skipped_ticket_is_listed_with_its_reason(self):
        self.ledger(["7"])
        q = self.file("q.json", ["3"])
        bad = {"ticket": "7", "head": HEAD, "stamp": "stale"}
        f = self.file("f.json", {"7": bad})
        code, out, _ = run("--db", self.db, "--queue", q, "--facts", f)
        got = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(got["enter"], [])
        skipped = {s["ticket"]: s["why"] for s in got["skipped"]}
        self.assertEqual(sorted(skipped), ["3", "7"])
        self.assertTrue(skipped["7"])
        self.assertTrue(skipped["3"][0].startswith("not checked"))

    def test_empty_ledger_gives_an_empty_plan(self):
        self.ledger()
        code, out, _ = run("--db", self.db)
        got = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual((got["stopped"], got["queue"], got["enter"], got["skipped"]), ([], [], [], []))

    def test_unreadable_db_exits_2(self):
        code, out, err = run("--db", os.path.join(self.d.name, "missing.sqlite"))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("not checked", err)
        self.assertFalse(os.path.exists(os.path.join(self.d.name, "missing.sqlite")))
        junk = os.path.join(self.d.name, "junk.sqlite")
        Path(junk).write_bytes(b"not a database" * 50)
        self.assertEqual(run("--db", junk)[0], 2)

    def test_db_is_byte_identical_after_the_run(self):
        self.ledger(["7", "8"])
        before = self.digest()
        q = self.file("q.json", ["3"])
        self.assertEqual(run("--db", self.db, "--queue", q)[0], 0)
        self.assertEqual(self.digest(), before)
        self.assertEqual(red_marker.stopped_tickets(db.connect(self.db)), [("7", 2000), ("8", 2001)])


if __name__ == "__main__":
    unittest.main()
