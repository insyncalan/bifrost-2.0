"""C7: tools/qa_tick.py, the caller of bifrost.qa_tick. Dry by default (a copy of the ledger, the file is byte-identical after); a ticket in QA is handled as in test_p3_qa_tick;
a bad db or facts file exits 2; --apply writes only through qa_tick (apply step -> qa_submit)."""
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
import qa_tick as cli  # noqa: E402
from bifrost import db, ledger  # noqa: E402

H, B = "a" * 40, "b" * 40
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
BODY = "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n"
AT = "2026-11-30T01:00:00+00:00"
LINES = [{"check": c, "ticket": "T1", "head": H, "result": "pass", "run_id": 1, "finished_at": AT} for c in ("test_honesty", "scope", "ci")]


def facts():
    return {"start": {"repo": "/r", "head": H, "base": B, "verdict_heads": [], "facts_verdict": False},
            "named": {"body": BODY, "added": ["tests/test_p3_x.py::test_one"]},
            "reads": {"head": H, "need": NEED, "reads": [], "oks": [], "author": "x"},
            "order": {"head": H, "need": NEED, "lines": LINES},
            "apply": {"head": H, "need": NEED, "lines": LINES}}


def env(ev, sid, ts):
    return {"ticket": "T1", "source": "gh", "source_id": sid, "event": ev, "actor": "dume", "role": "Dum-E", "ts": ts}


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        con = db.migrate(db.connect(self.path))
        evs = ({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, {"type": "BUILD_ENTRY_CHECKED", "result": "pass"},
               {"type": "BUILD_EXIT_CHECKED", "result": "pass", "head": H})
        for i, e in enumerate(evs, 1):
            self.assertEqual(ledger.submit(con, env(e, "s%d" % i, i))["status"], "accepted")
        con.close()
        self.fp = os.path.join(self.d, "f.json")

    def stage(self):
        con = db.connect(self.path)
        try:
            return json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket = 'T1'").fetchone()[0])["state"]
        finally:
            con.close()

    def main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--db", self.path, "--facts", self.fp, *args])
        return code, out.getvalue()

    def test_dry_run_leaves_the_db_byte_identical_and_prints_the_line_and_plan(self):
        self.assertEqual(self.stage(), "3")
        Path(self.fp).write_text(json.dumps({"T1": facts()}))
        before = Path(self.path).read_bytes()
        code, out = self.main()
        self.assertEqual(code, 0)
        self.assertEqual(Path(self.path).read_bytes(), before)
        self.assertTrue(out.startswith("QA tick (shadow): seen 1, started 0, applied 0, not checked 0"))
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual((rep["applied"], rep["shadow"]), (False, True))
        self.assertTrue(rep["would"].startswith("QA tick (live): seen 1, started 1, applied 1"))
        self.assertEqual(len(rep["plan"]["apply"]), 1)
        self.assertEqual(rep["plan"]["apply"][0]["verdict"], "QA_PASSED")
        self.assertEqual(len(rep["plan"]["start"]), 1)

    def test_a_ticket_in_qa_goes_through_the_five_steps(self):
        Path(self.fp).write_text(json.dumps({"T1": facts()}))
        code, out = self.main()
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual([r["step"] for r in rep["items"][0]["results"]], ["start", "named", "reads", "order", "apply"])
        self.assertEqual([r["result"] for r in rep["items"][0]["results"]], ["ok"] * 5)
        self.assertEqual(rep["not_checked"], [])

    def test_missing_facts_is_not_checked_not_a_pass(self):
        Path(self.fp).write_text("{}")
        code, out = self.main("--apply")
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual((code, len(rep["not_checked"])), (0, 3))
        self.assertEqual(self.stage(), "3")

    def test_bad_input_exits_2(self):
        for text in ("not json", "[1]", json.dumps({"T1": "x"})):
            Path(self.fp).write_text(text)
            self.assertEqual(self.main()[0], 2, text)
        Path(self.fp).write_text("{}")
        bad = os.path.join(self.d, "none.db")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--db", bad, "--facts", self.fp]), 2)
        Path(bad).write_text("garbage")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--db", bad, "--facts", self.fp]), 2)

    def test_apply_writes_through_qa_tick_and_a_rerun_adds_nothing(self):
        Path(self.fp).write_text(json.dumps({"T1": facts()}))
        code, out = self.main("--apply")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("QA tick (live): seen 1, started 1, applied 1"))
        self.assertEqual(self.stage(), "4")
        n = Path(self.path).read_bytes()
        self.assertEqual(self.main("--apply")[0], 0)                  # T1 is no longer in QA
        self.assertEqual(Path(self.path).read_bytes(), n)


if __name__ == "__main__":
    unittest.main()
