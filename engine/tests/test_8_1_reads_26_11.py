"""Item 8.1, after Lang's NO on 6a3ee89 (Lang-tick-8.1-6a3ee89-26-11.md, skeptic3 8.1 section), the parts in this repo:
(P2c) history: who signed and the order are asserted by value (the old test asked only that both are not empty: signed_by := order_ref survived 675 tests);
(P4b) stuck: worst first is asserted as an exact order (super before alert, then the longest in the stage first): the reversed order survived 675 tests;
(point 7) the 3.7 report (scheduler.report_lines) reads only through the read API (readapi.scheduler_events, states, state), and the API serves it at /api/report.
The tower live page, the Questions tab and the tower's quarter-hour and morning reports are not in this repo: not tested here."""
import inspect
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402
from test_readapi_8_1 import populate  # noqa: E402

H = 3600


class History(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(), "new.db")
        populate(cls.path)
        cls.ro = readapi.open_readonly(cls.path)

    def test_who_signed_and_the_order_are_the_logged_ones_by_value(self):
        h = readapi.history(self.ro, "2003")
        want = [(ev["kind"], by, f"3-{i}") for i, (by, ev, _) in enumerate(XT(3).log)]       # populate(): order_ref f"{stage}-{i}", signer as the log has it
        self.assertEqual([(e["kind"], e["signed_by"], e["order_ref"]) for e in h[:len(want)]], want)
        own = [e for e in h if e["kind"] == "OWNER_SET"]
        self.assertEqual(len(own), 1)
        self.assertEqual(own[0]["signed_by"], "Head")
        self.assertTrue(own[0]["order_ref"].startswith("CLI-2003-own-"), own[0]["order_ref"])
        self.assertEqual([e["signed_by"] for e in h if e["kind"] == "STUCK_ALERT"], ["Scheduler"])

    def test_every_field_is_the_stored_column(self):
        raw = self.ro.execute("SELECT seq, signed_by, order_ref, from_state, to_state FROM events WHERE ticket='2004' ORDER BY seq").fetchall()
        self.assertEqual([(e["seq"], e["signed_by"], e["order_ref"], e["from"], e["to"]) for e in readapi.history(self.ro, "2004")], [tuple(r) for r in raw])


class StuckOrder(unittest.TestCase):
    """Four rows at stage 3 that entered it at different times; one sweep: two reach super, two only alert."""

    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(), "stuck.db")
        con = db.migrate(db.connect(cls.path))
        for name, shift in (("S1", 0), ("S2", 3.5 * H), ("S3", 3 * H), ("S4", -1 * H)):
            for i, (by, ev, ts) in enumerate(XT(3).log):
                r = ledger.submit(con, {"ticket": name, "event": ev, "signed_by": by, "order_ref": f"{name}-{i}", "ts": int(ts + shift)}, XE)
                assert r["status"] == "accepted", r
        since = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='S1'").fetchone()[0])["context"]["stage_since"]
        scheduler.run_once(con, since + 6 * H, XE)
        con.close()
        cls.ro = readapi.open_readonly(cls.path)

    def test_worst_first_super_then_alert_then_longest_in_the_stage(self):
        s = readapi.stuck(self.ro)
        self.assertEqual([(r["ticket"], r["stuck"]) for r in s], [("S4", "super"), ("S1", "super"), ("S3", "alert"), ("S2", "alert")])
        self.assertEqual([r["since"] for r in s[:2]], sorted(r["since"] for r in s[:2]))
        self.assertEqual([r["since"] for r in s[2:]], sorted(r["since"] for r in s[2:]))

    def test_the_route_keeps_the_order(self):
        st, body = readapi.route(self.ro, "/api/stuck")
        self.assertEqual((st, [r["ticket"] for r in body["stuck"]]), (200, ["S4", "S1", "S3", "S2"]))


