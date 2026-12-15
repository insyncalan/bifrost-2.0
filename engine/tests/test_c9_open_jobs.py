"""Row 1871 (plan C9, piece 2): the rework driver reads its open jobs from a record, not from a json flag. --db: outbox rows of kind REWORK_JOB whose payload has no closed_at;
--kv: the optional row field rework_job {head, lead, opened_at, closed_at}. A record that cannot be read is NOT CHECKED, never 'no open job'. The json flag open_job is refused."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import rework_tick as rt  # noqa: E402
import test_g13_rework_tick as g13  # noqa: E402
from bifrost import db, kv_ledger  # noqa: E402

H, H2, OLD = "a" * 40, "c" * 40, "b" * 40
BAD = {"honesty": H, "named_tests": OLD, "affected_tests": H}
R4 = {"stage": 4, "sub_state": "rework", "stage_numbering": 2}


def facts(fixed=H, lead="lead-a"):
    f = g13.facts(proofs=BAD, lead=lead)
    f["fixed_head"] = f["read_head"] = fixed
    return f


class Db(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        self.con = db.migrate(db.connect(self.path))
        g13.rework_ticket(self.con)

    def jobs(self):
        return [tuple(r) for r in self.con.execute("SELECT ticket, idem_key FROM outbox WHERE kind = ? ORDER BY id", (rt.JOB_KIND,)).fetchall()]







class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed = rows, failed or {}

    def rows(self):
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        pass


def job(**kw):
    j = {"head": H, "lead": "lead-a", "opened_at": "2026-12-01T09:00:00Z", "closed_at": None}
    j.update(kw)
    return j


class Kv(unittest.TestCase):
    def test_the_row_field_decides(self):
        rows = {"1": dict(R4, rework_job=job()), "2": dict(R4, rework_job=job(closed_at="2026-12-01T10:00:00Z")), "3": R4, "4": dict(R4, rework_job=job(closed_at=""))}
        out = rt.run_kv(Stub(rows), {k: facts() for k in rows})
        self.assertEqual(out["held"], ["1", "4"])                 # an empty closed_at ("" or None) is an open job
        self.assertEqual(sorted(j["ticket"] for j in out["jobs"]), ["2", "3"])
        self.assertEqual((out["not_checked"], out["writes"], out["applied"]), ([], 0, False))
        self.assertIn("rework_job", out["open_jobs_source"])

    def test_an_unreadable_record_is_not_checked_never_no_open_job(self):
        out = rt.run_kv(Stub({"2": dict(R4, rework_job="junk"), "3": dict(R4, rework_job=job())}, {"1": "ConnectionError"}), {k: facts() for k in "123"})
        self.assertEqual((out["jobs"], out["held"]), ([], ["3"]))
        whys = [x["why"] for x in out["not_checked"]]
        self.assertIn("NOT CHECKED: read of ticket 1 failed: ConnectionError", whys)
        self.assertEqual([x["ticket"] for x in out["not_checked"] if x["ticket"]], ["2"])

    def test_the_same_odd_closed_at_values_are_not_checked_on_the_kv_path(self):
        for odd in (0, False, [], {}, 5):
            with self.subTest(closed_at=odd):
                out = rt.run_kv(Stub({"1": dict(R4, rework_job=job(closed_at=odd))}), {"1": facts(H2)})
                self.assertEqual((out["jobs"], out["held"]), ([], []))
                self.assertEqual([x["ticket"] for x in out["not_checked"]], ["1"])
                self.assertIn("closed_at of the job record is not a string", out["not_checked"][0]["why"])


if __name__ == "__main__":
    unittest.main()
