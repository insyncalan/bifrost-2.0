"""P6 results reader: `qa.main results` takes in READY-MADE QA_CHECK_RESULT envelopes (the lines bifrost.qa_checks writes for the script checks scope and
test_honesty), one envelope per line, the same envelope the mapper made. It refuses (nothing queued, a message on stderr, exit 1) any line that is not such an
envelope of a script check. A line can never claim ci, mac, read or by_eye, so QA_PASSED cannot be forged. Fakes only; no GitHub, no real script."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
A, B = "a" * 40, "b" * 40
SCOPE_EXTRA = {"ok": False, "ticket": "1712", "changed": ["src/a.py", "src/b.py"], "extra": ["src/b.py"]}
HON_OK = {"ok": True, "files": ["tests/test_a.py"], "deleted": [], "skips": [], "asserts": [], "errors": []}
NOW = int(datetime.fromisoformat("2026-11-28T09:35:00+04:00").timestamp())                  # 5 minutes after the mapper's finish time
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}


def fake(code, out):
    return lambda argv, timeout: (code, json.dumps(out))


class Reader(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, qa, qa_checks, qa_map, sweep
        self.dume, self.qa, self.m, self.map, self.sweep = dume, qa, qa_checks, qa_map, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p6r-")
        self.addCleanup(self.dir.cleanup)
        self.ledger = self.at("ledger.db")
        self.facts, self.orders = self.at("facts"), self.at("orders")
        self.spec = self.at("ticket.json")
        Path(self.spec).write_text(json.dumps({"ticket": "1712", "files": ["src/a.py"]}))
        gw = dume.Gateway(self.ledger, now=lambda: T0)
        try:
            for seq, ev in enumerate([{"kind": "TICKET_CREATED"}] + [{"kind": "QA_CHECK_STARTED", "check": c, "blocking": True} for c in ("scope", "test_honesty")], 1):
                env = {"ticket": "1712", "seq": seq, "source": "engine" if seq == 1 else "qa", "source_id": "1712-%d" % seq, "event": ev, "actor": "dume-bot",
                       "role": "Engine", "ts": T0 + seq}
                if seq == 1:
                    env["stage"] = 0
                else:
                    env["head"] = A
                self.assertEqual(gw.append(env)["status"], "accepted")
        finally:
            gw.close()

    def at(self, *p):
        return os.path.join(self.dir.name, *p)

    def made(self):
        """qa.orders -> run_order with a fake runner for both script checks -> the two lines the wiring script wrote (scope with an extra file, honesty pass)."""
        self.qa.orders(self.ledger, self.orders, T0 + 10)
        self.m.run_order(os.path.join(self.orders, "scope", f"1712-{A}.json"), repo="/r", base=B, ticket_spec=self.spec, facts_dir=self.facts,
                         runner=fake(1, SCOPE_EXTRA), now=T0 + 20, run_id=5, tools_dir="/t")
        self.m.run_order(os.path.join(self.orders, "test_honesty", f"1712-{A}.json"), repo="/r", base=B, ticket_spec=None, facts_dir=self.facts,
                         runner=fake(0, HON_OK), now=T0 + 21, run_id=6, tools_dir="/t")
        return [json.loads(f.read_text())[0] for f in sorted(Path(self.facts, "qa-results").glob("*.json"))]

    def line(self, base="scope", **ev):
        """A ready-made line as the mapper makes it, then changed by ev (event keys) or the top-level keys named with a leading underscore."""
        env = self.map.result(base, 0, {"ok": True, "ticket": "1712", "changed": ["a"], "extra": []} if base == "scope" else HON_OK,
                              ticket="1712", head=A, run_id=7, finished_at="2026-11-28T09:30:00+04:00")
        for k, v in ev.items():
            if k.startswith("_"):
                env[k[1:]] = v
            else:
                env["event"][k] = v
        return env

    def read(self, lines, queue=True, now=NOW):
        """-> (exit code, the envelopes printed, stderr, the outbox rows now waiting)."""
        path = self.at("lines.json")
        Path(path).write_text(json.dumps(lines))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.qa.main([self.ledger, "results", path, "--now", str(now)] + (["--queue"] if queue else []))
        con = self.sweep.open_read_only(self.ledger)
        try:
            waiting = con.execute("SELECT count(*) FROM outbox WHERE status = 'pending'").fetchone()[0]
        finally:
            con.close()
        return code, [json.loads(x) for x in out.getvalue().splitlines() if x.strip()], err.getvalue(), waiting

    def test_round_trip_prints_and_queues_one_envelope_per_line_the_same_one_the_mapper_made(self):
        lines = self.made()
        code, taken, err, waiting = self.read(lines)
        self.assertEqual((code, err, waiting), (0, "", 2))
        self.assertEqual(taken, [dict(l, role="Engine") for l in lines])                         # the mapper's envelopes, role Engine: the ledger refuses the mapper's role "QA"
        self.assertEqual(self.read([dict(l, role="Engine") for l in lines])[1], taken)           # an envelope already in that role is read to the same envelope
        self.assertEqual(sorted(e["source_id"] for e in taken), ["1712:result:scope:5", "1712:result:test_honesty:6"])
        code2, taken2, err2, waiting2 = self.read(lines)                                         # a repeat is the same envelope: nothing new waits
        self.assertEqual((code2, err2, waiting2, taken2), (0, "", 2, taken))

    def test_a_collector_ci_line_still_becomes_its_envelope(self):
        fact = {"name": "CI_RESULT", "ticket": "1712", "head_sha": A, "check": "Tests passed", "run_id": 3, "finished_at": "2026-11-28T09:30:00+04:00", "result": "pass", "evidence": "x"}
        code, taken, err, waiting = self.read([fact])
        self.assertEqual((code, err, waiting, [e["source_id"] for e in taken]), (0, "", 1, ["1712:result:ci:3"]))
        self.assertEqual(taken[0], self.qa.ci_result(fact))
        self.assertEqual(self.read([{"name": "OTHER"}, {"name": "CI_RESULT", "ticket": "1712"}])[:2], (0, []))     # other dict lines are still dropped silently

    def test_these_lines_are_refused_nothing_queued_a_message_and_exit_1(self):
        ok = self.line()
        cases = {
            "kind": self.line(kind="QA_PASSED"),
            "no kind": self.line(kind=None),
            "check ci": self.line(**{"check": "ci", "_source_id": "1712:result:ci:7"}),
            "check mac": self.line(**{"check": "mac", "_source_id": "1712:result:mac:7"}),
            "check read": self.line(**{"check": "read", "_source_id": "1712:result:read:7"}),
            "check by_eye": self.line(**{"check": "by_eye", "_source_id": "1712:result:by_eye:7"}),
            "unknown check": self.line(**{"check": "lint", "_source_id": "1712:result:lint:7"}),
            "test honesty with a space": self.line(**{"check": "test honesty", "_source_id": "1712:result:test honesty:7"}),
            "short head": self.line(head="abc123", _head="abc123"),
            "event head differs": self.line(head=B),
            "line head differs": self.line(_head=B),
            "no ticket": self.line(_ticket=""),
            "ticket missing": {k: v for k, v in ok.items() if k != "ticket"},
            "finished in the future": self.line(finished_at="2026-11-28T10:30:00+04:00"),
            "no finish time": self.line(finished_at=None),
            "source_id other ticket": self.line(_source_id="1713:result:scope:7"),
            "source_id other run": self.line(_source_id="1712:result:scope:8"),
            "source_id other check": self.line(_source_id="1712:result:test_honesty:7"),
            "no source_id": self.line(_source_id=None),
            "run id text": self.line(run_id="7", _source_id="1712:result:scope:7"),
            "not a dict": "text",
            "a list": [ok],
            "a number": 5,
            "null": None,
            "event not a dict": dict(ok, event="x"),
        }
        now = NOW
        for name, bad in cases.items():
            with self.subTest(name):
                code, taken, err, waiting = self.read([bad], now=now)
                self.assertEqual((code, taken, waiting), (1, [], 0))
                self.assertTrue(err.strip(), name)
        self.assertEqual(self.read([ok], now=now)[0], 0)                                        # the unchanged line passes with the same now

    def test_a_refused_line_does_not_stop_the_lines_after_it(self):
        now = NOW
        forged = self.line(**{"check": "read", "_source_id": "1712:result:read:7"})
        code, taken, err, waiting = self.read([forged, self.line("test_honesty")], now=now)
        self.assertEqual((code, [e["source_id"] for e in taken], waiting), (1, ["1712:result:test_honesty:7"], 1))

    def test_a_result_that_is_not_pass_or_fail_is_not_checked(self):
        now = NOW
        for r in ("PASS", "ok", True, None, "not checked"):
            with self.subTest(r):
                taken = self.read([self.line(result=r)], now=now)[1]
                self.assertEqual(taken[0]["event"]["result"], "not checked")

    def test_end_to_end_scope_and_honesty_with_extras_give_no_qa_passed_until_the_read_passes(self):
        lines = self.made()
        taken = self.read(lines)[1]
        res = self.qa.results([e["event"] for e in taken])
        self.assertTrue(res[A]["scope"]["extra_files"])
        self.assertIsNone(self.qa.verdict("1712", NEED, res, A, T0 + 40))                        # ci owed, the extras make the read required
        ci = {"kind": "QA_CHECK_RESULT", "check": "ci", "head": A, "result": "pass", "run_id": 1, "finished_at": "2026-11-28T09:30:00+04:00"}
        self.assertIsNone(self.qa.verdict("1712", NEED, self.qa.results([e["event"] for e in taken] + [ci]), A, T0 + 40))
        forged = self.read([self.line(**{"check": "read", "_source_id": "1712:result:read:7"})])[1]
        self.assertEqual(forged, [])                                                             # the read cannot arrive as a ready-made line
        read = dict(ci, check="read", run_id=2)
        done = self.qa.verdict("1712", NEED, self.qa.results([e["event"] for e in taken] + [ci, read]), A, T0 + 40)
        self.assertEqual(done["event"]["kind"], "QA_PASSED")


if __name__ == "__main__":
    unittest.main()