class ReportReadsOnlyHere(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(), "new.db")
        populate(cls.path)
        cls.ro = readapi.open_readonly(cls.path)

    def test_scheduler_events_are_the_schedulers_only_oldest_first_after_since(self):
        ev = readapi.scheduler_events(self.ro)
        raw = self.ro.execute("SELECT seq, ticket FROM events WHERE signed_by='Scheduler' ORDER BY seq").fetchall()
        self.assertTrue(raw)
        self.assertEqual([(e["seq"], e["ticket"]) for e in ev], [tuple(r) for r in raw])
        self.assertTrue(all(isinstance(e["event"], dict) and e["event"].get("kind") for e in ev))
        self.assertEqual([e["seq"] for e in readapi.scheduler_events(self.ro, ev[1]["seq"])], [e["seq"] for e in ev[2:]])

    def test_state_is_the_machines_view_or_none(self):
        self.assertIsNone(readapi.state(self.ro, "99999"))
        self.assertEqual(readapi.state(self.ro, "2004")["pinned"]["reason"], "keep")
        self.assertEqual(len(readapi.states(self.ro)), 10)

    def test_report_lines_has_no_sql_of_its_own(self):
        src = inspect.getsource(scheduler.report_lines)
        for word in ("execute", "SELECT", "snapshot", "json.loads"):
            self.assertNotIn(word, src)

    def test_report_lines_reads_through_the_read_api_and_nothing_else(self):
        class NoSql:
            def execute(self, *a, **k):
                raise AssertionError("report_lines read the database itself: %r" % (a[:1],))
        fake = {"scheduler_events": lambda con, since=0: [{"seq": 7, "ticket": "T9", "event": {"kind": "STALLED", "hours": 5}},
                                                           {"seq": 8, "ticket": "T8", "event": {"kind": "UNASSIGNED_ALERT", "hours": 3}}],
                "state": lambda con, t: {"pinned": {"by": "Head", "reason": "via api"}} if t == "T9" else None,
                "states": lambda con: []}
        saved = {k: getattr(readapi, k) for k in fake}
        try:
            for k, v in fake.items():
                setattr(readapi, k, v)
            got = scheduler.report_lines(NoSql())
        finally:
            for k, v in saved.items():
                setattr(readapi, k, v)
        self.assertEqual([(s, t) for s, t, _ in got], [(7, "T9"), (8, "T8")])
        self.assertTrue(got[0][2].startswith("ticket T9: stalled, no evidence for 5 h"), got[0][2])
        self.assertIn("via api", got[0][2])
        self.assertIn("ticket T8: 3 h in stage 0 without an FDE", got[1][2])

    def test_api_report_is_the_report(self):
        st, body = readapi.route(self.ro, "/api/report")
        self.assertEqual(st, 200)
        want = scheduler.report_lines(self.ro)
        self.assertTrue(want)
        self.assertEqual([(x["seq"], x["ticket"], x["text"]) for x in body["lines"]], want)
        st, body = readapi.route(self.ro, "/api/report?since=%d" % want[-2][0])
        self.assertEqual((st, [x["seq"] for x in body["lines"]], body["since"]), (200, [want[-1][0]], want[-2][0]))

    def test_api_report_now_says_an_expired_pin(self):
        late = [x["text"] for x in readapi.route(self.ro, "/api/report?now=4000000001")[1]["lines"] if x["ticket"] == "2004"]
        early = [x["text"] for x in readapi.route(self.ro, "/api/report?now=1700100000")[1]["lines"] if x["ticket"] == "2004"]
        self.assertTrue(late and all(", EXPIRED]" in x for x in late), late)
        self.assertTrue(early and not any("EXPIRED" in x for x in early), early)

    def test_api_report_refuses_a_bad_filter(self):
        for path in ("/api/report?since=abc", "/api/report?since=-1", "/api/report?now=x", "/api/report?limit=3", "/api/report?since=1&since=2", "/api/report/2003"):
            self.assertIn(readapi.route(self.ro, path)[0], (400, 404), path)
        self.assertEqual(readapi.route(self.ro, "/api/report/2003")[0], 404)
        self.assertEqual(readapi.route(self.ro, "/api/report?limit=3")[0], 400)

    def test_api_report_over_http(self):
        srv = readapi.make_server(self.path, 0)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/report" % srv.server_address[1], timeout=10) as r:
                body = json.loads(r.read())
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual([(x["seq"], x["ticket"], x["text"]) for x in body["lines"]], scheduler.report_lines(self.ro))


if __name__ == "__main__":
    unittest.main()
