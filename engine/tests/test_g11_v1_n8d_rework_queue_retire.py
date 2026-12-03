"""Row N8d: tools/rework_tick.py no longer writes a MERGE_QUEUED_REQUEST outbox row for a passed ticket (nothing reads it; the `queue` label comes from tools/queue_tick.py over the stage-4 KV rows).
Fakes only: a fake KV ledger, temp files; no real tool, KV, wo.py, crontab or clock."""
import ast
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))
from bifrost import db, kv_ledger  # noqa: E402
import queue_tick as qt  # noqa: E402
import rework_tick as rt  # noqa: E402
import test_g13_rework_tick as g13  # noqa: E402
import test_g13_rework_tick_kv_apply as kvt  # noqa: E402

KIND = "MERGE_QUEUED_REQUEST"


class Kv(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.prs = os.path.join(self.d.name, "p.json")
        self.out = os.path.join(self.d.name, "o.db")

    def run_apply(self, kv, prs):
        Path(self.prs).write_text(json.dumps(prs))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: kv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rt.main(["--kv", "--apply", "--outbox", self.out, "--prs", self.prs])
        return rc, out.getvalue(), err.getvalue()

    def outbox(self):
        if not os.path.exists(self.out):
            return []
        con = sqlite3.connect(self.out)
        try:
            return con.execute("SELECT ticket, kind FROM outbox ORDER BY id").fetchall()
        finally:
            con.close()

    def test_a_pass_moves_and_writes_no_queue_row(self):
        kv = kvt.FakeKV({"1": dict(kvt.OLD_NUM)})
        rc, out, err = self.run_apply(kv, {"1": kvt.facts()})
        rep = json.loads(out)
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual([(c["ticket"], c["step"], c["apply"], c["sub_state"]) for c in kv.calls], [("1", "4", True, "ready_to_merge")])
        self.assertEqual(kv.r["1"]["sub_state"], "ready_to_merge")
        self.assertEqual((rep["queue"], rep["applied"], rep["writes"], rep["not_checked"]), ([{"ticket": "1", "event": "MERGE_QUEUED"}], True, 1, []))
        self.assertEqual([r for r in self.outbox() if r[1] == KIND], [])
        self.assertEqual(self.outbox(), [])                                    # a pass writes no outbox row at all
        rc, out, err = self.run_apply(kv, {"1": kvt.facts()})                  # the rerun: at engine 4, nothing to take
        self.assertEqual((rc, len(kv.calls), self.outbox()), (0, 1, []))

    def test_a_fail_still_writes_its_job_row_once(self):
        kv = kvt.FakeKV({"1": dict(kvt.OLD_NUM)})
        for _ in range(2):
            rc, out, err = self.run_apply(kv, {"1": kvt.facts(kvt.BAD)})
        self.assertEqual((rc, kv.calls, self.outbox()), (0, [], [("1", rt.JOB_KIND)]))

    def test_a_failed_move_is_still_not_checked_and_the_queue_row_error_is_gone(self):
        kv = kvt.FakeKV({"1": dict(kvt.OLD_NUM)}, fail_move=True)
        rc, out, err = self.run_apply(kv, {"1": kvt.facts()})
        rep = json.loads(out)
        self.assertEqual((rc, kv.r["1"], self.outbox(), rep["queue"]), (2, kvt.OLD_NUM, [], []))
        self.assertTrue(rep["not_checked"] and all(x["why"].startswith("NOT CHECKED:") and x["ticket"] == "1" for x in rep["not_checked"]))
        kv = kvt.FakeKV({"1": dict(kvt.OLD_NUM)})
        kv.move = lambda ticket, step, cmd, reason, **k: dict(ticket=ticket, frm=5, to=6, sub="ready_to_merge", applied=False, rev=None)
        rc, out, err = self.run_apply(kv, {"1": kvt.facts()})
        self.assertEqual((rc, self.outbox(), json.loads(out)["queue"]), (2, [], []))
        self.assertNotIn("the queue row failed", Path(rt.__file__).read_text())
        self.assertNotIn("was written but the queue row", Path(rt.__file__).read_text())


class Db(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        self.con = db.migrate(db.connect(self.path))
        g13.rework_ticket(self.con)

    def rows(self):
        return [tuple(r) for r in self.con.execute("SELECT ticket, kind FROM outbox WHERE kind IN (?, ?) ORDER BY id", (rt.JOB_KIND, KIND)).fetchall()]

    def stage(self):
        return json.loads(self.con.execute("SELECT state FROM ticket_state WHERE ticket = 'T1'").fetchone()[0])["state"]

    def test_a_pass_submits_and_writes_no_queue_row_and_a_fail_still_writes_its_job_row(self):
        for now in (2000, 2100):
            rep = rt.run(self.path, {"T1": g13.facts()}, apply=True, now=now)
        self.assertEqual((self.stage(), self.rows(), rep["refused"], rep["not_checked"]), ("4", [], [], []))
        ev = self.con.execute("SELECT kind FROM event_log ORDER BY seq DESC LIMIT 1").fetchone()[0]
        self.assertEqual(ev, "REWORK_SUBMITTED")
        self.con.close()
        # a fail, on a second ticket at 4R in a fresh file: one job row per ticket and head, a rerun adds nothing
        path2 = os.path.join(self.d, "l2.db")
        con2 = db.migrate(db.connect(path2))
        g13.rework_ticket(con2)
        bad = {"honesty": g13.H, "named_tests": g13.OLD, "affected_tests": g13.H}
        for now in (3000, 3100):
            rt.run(path2, {"T1": g13.facts(proofs=bad)}, apply=True, now=now)
        got = [tuple(r) for r in con2.execute("SELECT ticket, kind FROM outbox WHERE kind IN (?, ?)", (rt.JOB_KIND, KIND)).fetchall()]
        con2.close()
        self.assertEqual(got, [("T1", rt.JOB_KIND)])


def _consts(tree, needle):
    return [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and needle in n.value]


class Pin(unittest.TestCase):
    def test_no_module_reads_or_writes_the_queue_request_kind(self):
        files = sorted((ROOT / "tools").glob("*.py")) + sorted((ROOT / "engine" / "bifrost").glob("*.py"))
        self.assertTrue(files)
        seen = {}
        for p in files:
            tree = ast.parse(p.read_text())
            hits = [n for n in _consts(tree, KIND) if not _is_docstring(tree, n)]
            names = [n for n in ast.walk(tree) if (isinstance(n, ast.Name) and n.id == "QUEUE_KIND") or (isinstance(n, ast.Attribute) and n.attr == "QUEUE_KIND")]
            if hits or names:
                seen[p.name] = (len(hits), len(names))
        # the one definition of the kind (a string and its name), and its one use in outbox_writer (which still takes a queue item); no other file
        self.assertEqual(seen, {"rework_tick.py": (1, 2)})

    def test_outbox_writer_still_takes_a_job_and_refuses_both_or_neither(self):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        con = db.migrate(db.connect(os.path.join(d, "l.db")))
        self.addCleanup(con.close)
        w = rt.outbox_writer(con, 5)
        w({"ticket": "T1", "job": {"ticket": "T1", "head": "a" * 40}, "queue": None})
        for bad in ({"ticket": "T1", "job": None, "queue": None}, {"ticket": "T1", "job": {"head": "a" * 40}, "queue": {"x": 1}, "head": "a" * 40}):
            with self.assertRaises(ValueError):
                w(bad)
        self.assertEqual([tuple(r) for r in con.execute("SELECT kind FROM outbox WHERE ticket = 'T1'").fetchall()], [(rt.JOB_KIND,)])

    def test_queue_tick_finds_the_moved_row_without_any_outbox_row(self):
        kv = kvt.FakeKV({"1": dict(kvt.OLD_NUM, pr=7)})
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d)
        out = os.path.join(d, "o.db")
        rep = rt.run_kv(kv, {"1": kvt.facts()}, now=5, apply=True, outbox=out)
        self.assertEqual((rep["writes"], rep["not_checked"], kv.r["1"]["sub_state"]), (1, [], "ready_to_merge"))
        con = sqlite3.connect(out)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)
        cands, nc = qt.candidates(kv.rows())
        self.assertEqual(([(t, pr) for t, pr, _ in cands], nc), ([("1", 7)], []))

    def test_docstring_names_queue_tick_not_a_request_row(self):
        tree = ast.parse(Path(rt.__file__).read_text())
        docs = [ast.get_docstring(tree)] + [ast.get_docstring(n) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in ("outbox_writer", "run_kv")]
        self.assertTrue(all(docs))
        for doc in docs:
            low = doc.lower()
            for bad in ("merge_queued", "queue request", "queue row", "queue rows"):
                self.assertNotIn(bad, low)
        self.assertIn("queue_tick", docs[0])


