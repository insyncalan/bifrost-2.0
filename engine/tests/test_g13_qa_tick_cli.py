"""C7: tools/qa_tick.py, the caller of bifrost.qa_tick, on the live KV ledger (KVLedger; the tests pass plain row dicts, no fake KV). No second ledger copy, no sqlite. Dry by default = plan only from the recording callbacks:
zero puts on the KV. --apply without --state is NOT CHECKED (G11 R4, row 1889: with --state it writes, see test_g11_qa_apply_live): exit 2, zero puts. Only tickets at engine stage 3 are looked at."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import qa_tick as cli  # noqa: E402
from bifrost import kv_ledger  # noqa: E402

H, B = "a" * 40, "b" * 40
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
BODY = "DoD-1 | x | engine/tests/test_p3_x.py::A::test_one\n"
AT = "2026-11-30T01:00:00+00:00"
LINES = [{"check": c, "ticket": "T1", "head": H, "result": "pass", "run_id": 1, "finished_at": AT} for c in ("test_honesty", "scope", "ci")]
ROWS = {"1": {"row": 1, "stage": 3, "stage_numbering": 2, "sub_state": "qa", "qa_assignee": "hawkeye"}, "2": {"row": 2, "stage": 2, "stage_numbering": 2}, "3": {"row": 3, "stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge"}}


def facts():
    return {"start": {"repo": "/r", "head": H, "base": B, "verdict_heads": [], "facts_verdict": False},
            "named": {"body": BODY, "added": ["tests/test_p3_x.py::test_one"]},
            "reads": {"head": H, "need": NEED, "reads": [], "oks": [], "author": "x"},
            "order": {"head": H, "need": NEED, "lines": LINES},
            "apply": {"head": H, "need": NEED, "lines": LINES}}


class Handle:
    """What open_live gives the CLI: rows() and close() only; every write method is absent, so a put would raise."""
    def __init__(self, rows):
        self._rows, self.closed = rows, False

    def rows(self):
        return dict(self._rows)

    def failed_lines(self):
        return list(getattr(self, "failed", []))

    def close(self):
        self.closed = True


class Cli(unittest.TestCase):
    def setUp(self):
        self.h = Handle(ROWS)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def main(self, facts_obj, *args):
        fp = os.path.join(self.tmp.name, "f.json")
        Path(fp).write_text(facts_obj if isinstance(facts_obj, str) else json.dumps(facts_obj))
        out = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: self.h), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--kv", "--facts", fp, *args])
        return code, out.getvalue()

    def test_dry_run_makes_zero_puts_on_the_kv_and_prints_the_line_and_plan(self):
        code, out = self.main({"1": facts()})
        self.assertEqual(code, 0)
        self.assertEqual(self.h._rows, ROWS)                          # zero puts: the handle has no write method and the rows are unchanged
        self.assertTrue(self.h.closed)
        self.assertTrue(out.startswith("QA tick (shadow): seen 1, started 0, applied 0, not checked 0"))
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual((rep["applied"], rep["shadow"]), (False, True))
        self.assertTrue(rep["would"].startswith("QA tick (live): seen 1, started 1, applied 1"))
        self.assertEqual(rep["plan"]["apply"][0]["verdict"], None)    # a plan only: nothing is submitted, no verdict is made up
        self.assertEqual(len(rep["plan"]["apply"]), 1)
        self.assertEqual(len(rep["plan"]["start"]), 1)

    def test_only_the_tickets_at_engine_stage_3_are_seen(self):
        code, out = self.main({"1": facts(), "2": facts(), "3": facts()})
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual([i["ticket"] for i in rep["items"]], ["1"])

    def test_a_ticket_in_qa_goes_through_the_five_steps(self):
        code, out = self.main({"1": facts()})
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual([r["step"] for r in rep["items"][0]["results"]], ["start", "named", "reads", "order", "apply"])
        self.assertEqual([r["result"] for r in rep["items"][0]["results"]], ["ok"] * 5)
        self.assertEqual(rep["not_checked"], [])

    def test_missing_facts_is_not_checked_not_a_pass(self):
        code, out = self.main({})
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual((code, len(rep["not_checked"])), (2, 3))     # any NOT CHECKED exits 2, as the other tools

    def test_a_failed_read_key_is_not_checked_exit_2(self):
        self.h.failed = ["NOT CHECKED: read of ticket 9 failed: TimeoutError"]
        code, out = self.main({"1": facts()})
        rep = json.loads(out.split("\n", 1)[1])
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: read of ticket 9 failed: TimeoutError", rep["not_checked"])

    def test_a_row_outside_the_rules_or_stage_range_is_not_checked_exit_2(self):
        for bad in ({"row": 7, "stage": 3, "stage_numbering": 2, "sub_state": "bogus"}, {"row": 7, "stage": 99, "stage_numbering": 2}, {"row": 7, "stage": 0, "stage_numbering": 2, "sub_state": "qa"}):
            self.h = Handle({**ROWS, "7": bad})
            code, out = self.main({"1": facts()})
            rep = json.loads(out.split("\n", 1)[1])
            self.assertEqual(code, 2, bad)
            self.assertEqual([i["ticket"] for i in rep["items"]], ["1"], bad)   # the good ticket is still done
            self.assertTrue(any(isinstance(n, str) and "ticket 7" in n and n.startswith("NOT CHECKED") for n in rep["not_checked"]), bad)

    def test_bad_facts_exit_2(self):
        for text in ("not json", "[1]", json.dumps({"1": "x"})):
            self.assertEqual(self.main(text)[0], 2, text)

    def test_dry_run_makes_zero_puts(self):                           # AP8 (row 1889): the dry run, and --state alone, stay plan-only
        for extra in ((), ("--state", os.path.join(self.tmp.name, "s.json"))):
            code, out = self.main({"1": facts()}, *extra)
            self.assertEqual(code, 0)
            self.assertEqual(self.h._rows, ROWS)                       # the handle has no write method: a put would raise
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "s.json")))

    def test_apply_is_not_checked_exit_2_and_writes_nothing(self):   # RENAMED (row 1889) from test_apply_is_not_checked_exit_2_and_writes_nothing: --apply is real now, only --apply with no --state stays NOT CHECKED
        code, out = self.main({"1": facts()}, "--apply")
        self.assertEqual(code, 2)
        self.assertEqual(self.h._rows, ROWS)
        self.assertEqual(out.strip(), "1: " + cli.KV_LINE)

    def test_kv_not_reachable_exits_2_with_its_one_line(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        fp = os.path.join(self.tmp.name, "f.json")
        Path(fp).write_text("{}")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
            code = cli.main(["--kv", "--facts", fp])
        self.assertEqual((code, err.getvalue().strip()), (2, "NOT CHECKED: live KV not reachable: x"))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli.main(["--facts", "x.json"])                           # the sqlite mode is gone: --kv is required


if __name__ == "__main__":
    unittest.main()
