"""W9-1: the daily drift check. A board that differs is fixed by an order; a GitHub event the ledger never took in is taken in; a failed read is 'not checked'."""
import json
import unittest

from bifrost import db, drift, ledger

STREAM = [{"ticket": "T1", "source": "gh", "source_id": str(i), "event": {"type": t, **x}, "actor": "login", "role": "Builder", "ts": 1000 + i}
          for i, (t, x) in enumerate([("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {"body_hash": "h0"})], 1)]


class Drift(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for e in STREAM:
            ledger.submit(self.con, e, writer="Builder")

    def orders(self):
        return self.con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key NOT LIKE '%:seq%'").fetchone()[0]

    def test_a_board_that_matches_has_no_difference(self):
        out = drift.run_daily(self.con, {"T1": {"status": "1 Ready for Build", "release": None}}, [], "2026-11-28", 5000)
        self.assertEqual((out["board"], out["diffs"], self.orders()), ("checked", [], 0))

    def test_a_wrong_board_status_is_fixed_by_one_order_and_a_retry_never_doubles(self):
        for _ in range(2):
            out = drift.run_daily(self.con, {"T1": {"status": "0 Backlog", "release": None}}, [], "2026-11-28", 5000)
        self.assertEqual((out["diffs"][0]["ledger"], self.orders()), ("1 Ready for Build", 1))
        drift.run_daily(self.con, {"T1": {"status": "0 Backlog", "release": None}}, [], "2026-11-29", 90000)
        self.assertEqual(self.orders(), 2)      # a drift still there the next day is ordered again: the key has the day

    def test_a_card_not_on_the_board_gets_an_order_and_a_board_only_card_is_listed_not_touched(self):
        out = drift.run_daily(self.con, {"X9": {"status": "2 Build", "release": None}}, [], "2026-11-28", 5000)
        self.assertEqual(sorted((d["ticket"], d["kind"]) for d in out["diffs"]), [("T1", "fix"), ("X9", "board_only")])
        self.assertEqual(self.orders(), 1)

    def test_a_failed_read_is_not_checked_and_orders_nothing(self):
        out = drift.run_daily(self.con, None, None, "2026-11-28", 5000)
        self.assertEqual((out["board"], out["github"], self.orders()), ("not checked", "not checked", 0))

    def test_a_github_event_the_ledger_never_took_in_is_taken_in_once(self):
        new = dict(STREAM[0], source_id="99")
        out = drift.run_daily(self.con, {}, [STREAM[0], new], "2026-11-28", 5000)
        self.assertEqual(out["taken_in"], ["gh:99"])
        self.assertEqual(drift.run_daily(self.con, {}, [new], "2026-11-28", 5001)["taken_in"], [])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0], 1)

    def test_a_taken_in_event_returns_an_alert_target(self):
        out = drift.run_daily(self.con, {}, [dict(STREAM[0], source_id="99")], "2026-11-28", 5000)
        self.assertEqual(out["alerts"], [{"to": ["Wanda"], "event_id": "gh:99"}])

    def test_bad_data_is_listed_as_not_checked_and_never_raises(self):
        self.con.execute("INSERT INTO ticket_state (ticket, seq, stage, sub_state, work_state, state, since) VALUES ('T8', 1, 7, NULL, 'active', '{}', 1)")
        board = {"T1": {"status": None}, "T2": None, "T3": "text", "T4": {"status": "0 Backlog", "release": None}}
        events = [{"ticket": "T1"}, "x", None, dict(STREAM[0], source_id="77")]
        out = drift.run_daily(self.con, board, events, "2026-11-28", 5000)
        self.assertEqual(sorted(n["item"] for n in out["not_checked"]), ["T1", "T2", "T3", "T8", "github event 0", "github event 1", "github event 2"])
        self.assertEqual((out["taken_in"], out["board"]), (["gh:77"], "checked"))
        self.assertEqual((out["orders"], self.orders()), (0, 0))      # a not-checked ticket (T1 has a board entry with no status) never gets an order
        self.assertEqual(drift.run_daily(self.con, ["x"], 5, "2026-11-28", 5000)["not_checked"][0]["item"], "board")

    def release(self, tag, kind="RELEASE_CHECK_PASSED", key="evidence"):
        """T1 up to Released with a release event that carries `tag` (the ledger row is set directly: the engine path to stage 6 is not the point here)"""
        self.con.execute("UPDATE ticket_state SET stage = 6 WHERE ticket = 'T1'")
        self.con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, stage, actor, role, ts, time_dubai, outside_pipeline, content_sha, writer) VALUES ('T1', 3, 'gh:rel', 'gh', 'rel', ?, ?, 6, 'a', 'Builder', 9, 'x', 0, 'x', 'Dum-E')",
                         (kind, json.dumps({"type": kind, key: tag})))

    def test_release_a_matching_board_release_is_no_difference_and_a_wrong_one_is_ordered(self):
        self.release("v1.2")
        ok = drift.run_daily(self.con, {"T1": {"status": "6 Released", "release": "1.2"}}, [], "2026-11-28", 5000)
        self.assertEqual((ok["diffs"], ok["not_checked"], self.orders()), ([], [], 0))
        bad = drift.run_daily(self.con, {"T1": {"status": "6 Released", "release": "v1.3"}}, [], "2026-11-28", 5000)
        self.assertEqual([(d["kind"], d["ledger"], d["board"]) for d in bad["diffs"]], [("release_fix", "1.2", "1.3")])
        self.assertEqual(self.con.execute("SELECT payload FROM outbox WHERE idem_key NOT LIKE '%:seq%'").fetchone()[0], '{"field":"release","value":"1.2"}')

    def test_release_a_leading_v_is_dropped_on_both_sides(self):
        self.release("1.2", key="tag")
        out = drift.run_daily(self.con, {"T1": {"status": "6 Released", "release": "v1.2"}}, [], "2026-11-28", 5000)
        self.assertEqual((out["diffs"], self.orders()), ([], 0))
        self.assertEqual([drift.norm_release(x) for x in ("v1", "V2.0", "1", "version", " v3 ", "", None)], ["1", "2.0", "1", "version", "3", None, None])
        self.assertEqual([drift.norm_release(x) for x in ("v1.6 Bifrost 2.0", "1.6 Bifrost 2.0", "v1.6 Bifrost 2.0 x", "Bifrost 2.0")], ["1.6", "1.6", "1.6 Bifrost 2.0 x", "Bifrost 2.0"])

    def test_release_that_cannot_be_read_is_not_checked_never_clean_and_never_raises(self):
        self.release("   ")      # a Released ticket whose release event carries no tag
        out = drift.run_daily(self.con, {"T1": {"status": "6 Released", "release": "1.2"}}, [], "2026-11-28", 5000)
        self.assertEqual(([n["item"] for n in out["not_checked"]], out["diffs"], self.orders()), (["T1"], [], 0))
        self.con.execute("UPDATE ticket_state SET stage = 1 WHERE ticket = 'T1'")
        for board in ({"T1": {"status": "1 Ready for Build"}}, {"T1": {"status": "1 Ready for Build", "release": 5}}):      # no Release key, a number
            out = drift.run_daily(self.con, board, [], "2026-11-28", 5000)
            self.assertEqual(([n["item"] for n in out["not_checked"]], self.orders()), (["T1"], 0))

    def test_a_rework_ticket_reads_as_the_rework_status(self):
        self.con.execute("UPDATE ticket_state SET stage = 4, sub_state = 'Rework' WHERE ticket = 'T1'")
        self.assertEqual(drift.ledger_status(self.con)["T1"], "4 Rework")


if __name__ == "__main__":
    unittest.main()
