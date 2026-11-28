"""Item 8.1: the read API on a database built by the real machine (a mixed population: every stage, PARTIAL rows, pinned, held, stuck, rejected events)."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import cli, db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

H = 3600


def populate(path):
    con = db.migrate(db.connect(path))
    n = 0
    for stage in range(9):
        t = XT(stage)
        for i, (by, ev, ts) in enumerate(t.log):
            r = ledger.submit(con, {"ticket": str(2000 + stage), "event": ev, "signed_by": by, "order_ref": f"{stage}-{i}", "ts": ts}, XE)
            assert r["status"] == "accepted", r
    t = XT().reach(6, parts=(1, 2))                                        # a PARTIAL row
    for i, (by, ev, ts) in enumerate(t.log):
        ledger.submit(con, {"ticket": "2100", "event": ev, "signed_by": by, "order_ref": f"p-{i}", "ts": ts}, XE)
    ledger.submit(con, {"ticket": "2003", "event": {"kind": "OWNER_SET", "owner": "banner", "by": "w"}, "signed_by": "Head", "order_ref": "own1", "ts": 1_700_100_000}, XE)
    ledger.submit(con, {"ticket": "2004", "event": {"kind": "PIN", "reason": "keep", "by": "w", "expires": 4000000000}, "signed_by": "Head", "order_ref": "pin1", "ts": 1_700_100_000}, XE)
    ledger.submit(con, {"ticket": "2005", "event": {"kind": "HOLD", "reason": "waiting for the Human"}, "signed_by": "Head", "order_ref": "h1", "ts": 1_700_100_100}, XE)
    since = json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket='2003'").fetchone()[0])["context"]["stage_since"]
    scheduler.run_once(con, since + 13 * H, XE)                            # stuck alerts on the tickets at stages 3 to 7
    ledger.submit(con, {"ticket": "2003", "event": {"kind": "SET_STAGE", "stage": 8}, "signed_by": "Head", "order_ref": "bad1", "ts": 1_700_100_200}, XE)   # a refused event
    return con


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.path = os.path.join(cls.dir, "new.db")
        cls.con = populate(cls.path)
        cls.ro = readapi.open_readonly(cls.path)

    def test_health_counts_agree_with_the_tables(self):
        h = readapi.health(self.ro)
        self.assertEqual(h["tickets"], 10)
        self.assertEqual(h["events"], self.con.execute("SELECT count(*) FROM events").fetchone()[0])
        self.assertGreaterEqual(h["rejected"], 1)

    def test_current_state_of_one_ticket_with_its_evidence(self):
        t = readapi.ticket(self.ro, "2005")
        self.assertEqual((t["stage"], t["stage_name"], t["held"]), (5, "Ready to merge", True))
        self.assertTrue(t["gates"]["READ"] and not t["gates"]["MERGE_ARGOS"] and "DERIVED_5" not in t["gates"])
        self.assertEqual(t["evidence"]["read"]["verdict"], "APPROVE")
        self.assertIsNone(readapi.ticket(self.ro, "99999"))

    def test_a_ticket_list_filters_by_stage_owner_and_text_and_pages(self):
        self.assertEqual({r["ticket"] for r in readapi.tickets(self.ro, stage=7)["tickets"]}, {"2008"})      # step 8 (released) is stage 7 since the renumber
        self.assertEqual([r["ticket"] for r in readapi.tickets(self.ro, owner="Banner")["tickets"]], ["2003"])
        allr = readapi.tickets(self.ro, limit=4)
        self.assertEqual((allr["total"], len(allr["tickets"])), (10, 4))
        self.assertEqual(readapi.tickets(self.ro, limit=4, offset=8)["tickets"][0]["ticket"], "2008")
        self.assertTrue(readapi.tickets(self.ro, blocked="waiting for REVIEW")["tickets"])
        self.assertEqual(readapi.tickets(self.ro, limit=100000)["limit"], readapi.MAX_LIMIT)

    def test_history_lists_every_event_in_order_with_who_and_why(self):
        h = readapi.history(self.ro, "2003")
        self.assertEqual([e["seq"] for e in h], sorted(e["seq"] for e in h))
        self.assertEqual(h[0]["kind"], "CREATED")
        self.assertIn("OWNER_SET", [e["kind"] for e in h])
        self.assertTrue(all(e["signed_by"] and e["order_ref"] for e in h))
        self.assertEqual(readapi.history(self.ro, "2003", since=h[-1]["seq"]), [])

    def test_rejected_shows_the_refused_event_and_why(self):
        r = readapi.rejected(self.ro, ticket="2003")
        self.assertEqual(len(r), 1)
        self.assertIn("unknown event", r[0]["reason"])
        self.assertEqual(r[0]["payload"]["order_ref"], "bad1")

    def test_stuck_pinned_held_and_partial(self):
        s = readapi.stuck(self.ro)
        self.assertTrue(s and {r["stuck"] for r in s} <= {"alert", "super"})
        self.assertEqual([r["ticket"] for r in readapi.pinned(self.ro)], ["2004"])
        self.assertEqual([r["ticket"] for r in readapi.held(self.ro)], ["2005"])
        p = readapi.partial(self.ro)
        self.assertEqual([(r["ticket"], r["partial"]["x"], r["partial"]["y"]) for r in p], [("2100", 1, 2)])

    def test_per_gate_counts_add_up(self):
        g = readapi.gates(self.ro)
        self.assertEqual(g["total"], 10)
        self.assertEqual(sum(v["count"] for v in g["per_stage"].values()), 10)
        for gate, v in g["per_gate"].items():
            self.assertEqual(v["approved"] + v["open"], 10, gate)
        self.assertEqual(g["per_gate"]["LINT"]["approved"], 9, "every ticket above stage 0 has passed LINT")

    def test_the_connection_is_read_only(self):
        with self.assertRaises(Exception):
            self.ro.execute("DELETE FROM tickets")
        with self.assertRaises(Exception):
            self.ro.execute("INSERT INTO rejected (ts, reason, payload) VALUES (1, 'x', '{}')")

    def test_routes_and_errors(self):
        self.assertEqual(readapi.route(self.ro, "/api/ticket/2003")[0], 200)
        self.assertEqual(readapi.route(self.ro, "/api/ticket/nope")[0], 404)
        self.assertEqual(readapi.route(self.ro, "/api/nothing")[0], 404)
        self.assertEqual(readapi.route(self.ro, "/other")[0], 404)
        self.assertEqual(readapi.route(self.ro, "/api/tickets?stage=abc")[0], 400)
        self.assertEqual(readapi.route(self.ro, "/api/gates")[0], 200)


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = os.path.join(tempfile.mkdtemp(), "new.db")
        populate(cls.path)
        cls.srv = readapi.make_server(cls.path, 0)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def get(self, p, method="GET"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{p}", method=method, data=b"{}" if method != "GET" else None)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_get_answers_json_on_loopback_only(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")
        s, b = self.get("/api/health")
        self.assertEqual((s, b["ok"]), (200, True))
        self.assertEqual(self.get("/api/ticket/2003")[1]["owner"], "banner")
        self.assertEqual(self.get("/api/ticket/zzz")[0], 404)

    def test_any_other_method_is_refused_and_changes_nothing(self):
        before = self.get("/api/health")[1]
        for m in ("POST", "PUT", "DELETE", "PATCH"):
            s, b = self.get("/api/ticket/2003", method=m)
            self.assertEqual(s, 405, m)
        self.assertEqual(self.get("/api/health")[1], before)


if __name__ == "__main__":
    unittest.main()
