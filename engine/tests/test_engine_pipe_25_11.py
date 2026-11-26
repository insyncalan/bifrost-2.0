"""Lang's list 6, D5 (25-11 02:55), reproduced: xengine never compared the answer's id, so a call that was interrupted left its answer in the pipe and the NEXT call, on another ticket, was stored with the
first one's state and answered 'accepted'. An answer is now used only for the call that asked; after an interrupted call the worker is started afresh (it keeps no state of its own).
LIMIT: one call at a time per engine (a lock); a worker that dies in the middle of a call is an error for that call, the next one gets a fresh worker."""
import json
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
from bifrost.xengine import XEngine, view  # noqa: E402
from xhelpers import XT  # noqa: E402


class Pipe:
    """Stands in for the worker's stdout; `trouble` is run once, in place of the next readline."""

    def __init__(self, real, trouble):
        self.real, self.trouble = real, trouble

    def readline(self, *a):
        if self.trouble:
            t, self.trouble = self.trouble, None
            return t(self.real)
        return self.real.readline(*a)

    def __getattr__(self, name):
        return getattr(self.real, name)


def interrupt(real):
    raise KeyboardInterrupt()


def half_then_interrupt(real):
    real.read(5)
    raise KeyboardInterrupt()


class Answers(unittest.TestCase):
    def setUp(self):
        self.e = XEngine()
        self.addCleanup(self.e.close)

    def trouble(self, what):
        self.e._p.stdout = Pipe(self.e._p.stdout, what)

    def rows(self, con):
        return {r["ticket"]: view(json.loads(r["snapshot"]))["owner"] for r in con.execute("SELECT ticket, snapshot FROM tickets")}

    def test_an_interrupted_call_never_gives_its_answer_to_the_next_ticket(self):
        for what in (interrupt, half_then_interrupt):
            con = db.migrate(db.connect())
            for t in ("800", "801"):
                ledger.submit(con, {"ticket": t, "event": {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, "signed_by": "Head", "order_ref": "c" + t, "ts": 100}, self.e)
            self.trouble(what)
            with self.assertRaises(KeyboardInterrupt):
                ledger.submit(con, {"ticket": "800", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "o800", "ts": 200}, self.e)
            r = ledger.submit(con, {"ticket": "801", "event": {"kind": "OWNER_SET", "owner": "banner"}, "signed_by": "Head", "order_ref": "o801", "ts": 300}, self.e)
            self.assertEqual((r["status"], self.rows(con)), ("accepted", {"800": None, "801": "banner"}), what.__name__)
            r = ledger.submit(con, {"ticket": "800", "event": {"kind": "OWNER_SET", "owner": "cap"}, "signed_by": "Head", "order_ref": "o800", "ts": 400}, self.e)
            self.assertEqual((r["status"], self.rows(con)), ("accepted", {"800": "cap", "801": "banner"}), what.__name__)
            before = [tuple(x) for x in con.execute("SELECT * FROM tickets ORDER BY ticket")]
            ledger.rebuild(con, self.e)
            self.assertEqual([tuple(x) for x in con.execute("SELECT * FROM tickets ORDER BY ticket")], before)

    def test_an_answer_with_another_id_is_an_error_never_used(self):
        for wrong in (lambda a: dict(a, id=a["id"] + 1), lambda a: dict(a, id=a["id"] - 1), lambda a: {k: v for k, v in a.items() if k != "id"}, lambda a: dict(a, id=str(a["id"]))):
            self.trouble(lambda real, w=wrong: json.dumps(w(json.loads(real.readline()))) + "\n")
            with self.assertRaises(RuntimeError):
                self.e.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, 100)
            self.assertEqual(view(self.e.decide(None, "Head", {"kind": "CREATED", "hash": "v2", "points": ["AP2"]}, 100))["body_hash"], "v2")

    def test_a_line_that_is_not_json_or_a_dead_worker_is_an_error_and_the_next_call_works(self):
        def dead(real):
            self.e._p.kill()
            self.e._p.wait()
            return real.readline()
        for what in (lambda real: "not json\n", lambda real: "", dead):
            self.trouble(what)
            with self.assertRaises(RuntimeError):
                self.e.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, 100)
            self.assertEqual(view(self.e.decide(None, "Head", {"kind": "CREATED", "hash": "v2", "points": ["AP2"]}, 100))["body_hash"], "v2")

    def test_the_fresh_worker_runs_on_the_same_gate_files(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        for f in (ROOT / "rulesets").glob("*.json"):
            shutil.copy(f, d)
        p = Path(d) / "PT_MAP_CI.json"
        rs = json.loads(p.read_text())
        rs["required_checks"] = ["only this"]
        p.write_text(json.dumps(rs))
        for how in ("start", "reload"):
            e = XEngine(d) if how == "start" else XEngine()
            self.addCleanup(e.close)
            if how == "reload":
                e.reload(d)
            e._p.stdout = Pipe(e._p.stdout, interrupt)
            with self.assertRaises(KeyboardInterrupt):
                e.decide(None, "Head", {"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, 100)
            t = XT(3, engine=e)
            self.assertEqual(t.s["blocked_by"], "only this is missing", how)

    def test_many_threads_each_get_their_own_answer(self):
        bad = []

        def work(n):
            for k in range(20):
                h = f"v{n}-{k}"
                if view(self.e.decide(None, "Head", {"kind": "CREATED", "hash": h, "points": [h]}, 100))["body_hash"] != h:
                    bad.append(h)
        ts = [threading.Thread(target=work, args=(n,)) for n in range(6)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
