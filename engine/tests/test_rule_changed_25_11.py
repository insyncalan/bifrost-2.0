"""X4, ruled (b) by the Head 25-11 03:53 (M19534, provisional): a replay of an old log uses TODAY's rules, and what that changed is listed on the row as 'rule changed since'. Two kinds are listed: the stage (from the
log: the last event whose recorded stage differs from the replayed one, so it survives any rebuild) and the owner of an open escalation (from the row as it was before the rebuild; kept by later rebuilds).
LIMIT: other fields that a rule change moves are not listed; an escalation's old owner is known only while the old row is there."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from xhelpers import H1, H2, XE, XT  # noqa: E402


class Changed(unittest.TestCase):
    def put(self, t, ticket="T"):
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            assert ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
        return con

    def row(self, con, ticket="T"):
        return json.loads(con.execute("SELECT snapshot FROM tickets WHERE ticket=?", (ticket,)).fetchone()[0])["context"]

    def old_rule(self, con, sql, *a):
        """Make the log look as an earlier rule left it (the append-only trigger is lifted for the fixture only)."""
        drop = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='events'")]
        ddl = [r[0] for r in con.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND tbl_name='events'")]
        for n in drop:
            con.execute(f"DROP TRIGGER {n}")
        con.execute(sql, a)
        for d in ddl:
            con.execute(d)

    def moved5(self):
        t = XT(6)
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 50})                      # today: 4; the rule before 25-11: 2
        con = self.put(t)
        self.old_rule(con, "UPDATE events SET to_state='S2' WHERE seq=(SELECT MAX(seq) FROM events)")
        return con

    def test_a_stage_that_today_s_rule_gives_differently_is_listed_and_the_row_stands_on_today_s_rule(self):
        con = self.moved5()
        seq = con.execute("SELECT MAX(seq) FROM events").fetchone()[0]
        for _ in range(3):                                                                # any number of rebuilds say the same
            ledger.rebuild(con, XE)
            s = self.row(con)
            self.assertEqual((s["stage"], s["rule_changed"]), (4, [{"what": "stage", "seq": seq, "was": 2, "now": 4, "text": f"rule changed since: event {seq} left the row at stage 2, today's rules at 4"}]))
        self.assertEqual(con.execute("SELECT stage FROM tickets").fetchone()[0], 4)

    def test_it_stays_listed_when_the_row_moves_on_and_after_the_next_rebuild(self):
        con = self.moved5()
        ledger.rebuild(con, XE)
        was = self.row(con)["rule_changed"]
        self.assertEqual(ledger.submit(con, {"ticket": "T", "event": {"kind": "CI_SCAN_GREEN", "head": H2}, "signed_by": "CI", "order_ref": "x", "ts": 1_800_000_000}, XE)["status"], "accepted")
        self.assertEqual(self.row(con)["rule_changed"], was)
        ledger.rebuild(con, XE)
        self.assertEqual(self.row(con)["rule_changed"], was)

    def test_an_escalation_whose_owner_changed_is_listed_and_kept(self):
        t = XT(4)
        for n in (1, 2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{n}", "points": ["AP1"]})
        con = self.put(t)
        snap = json.loads(con.execute("SELECT snapshot FROM tickets").fetchone()[0])
        snap["context"]["loops"]["4"]["escalated"]["to"] = "Product Manager"
        con.execute("UPDATE tickets SET snapshot=?", (json.dumps(snap),))
        for _ in range(2):
            ledger.rebuild(con, XE)
            s = self.row(con)
            self.assertEqual((s["loops"]["4"]["escalated"]["to"], s["rule_changed"]), ("wanda", [{"what": "escalation at stage 4", "was": "Product Manager", "now": "wanda", "text": "rule changed since: the escalation at stage 4 was for Product Manager, today's rules say wanda"}]))

    def test_the_read_api_shows_it_and_a_log_of_today_has_none(self):
        con = self.moved5()
        ledger.rebuild(con, XE)
        self.assertEqual(readapi.ticket(con, "T")["rule_changed"][0]["was"], 2)
        self.assertEqual([r["ticket"] for r in readapi.rule_changed(con)], ["T"])
        self.assertEqual(readapi.route(con, "/api/rule_changed")[0], 200)
        for step in (0, 3, 5, 6, 7, 8):
            c = self.put(XT(step))
            before = [tuple(r) for r in c.execute("SELECT * FROM tickets")]
            ledger.rebuild(c, XE)
            self.assertEqual([tuple(r) for r in c.execute("SELECT * FROM tickets")], before, step)
            self.assertEqual((readapi.ticket(c, "T")["rule_changed"], readapi.rule_changed(c)), ([], []), step)

    def test_a_rebuild_with_no_old_row_still_lists_the_stage(self):
        con = self.moved5()
        con.execute("DELETE FROM tickets")
        ledger.rebuild(con, XE)
        self.assertEqual([x["what"] for x in self.row(con)["rule_changed"]], ["stage"])


if __name__ == "__main__":
    unittest.main()