def _is_docstring(tree, node):
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr) and n.body[0].value is node:
            return True
    return False


class Hostile(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def go(self, kv, prs_path, outbox=None):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--kv", "--prs", prs_path] + (["--apply", "--outbox", outbox] if outbox else [])
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: kv), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rt.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def check(self, rc, out, err):
        self.assertEqual((rc, out), (2, ""), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertTrue(err.startswith("not checked:") or err.startswith("NOT CHECKED:"), err)
        self.assertNotIn("Traceback", err)

    def test_bad_prs_and_outbox_stay_not_checked_exit_2(self):
        p = os.path.join(self.d.name, "p.json")
        cases = {"folder": None, "baduni": b"\xff\xfe{\"1\": 1}", "nan": b"NaN", "deep": b"[" * 100 + b"]" * 100, "big": None}
        for name, data in cases.items():
            if name == "folder":
                target = os.path.join(self.d.name, "dir")
                os.mkdir(target)
            elif name == "big":
                target = p
                with open(p, "wb") as f:
                    f.write(b'{"1": "' + b"x" * (70 * 1024 * 1024) + b'"')
            else:
                target = p
                Path(p).write_bytes(data)
            with self.subTest(name):
                self.check(*self.go(kvt.FakeKV({}), target))
        fifo = os.path.join(self.d.name, "fifo")
        os.mkfifo(fifo)
        t = threading.Thread(target=lambda: open(fifo, "wb").close(), daemon=True)     # a writer that closes at once; the tool refuses a FIFO by fstat before opening, so no reader comes: daemon, and released below
        t.start()
        with self.subTest("fifo"):
            self.check(*self.go(kvt.FakeKV({}), fifo))
        os.close(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK))     # a reader appears and goes: the blocked writer opens, closes, ends
        t.join(10)
        self.assertFalse(t.is_alive())
        good = os.path.join(self.d.name, "good.json")
        Path(good).write_text(json.dumps({"1": kvt.facts()}))
        notdb = os.path.join(self.d.name, "notdb")
        Path(notdb).write_bytes(b"this is not a sqlite file" * 100)
        with self.subTest("outbox"):      # on main this is not a stderr line: the report goes to stdout with the ticket NOT CHECKED, exit 2 (the row text says one stderr line: NOT CHECKED here)
            kv = kvt.FakeKV({"1": dict(kvt.OLD_NUM)})
            rc, out, err = self.go(kv, good, outbox=notdb)
            rep = json.loads(out)
            self.assertEqual((rc, err, kv.calls, kv.r["1"]), (2, "", [], kvt.OLD_NUM))
            self.assertTrue(rep["not_checked"] and all(x["why"].startswith("NOT CHECKED:") for x in rep["not_checked"]))


if __name__ == "__main__":
    unittest.main()
