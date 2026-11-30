"""G13 (forward row T22): tools/rework_tick.py gathers the rework facts from a json file, hands them to rework_driver.drive_rework and, only with --apply, writes REWORK_SUBMITTED (pass) to the ledger,
so a 4R ticket with a passing rework goes to 4. Dry by default; a failing rework stays in 4R; a failed write is NOT CHECKED and taken again next run."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import rework_tick as rt  # noqa: E402
from bifrost import db, ledger  # noqa: E402

H, OLD = "a" * 40, "b" * 40
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}


def env(ev, sid, ts, ticket="T1"):
    return {"ticket": ticket, "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


def rework_ticket(con, ticket="T1"):
    evs = ({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"},
           {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": OLD}, {"type": "QA_PASSED", "head": OLD}, {"type": "MERGE_FAILED", "head": OLD})
    for i, e in enumerate(evs, 1):
        assert ledger.submit(con, env(e, "%s-s%d" % (ticket, i), i, ticket))["status"] == "accepted"


def facts(proofs=None, lead="Stark"):
    return {"lead": lead, "failed_head": OLD, "fixed_head": H, "pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": GOOD if proofs is None else proofs, "read_head": H}


class Tick(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        self.con = db.migrate(db.connect(self.path))
        rework_ticket(self.con)

    def stage(self):
        r = self.con.execute("SELECT state FROM ticket_state WHERE ticket = 'T1'").fetchone()
        return json.loads(r[0])["state"]

    def count(self):
        return self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]

    def test_dry_writes_nothing(self):
        before = self.count()
        out = rt.run(self.path, {"T1": facts()}, apply=False, now=2000)
        self.assertEqual((out["applied"], out["writes"], out["queue"]), (False, 0, [{"ticket": "T1", "event": "MERGE_QUEUED"}]))
        self.assertEqual((self.count(), self.stage()), (before, "4R"))

    def test_apply_takes_a_4r_ticket_with_a_passing_rework_to_4_by_t22(self):
        out = rt.run(self.path, {"T1": facts()}, apply=True, now=2000)
        self.assertEqual((out["writes"], out["not_checked"], out["refused"]), (1, [], []))
        self.assertEqual(self.stage(), "4")
        row = self.con.execute("SELECT kind, role, head FROM event_log ORDER BY seq DESC LIMIT 1").fetchone()
        self.assertEqual(tuple(row), ("REWORK_SUBMITTED", "Dum-E", H))

    def test_a_failing_rework_stays_in_4r(self):
        before = self.count()
        out = rt.run(self.path, {"T1": facts(proofs={"honesty": H, "named_tests": OLD, "affected_tests": H})}, apply=True, now=2000)
        self.assertEqual((len(out["jobs"]), out["queue"]), (1, []))
        self.assertEqual((self.stage(), self.count()), ("4R", before))

    def test_a_rerun_is_a_no_op(self):
        rt.run(self.path, {"T1": facts()}, apply=True, now=2000)
        n = self.count()
        out = rt.run(self.path, {"T1": facts()}, apply=True, now=2100)
        self.assertEqual((out["writes"], out["queue"], self.count(), self.stage()), (0, [], n, "4"))

    def test_a_failed_write_is_not_checked_and_taken_again_next_run(self):
        def down(con, e, now=1):
            raise OSError("down")
        out = rt.run(self.path, {"T1": facts()}, apply=True, now=2000, submit=down)
        self.assertEqual((out["writes"], out["queue"], self.stage()), (0, [], "4R"))
        self.assertEqual(out["not_checked"][0]["ticket"], "T1")
        self.assertIn("write failed", out["not_checked"][0]["why"])
        again = rt.run(self.path, {"T1": facts()}, apply=True, now=2100)
        self.assertEqual((again["writes"], self.stage()), (1, "4"))

    def test_bad_input_exits_2(self):
        bad = os.path.join(self.d, "p.json")
        for text in ("not json", "[1]", json.dumps({"T1": "x"})):
            Path(bad).write_text(text)
            with contextlib.redirect_stderr(io.StringIO()) as err:
                code = rt.main(["--db", self.path, "--prs", bad])
            self.assertEqual(code, 2, text)
            self.assertIn("not checked", err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rt.main(["--db", os.path.join(self.d, "none.db"), "--prs", bad]), 2)


if __name__ == "__main__":
    unittest.main()
