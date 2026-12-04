"""W3-3b: tools/ledger_recompute_daily.py runs ledger.recompute on a read-only ledger and prints ONE line; it writes nothing."""
import contextlib
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import ledger_recompute_daily as rd  # noqa: E402
from bifrost import db, ledger  # noqa: E402

BAD = json.dumps({"state": "2", "work": "active", "done_check_failed": False})


def env(t, sid, typ, ts=1000, **extra):
    if typ == "READY_CHECK_PASSED":
        extra.setdefault("body_hash", "h0")      # the writer refuses a ready event with no hash
    return {"ticket": t, "source": "gh", "source_id": sid, "event": {"type": typ, **extra}, "actor": "builder-login", "role": "Builder", "ts": ts}


class Job(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db = os.path.join(self.d.name, "l.db")
        con = db.migrate(db.connect(self.db))
        for t in ("T1", "T2", "T3", "T4", "T5", "T6", "T7"):
            ledger.submit(con, env(t, t + "a", "TICKET_CREATED"), writer="Builder")
            ledger.submit(con, env(t, t + "b", "READY_CHECK_PASSED", 1100), writer="Builder")
        con.commit()
        con.close()

    def go(self, path=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = rd.main(["--db", path or self.db, "--day", "2026-11-28"])
        return code, out.getvalue()

    def tamper(self, *tickets):
        con = sqlite3.connect(self.db)
        for t in tickets:
            con.execute("UPDATE ticket_state SET state = ? WHERE ticket = ?", (BAD, t))
        con.commit()
        con.close()

    def md5(self):
        return hashlib.md5(Path(self.db).read_bytes()).hexdigest()

    def test_a_clean_ledger_is_ok(self):
        code, out = self.go()
        self.assertEqual((code, out), (0, "recompute 2026-11-28 tickets=7 differences=0 ok\n"))

    def test_a_tampered_ticket_is_an_alert_naming_it(self):
        self.tamper("T3")
        code, out = self.go()
        self.assertEqual(code, 0)
        self.assertIn("differences=1 ALERT", out.splitlines()[0])
        self.assertIn("T3:", out)

    def test_more_than_five_differences_are_cut_and_the_cut_is_said(self):
        self.tamper("T1", "T2", "T3", "T4", "T5", "T6", "T7")
        code, out = self.go()
        self.assertIn("differences=7 ALERT", out)
        self.assertIn("2 more not shown", out)
        self.assertEqual(sum(1 for t in ("T1:", "T2:", "T3:", "T4:", "T5:", "T6:", "T7:") if t in out), 5)

    def test_a_missing_file_is_not_checked(self):
        code, out = self.go(os.path.join(self.d.name, "none.db"))
        self.assertEqual(code, 2)
        self.assertIn("not_checked", out)

    def test_a_file_that_is_not_a_ledger_is_not_checked(self):
        p = os.path.join(self.d.name, "junk.db")
        Path(p).write_text("not sqlite")
        code, out = self.go(p)
        self.assertEqual(code, 2)
        self.assertIn("not_checked", out)

    def test_a_recompute_that_raises_is_not_a_pass(self):
        with mock.patch.object(ledger, "recompute", side_effect=RuntimeError("boom")):
            code, out = self.go()
        self.assertEqual(code, 2)
        self.assertIn("not_checked", out)
        self.assertNotIn(" ok", out)

    def test_the_ledger_file_is_unchanged_by_a_run(self):
        self.tamper("T2")
        before = self.md5()
        self.go()
        self.assertEqual(self.md5(), before)
        self.assertEqual(sorted(os.listdir(self.d.name)), ["l.db"])

    def test_the_day_comes_from_the_injected_clock(self):
        out = io.StringIO()
        import datetime
        with contextlib.redirect_stdout(out):
            code = rd.main(["--db", self.db], clock=lambda: datetime.datetime(2026, 1, 2, 3, tzinfo=rd.DUBAI))
        self.assertTrue(out.getvalue().startswith("recompute 2026-01-02 "))


if __name__ == "__main__":
    unittest.main()
