"""W8-1: the ticket panel is the event list of the ticket: one row per ledger event (event, head, result, time Dubai), in ledger order."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tower"))

T0 = 1_795_000_000
HEAD = "a" * 40


class Panel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="w81-")
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "ledger.db")
        import views_build
        import views_check
        self.vb, self.vc = views_build, views_check

    def ledger(self, specs):
        """specs: (ticket, kind, ts, extra envelope fields, extra body); written through the gateway."""
        from bifrost import dume
        gw = dume.Gateway(self.db, now=lambda: T0, backup=False, catch_up=False)
        seq = {}
        for t, kind, ts, kw, body in specs:
            seq[t] = seq.get(t, 0) + 1
            env = dict({"ticket": t, "seq": seq[t], "source": "github" if kind.endswith("RESULT") or kind == "PR_OPENED" else "engine", "source_id": f"{t}-{seq[t]}",
                        "event": dict({"kind": kind}, **body), "actor": "dume-bot", "role": "Engine", "ts": ts}, **kw)
            self.assertEqual(gw.append(env)["status"], "accepted")
        gw.close()

    def test_a_four_event_ticket_shows_exactly_those_four_rows_in_order(self):
        self.ledger([("7", "TICKET_CREATED", T0 + 1, {"stage": 0}, {"title": "t"}),
                     ("7", "PR_OPENED", T0 + 2, {"stage": 3, "head": HEAD}, {"pr": 5}),
                     ("7", "CI_RESULT", T0 + 3, {"head": HEAD, "result": "fail", "run_id": "1"}, {"check": "Tests passed"}),
                     ("7", "CI_RESULT", T0 + 4, {"head": HEAD, "result": "pass", "run_id": "2"}, {"check": "Tests passed"}),
                     ("8", "TICKET_CREATED", T0 + 5, {"stage": 0}, {"title": "other"})])
        out = os.path.join(self.tmp.name, "v")
        _, pan = self.vb.build_all(self.db, out, now=T0 + 100)
        ev = pan["tickets"]["7"]["events"]
        self.assertEqual([(e["event"], e["head"], e["result"]) for e in ev],
                         [("TICKET_CREATED", None, None), ("PR_OPENED", HEAD, None), ("CI_RESULT", HEAD, "fail"), ("CI_RESULT", HEAD, "pass")])
        self.assertEqual([e["time"] for e in ev], [self.vb.dume.dubai(T0 + i) for i in (1, 2, 3, 4)])
        self.assertEqual(len(pan["tickets"]["8"]["events"]), 1)
        lines = []
        self.assertEqual(self.vc.main_new(["--db", self.db, "--views", out], now=T0 + 110, out=lines.append), 0, lines)   # views_check: no difference

    def test_no_events_two_events_at_one_time_and_a_malformed_event(self):
        self.assertEqual(self.vb.build_events([]), "no events")
        self.ledger([("9", "TICKET_CREATED", T0 + 1, {"stage": 0}, {"title": "t"}), ("9", "PR_OPENED", T0 + 1, {"stage": 3, "head": HEAD}, {"pr": 5})])
        ev = self.vb.build_panel(self.db, now=T0 + 100)["tickets"]["9"]["events"]
        self.assertEqual([e["event"] for e in ev], ["TICKET_CREATED", "PR_OPENED"])                  # same time: ledger order
        self.assertEqual(ev[0]["time"], ev[1]["time"])
        bad = self.vb.build_events([None, "x", {"kind": None, "body": 3}, {"kind": "MERGED", "head": HEAD, "result": "pass", "time_dubai": "t", "body": {}}])
        self.assertEqual([e["event"] for e in bad], ["not checked", "not checked", "not checked", "MERGED"])
        self.assertTrue(all(e["result"] == "not checked" and e["head"] is None and e["time"] is None for e in bad[:3]))


if __name__ == "__main__":
    unittest.main()
