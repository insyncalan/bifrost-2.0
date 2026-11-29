"""W9-1b: a plan issue closed by hand is a fact, not a state. The ledger takes ISSUE_CLOSED (github_fact) without moving the ticket; the daily drift lists the ticket as 'closed_by_hand' and orders NO board fix for it."""
import unittest

from bifrost import db, drift, ledger


def env(ev, sid, ts, ticket="T1", role="GitHub"):
    return {"ticket": ticket, "source": "github", "source_id": sid, "event": ev, "actor": "someone", "role": role, "ts": ts}


def closed(sid="c1", ts=100, **more):
    return env({"type": "ISSUE_CLOSED", "result": "pass", "evidence": "https://example.test/issues/1", "github_fact": True, **more}, sid, ts)


class ClosedByHand(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())
        for t in ("T1", "T2"):
            for i, e in enumerate(({"type": "TICKET_CREATED"}, {"type": "READY_CHECK_PASSED", "body_hash": "h0"}), 1):
                self.assertEqual(ledger.submit(self.con, env(e, "%s-%d" % (t, i), i, ticket=t))["status"], "accepted")

    def stage(self, t="T1"):
        return self.con.execute("SELECT stage FROM ticket_state WHERE ticket = ?", (t,)).fetchone()[0]

    def test_the_real_ledger_takes_issue_closed_as_a_fact_and_the_ticket_does_not_move(self):
        out = ledger.submit(self.con, closed())
        self.assertEqual((out["status"], self.stage()), ("accepted", 1))
        row = self.con.execute("SELECT kind, outside_pipeline FROM event_log WHERE ticket = 'T1' ORDER BY seq DESC").fetchone()
        self.assertEqual((row["kind"], row["outside_pipeline"]), ("ISSUE_CLOSED", 1))
        no_fact = closed("c2")
        no_fact["event"].pop("github_fact")
        self.assertEqual(ledger.submit(self.con, no_fact)["status"], "rejected")      # without the flag it is still refused: no row

    def test_the_list_is_the_open_tickets_with_a_close_in_the_ledger_or_in_the_feed_record(self):
        ledger.submit(self.con, closed())
        got = drift.closed_by_hand(self.con, [{"ticket": "T2", "actor": "login", "time": "2026-11-28T20:00:00+04:00", "evidence": "u"}])
        self.assertEqual(sorted(got), ["T1", "T2"])
        self.assertEqual(got["T2"]["actor"], "login")
        self.assertEqual(drift.closed_by_hand(self.con, [{"ticket": "ZZ"}, "junk", None, {"actor": "x"}]).keys(), {"T1"})      # not in the ledger / unreadable lines: left out

    def test_a_ticket_that_was_merged_after_the_close_is_not_on_the_list(self):
        ledger.submit(self.con, closed())
        self.con.execute("UPDATE ticket_state SET stage = 5 WHERE ticket = 'T1'")
        self.assertEqual(drift.closed_by_hand(self.con), {})

    def test_drift_lists_it_and_orders_no_board_fix_while_other_tickets_still_get_theirs(self):
        ledger.submit(self.con, closed())
        board = {"T1": {"status": "0 Backlog", "release": None}, "T2": {"status": "0 Backlog", "release": None}}
        out = drift.run_daily(self.con, board, [], "2026-11-28", 5000)
        self.assertEqual(sorted((d["ticket"], d["kind"]) for d in out["diffs"]), [("T1", "closed_by_hand"), ("T2", "fix")])
        one = next(d for d in out["diffs"] if d["ticket"] == "T1")
        self.assertEqual((one["actor"], one["board"], one["ledger"]), ("someone", "0 Backlog", "1 Ready for Build"))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM outbox WHERE idem_key NOT LIKE '%:seq%'").fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT ticket FROM outbox WHERE idem_key NOT LIKE '%:seq%'").fetchone()[0], "T2")

    def test_a_closed_ticket_is_listed_even_when_its_board_card_matches_and_is_never_board_only(self):
        ledger.submit(self.con, closed())
        board = {"T1": {"status": "1 Ready for Build", "release": None}, "T2": {"status": "1 Ready for Build", "release": None}}
        out = drift.run_daily(self.con, board, [], "2026-11-28", 5000)
        self.assertEqual([(d["ticket"], d["kind"]) for d in out["diffs"]], [("T1", "closed_by_hand")])

    def test_the_feed_record_alone_is_enough_and_a_run_without_a_list_still_works(self):
        board = {"T1": {"status": "0 Backlog", "release": None}, "T2": {"status": "1 Ready for Build", "release": None}}
        out = drift.run_daily(self.con, board, [], "2026-11-28", 5000, closed=[{"ticket": "T1", "actor": "login", "time": "t", "evidence": "u"}])
        self.assertEqual([(d["ticket"], d["kind"]) for d in out["diffs"]], [("T1", "closed_by_hand")])
        self.assertEqual(drift.run_daily(self.con, board, [], "2026-11-28", 5000)["diffs"][0]["kind"], "fix")


def reopened(sid="r1", ts=200):
    return env({"type": "ISSUE_REOPENED", "result": "pass", "evidence": "https://example.test/issues/1", "github_fact": True}, sid, ts)


class Reopen(ClosedByHand):
    """W9-4f: the last close-or-reopen of a ticket decides."""

    def test_a_reopen_takes_the_ticket_off_the_list_and_a_second_close_puts_it_back(self):
        self.assertEqual(ledger.submit(self.con, closed())["status"], "accepted")
        self.assertEqual(ledger.submit(self.con, reopened())["status"], "accepted")      # taken as a fact too: state unchanged
        self.assertEqual(self.stage(), 1)
        self.assertEqual(drift.closed_by_hand(self.con), {})
        ledger.submit(self.con, closed("c2", 300))
        self.assertEqual(list(drift.closed_by_hand(self.con)), ["T1"])

    def test_a_reopen_is_listed_nowhere_and_the_old_feed_record_of_that_ticket_no_longer_counts(self):
        ledger.submit(self.con, closed())
        ledger.submit(self.con, reopened())
        rec = [{"ticket": "T1", "actor": "a", "time": "t", "evidence": "u"}, {"ticket": "T2", "actor": "a", "time": "t", "evidence": "u"}]
        self.assertEqual(list(drift.closed_by_hand(self.con, rec)), ["T2"])
        board = {"T1": {"status": "0 Backlog", "release": None}, "T2": {"status": "1 Ready for Build", "release": None}}
        out = drift.run_daily(self.con, board, [], "2026-11-28", 5000, closed=rec)
        self.assertEqual(sorted((d["ticket"], d["kind"]) for d in out["diffs"]), [("T1", "fix"), ("T2", "closed_by_hand")])      # T1 is an ordinary ticket again: its board gets fixed


class Log(unittest.TestCase):
    def test_the_feed_record_file_is_read_line_by_line_and_a_bad_line_or_missing_file_is_not_a_close(self):
        import json
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "closed-by-hand.jsonl")
            with open(p, "w") as f:
                f.write(json.dumps({"ticket": "T1", "actor": "a", "time": "t", "event_id": "e", "evidence": "u", "seen_ts": 1}) + "\nnot json\n[1]\n\n")
            self.assertEqual([r["ticket"] for r in drift.read_closed_log(p)], ["T1"])
            self.assertIsNone(drift.read_closed_log(os.path.join(d, "nope.jsonl")))      # missing = not read (the caller says not checked), never "no closes"


if __name__ == "__main__":
    unittest.main()
