"""Row 1959 (G11, follow-up of Row 1793 AP3): assigning a builder queues ONE board Team order. The assignment driver takes an injected `team` callable (called once after the good
row write, never after a refused or failed one); tools/builder_assign_tick.py --apply --outbox FILE wires it to board_extra.queue_team. Fakes and temporary files only."""
import contextlib
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import builder_assign_tick as tool  # noqa: E402
from bifrost import board_extra, builder_assign  # noqa: E402
from tests.test_builder_assign_tool import FakeKV  # noqa: E402

ROWS = {"1901": {"stage": 1, "stage_numbering": 2, "title": "t"}}


def run(argv, kvl, write=None, notify=None, picked=None):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = tool.main(argv, kvl=kvl, write=write, notify=notify, picked=picked)
    return code, out.getvalue()


def orders(path):
    con = sqlite3.connect(path)
    try:
        return [(t, json.loads(p), k) for t, p, k in con.execute("SELECT ticket, payload, idem_key FROM outbox WHERE kind = 'BOARD_SET' ORDER BY id")]
    finally:
        con.close()


class Wired(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.b = Path(self.d.name, "builders.json")
        self.b.write_text(json.dumps(["cap", "banner"]))
        self.ob = str(Path(self.d.name, "team.db"))

    def argv(self, *more):
        return ["1901", "--builders", str(self.b), "--apply", "--outbox", self.ob, *more]

    def test_assign_queues_one_team_order(self):
        seen = []
        rep = builder_assign.assign(ROWS, ["1901"], ["cap", "banner"], live=True, write=lambda i: None, notify=lambda i: None, team=seen.append, revs={"1901": 5})
        self.assertEqual(seen, [{"ticket": "1901", "builder": "cap"}])
        self.assertEqual(rep["not_checked"], [])
        code, _ = run(self.argv(), FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), write=lambda i: None, notify=lambda i: None, picked=["1901"])
        self.assertEqual(code, 0)
        self.assertEqual([(t, p) for t, p, _ in orders(self.ob)], [("1901", {"field": "team", "value": "cap"})])
        run(self.argv(), FakeKV({"1901": {"stage": 1, "stage_numbering": 2}}), write=lambda i: None, notify=lambda i: None, picked=["1901"])      # a repeat run: still ONE order
        self.assertEqual(len(orders(self.ob)), 1)
        self.assertEqual(orders(self.ob)[0][2], "BOARD_SET:1901:team:cap")

    def test_refused_assignment_queues_nothing(self):
        seen = []
        builder_assign.assign({"1901": {"stage": 1, "stage_numbering": 2, "builder": "B9"}}, ["1901"], ["cap"], live=True, write=lambda i: None, notify=lambda i: None, team=seen.append)
        builder_assign.assign(ROWS, ["1901"], ["cap"], live=False, write=None, notify=None, team=seen.append)               # shadow
        self.assertEqual(seen, [])

        def boom(item):
            raise RuntimeError("row moved")
        rep = builder_assign.assign(ROWS, ["1901"], ["cap"], live=True, write=boom, notify=lambda i: None, team=seen.append)   # a write that failed
        self.assertEqual(seen, [])
        self.assertEqual(len(rep["not_checked"]), 1)
        code, _ = run(self.argv(), FakeKV({"1901": {"stage": 1, "stage_numbering": 2, "builder": "B9"}}), write=lambda i: None, notify=lambda i: None, picked=["1901"])
        self.assertEqual(orders(self.ob) if Path(self.ob).exists() else [], [])

    def test_a_failed_team_order_is_not_checked_and_keeps_the_write(self):
        def bad(item):
            raise sqlite3.OperationalError("disk full")
        writes = []
        rep = builder_assign.assign(ROWS, ["1901"], ["cap"], live=True, write=writes.append, notify=lambda i: None, team=bad)
        self.assertEqual(len(writes), 1)
        self.assertEqual(rep["writes"], 1)
        self.assertEqual(len(rep["not_checked"]), 1)
        self.assertIn("team order", rep["not_checked"][0]["why"])

    def test_docstring_matches_the_wiring(self):
        doc = board_extra.__doc__ or ""
        i = doc.find("queue_team")
        para = doc[i:].split("\n\n", 1)[0]
        lines = [x for x in doc.splitlines() if "queue_team" in x and "NOT WIRED" in x]
        self.assertEqual(lines, [])
        self.assertNotIn("NOT WIRED", para)
        self.assertIn("tools/builder_assign_tick.py", doc)
        src = (Path(tool.__file__)).read_text()
        self.assertIn("queue_team(", src)


if __name__ == "__main__":
    unittest.main()
