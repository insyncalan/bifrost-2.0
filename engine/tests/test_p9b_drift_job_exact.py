"""P9b-02 exact-value pins for the hourly drift job: the whole order, alert, drift-log line, return value and count, asserted as full values.
Run: cd engine && python3 -m unittest tests.test_p9b_drift_job_exact"""
import json
import os
import tempfile
import unittest

from bifrost import dume, drift_job

T0 = 1_795_000_000      # hour 498611, 2026-11-18 Dubai
H = T0 // 3600
HOUR = 3600
FACT = {"ticket": "1712", "seq": 3, "source": "github", "source_id": "pr-merged:101", "event": {"kind": "PR_MERGED"}, "stage": None, "actor": "dume-bot", "role": "Engine", "ts": T0}
WHY = "GitHub held an event the ledger never took in"


class Transport:
    def __init__(self, board, facts, states=False):
        self.b, self.f, self.s, self.asked = board, facts, states, []
        if states is not False:      # False = a transport with no issue_states at all; None = one whose read failed
            self.issue_states = self._issue_states

    def board(self):
        return self.b

    def github_facts(self, since):
        return self.f

    def _issue_states(self, tickets):
        self.asked.append(tickets)
        return self.s


class Exact(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="p9b-x-")
        self.addCleanup(d.cleanup)
        self.gw = dume.Gateway(os.path.join(d.name, "l.db"), now=lambda: T0, alert=lambda a: None)
        self.addCleanup(self.gw.close)
        for seq, kind, stage in ((1, "TICKET_CREATED", 0), (2, "BRANCH_CREATED", 2)):
            self.gw.append({"ticket": "1712", "seq": seq, "source": "engine", "source_id": "1712-%d" % seq, "event": {"kind": kind}, "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": T0})
        self.log, self.out = os.path.join(d.name, "drift.jsonl"), []

    def run_hour(self, t, hour=0, **kw):
        return drift_job.run_hour(t, self.gw, self.log, T0 + hour * HOUR, self.out.append, **kw)

    def lines(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def test_1_ledger_rows_whole_value(self):
        self.assertEqual(drift_job.ledger_rows(self.gw), {"1712": {"stage": "2", "release": None, "seq": 2}})

    def test_2_a_status_diff_whole_return_order_and_log_line(self):
        got = self.run_hour(Transport({"1712": {"status": "1 Ready for Build", "release": None}}, []))
        self.assertEqual(got, {"checked": True, "github_checked": True, "fixed": 1, "taken_in": 0, "kinds": [("status", False, 1)]})
        key = "drift:1712:status:2 Build:2:%d" % H
        self.assertEqual(self.out, [{"kind": "BOARD_SET", "ticket": "1712", "field": "status", "value": "2 Build", "key": key}])
        self.assertEqual(self.lines(), [{"key": key, "ticket": "1712", "field": "status", "board": "1 Ready for Build", "ledger": "2 Build", "action": "board fixed", "kind": "status",
                                         "reason": "board differs from ledger", "explained": False, "hour": H}])

    def test_2b_the_drift_log_file_text_is_one_sorted_key_json_line_per_diff(self):
        self.run_hour(Transport({"1712": {"status": "1 Ready for Build", "release": None}}, []))
        with open(self.log, encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text, '{"action": "board fixed", "board": "1 Ready for Build", "explained": false, "field": "status", "hour": %d, "key": "drift:1712:status:2 Build:2:%d", '
                               '"kind": "status", "ledger": "2 Build", "reason": "board differs from ledger", "ticket": "1712"}\n' % (H, H))

    def test_3_a_failed_board_read_whole_log_line_and_return(self):
        got = self.run_hour(Transport(None, []))
        self.assertEqual(got, {"checked": False, "github_checked": True, "fixed": 0, "taken_in": 0, "kinds": []})
        self.assertEqual(self.lines(), [{"line": "NOT CHECKED: the board could not be read, no drift check this hour", "key": "not-checked:board:%d" % H, "hour": H}])
        self.assertEqual(self.out, [])

    def test_4_a_failed_github_read_whole_log_line_and_return(self):
        got = self.run_hour(Transport({"1712": {"status": "2 Build", "release": None}}, None))
        self.assertEqual(got, {"checked": True, "github_checked": False, "fixed": 0, "taken_in": 0, "kinds": []})
        self.assertEqual(self.lines(), [{"line": "NOT CHECKED: GitHub could not be read, no catch-up this hour", "key": "not-checked:github:%d" % H, "hour": H}])
        self.assertEqual(self.gw.con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0], 0)

    def test_5_a_missing_event_takes_in_and_the_alert_is_the_whole_order(self):
        got = self.run_hour(Transport({"1712": {"status": "2 Build", "release": None}}, [FACT]))
        self.assertEqual(got, {"checked": True, "github_checked": True, "fixed": 0, "taken_in": 1, "kinds": []})
        self.assertEqual(self.out, [{"to": ["Wanda"], "event_id": "github:pr-merged:101", "ticket": "1712", "why": WHY, "kind": "ALERT"}])
        self.assertEqual([r[0] for r in self.gw.con.execute("SELECT event_id FROM inbox")], ["github:pr-merged:101"])
        self.assertEqual(drift_job.held_ids(self.gw), {"engine:1712-1", "engine:1712-2", "github:pr-merged:101"})

    def test_6_a_missing_card_asks_only_that_ticket_and_the_closed_state_explains_it(self):
        t = Transport({"1": {"status": "0 Backlog", "release": None}}, [], {"1712": "closed completed"})
        got = self.run_hour(t)
        self.assertEqual(t.asked, [["1712"]])
        self.assertEqual(got["kinds"], [("not_on_board", True, 1)])
        self.assertEqual(self.lines()[0]["reason"], "not on board: issue closed (completed)")

    # FINDING: in drift_job.run_hour (drift_job.py:88-91) a board order is emitted only if its key is among the keys newly written to the drift log. For a card MISSING from the
    # board, board_vs_ledger gives the orders per-field keys (drift:T:status:... / drift:T:release:...) while the log line key is drift:T:card:not_on_board:..., so those orders are
    # never emitted and fixed is 0. RULED 28-11 (option B, a ruling of 28-11): for a card missing from the board, Dum-E adds the card; this is not built; run_hour emits no
    # BOARD_SET for it on purpose (a BOARD_SET on a card that does not exist cannot succeed); the add-card duty is a later row. The marker stays until that add-card row is built;
    # then this test is rewritten for that row. Assertions below are unchanged.
    @unittest.expectedFailure
    def test_missing_card_orders_are_emitted_by_run_hour_expected_failure(self):
        key = "drift:1712:status:2 Build:2:%d" % H
        got = self.run_hour(Transport({"1": {"status": "0 Backlog", "release": None}}, []))
        self.assertEqual(self.out, [{"kind": "BOARD_SET", "ticket": "1712", "field": "status", "value": "2 Build", "key": key}])
        self.assertEqual(got["fixed"], len(self.out))

    def test_7_one_unread_issue_state_is_the_whole_not_checked_line(self):
        self.run_hour(Transport({"1": {"status": "0 Backlog", "release": None}}, [], None))
        self.assertEqual(self.lines()[-1], {"key": "not-checked:issues:%d" % H, "line": "NOT CHECKED: the state of 1 issues that are not on the board was not read, they stay unexplained", "hour": H})

    def test_8_a_no_ledger_row_alert_is_the_whole_order_with_the_alert_kind(self):
        self.run_hour(Transport({"1712": {"status": "2 Build", "release": None}, "9999": {"status": "2 Build", "release": "v1.4"}}, []))
        self.assertEqual(self.out, [{"to": ["Wanda"], "ticket": "9999", "key": "drift:9999:no-ledger-row", "why": "a board card has no ledger row: left as it is, a person must look", "kind": "ALERT"}])

    def test_9_the_orders_come_before_the_alerts(self):
        board = {"1712": {"status": "1 Ready for Build", "release": None}, "9999": {"status": "2 Build", "release": "1.4"}}
        self.run_hour(Transport(board, [FACT]))
        self.assertEqual([o["kind"] for o in self.out], ["BOARD_SET", "ALERT", "ALERT"])
        self.assertEqual([o.get("ticket") for o in self.out], ["1712", "9999", "1712"])

    BOARD_BOTH = {"1712": {"status": "1 Ready for Build", "release": None}, "9999": {"status": "2 Build", "release": "1.4"}}
    FIX = {"kind": "BOARD_SET", "ticket": "1712", "field": "status", "value": "2 Build"}
    ALERT = {"to": ["Wanda"], "ticket": "9999", "key": "drift:9999:no-ledger-row", "why": "a board card has no ledger row: left as it is, a person must look", "kind": "ALERT"}

    def test_15_a_same_hour_retry_emits_the_board_fix_once_and_logs_it_once(self):
        t = Transport({"1712": {"status": "1 Ready for Build", "release": None}}, [])
        key = "drift:1712:status:2 Build:2:%d" % H
        first = self.run_hour(t)
        self.assertEqual(first["fixed"], 1)
        self.assertEqual(self.out, [dict(self.FIX, key=key)])
        lines_after_first = self.lines()
        self.assertEqual(len(lines_after_first), 1)
        again = self.run_hour(t)
        self.assertEqual(again, {"checked": True, "github_checked": True, "fixed": 0, "taken_in": 0, "kinds": [("status", False, 1)]})
        self.assertEqual(self.out, [dict(self.FIX, key=key)])
        self.assertEqual(self.lines(), lines_after_first)

    def test_16_a_same_hour_retry_sends_the_no_ledger_row_alert_once_and_logs_it_once(self):
        t = Transport({"1712": {"status": "2 Build", "release": None}, "9999": {"status": "2 Build", "release": "v1.4"}}, [])
        self.run_hour(t)
        self.assertEqual(self.out, [self.ALERT])
        lines_after_first = self.lines()
        self.assertEqual([l["key"] for l in lines_after_first], ["drift:9999:no-ledger-row"])
        self.run_hour(t)
        self.assertEqual(self.out, [self.ALERT])
        self.assertEqual(self.lines(), lines_after_first)

    def test_17_the_next_hour_emits_the_fix_again_but_the_hourless_alert_stays_once(self):
        t = Transport(self.BOARD_BOTH, [])
        self.run_hour(t)
        self.run_hour(t)
        key0, key1 = "drift:1712:status:2 Build:2:%d" % H, "drift:1712:status:2 Build:2:%d" % (H + 1)
        self.assertEqual(self.out, [dict(self.FIX, key=key0), self.ALERT])
        nxt = self.run_hour(t, hour=1)
        self.assertEqual(nxt["fixed"], 1)
        self.assertEqual(self.out, [dict(self.FIX, key=key0), self.ALERT, dict(self.FIX, key=key1)])
        self.assertEqual([l["key"] for l in self.lines()], [key0, "drift:9999:no-ledger-row", key1])

    def test_18_the_github_read_starts_one_hour_back_and_after_an_outage_at_zero(self):
        class Spy(Transport):
            def github_facts(self, since):
                self.asked.append(since)
                return []
        board = {"1712": {"status": "2 Build", "release": None}}
        t = Spy(board, [])
        self.run_hour(t)
        self.assertEqual(t.asked, [T0 - HOUR])
        self.run_hour(t, after_outage=True)
        self.assertEqual(t.asked, [T0 - HOUR, 0])
        self.run_hour(t, hour=2, after_outage=False)
        self.assertEqual(t.asked, [T0 - HOUR, 0, T0 + HOUR])


class Counts(unittest.TestCase):
    LINES = [{"kind": "status", "explained": False, "hour": H}, {"kind": "status_alias", "explained": True, "hour": H}, {"kind": "status", "explained": False, "hour": H + 1},
             {"kind": "status_alias", "hour": H + 1}, {"line": "NOT CHECKED: x", "hour": H}, {"kind": "shadow", "explained": True, "hour": H}]

    def test_10_counts_by_kind_sorted_and_missing_explained_is_false(self):
        self.assertEqual(drift_job.counts_by_kind(self.LINES), [("shadow", True, 1), ("status", False, 2), ("status_alias", False, 1), ("status_alias", True, 1)])
        self.assertEqual(drift_job.counts_by_kind([]), [])

    def test_11_the_summary_line_text(self):
        self.assertEqual(drift_job.summary_line([]), "drift kinds: none")
        self.assertEqual(drift_job.summary_line([("shadow", True, 1), ("status", False, 2)]), "drift kinds: shadow explained 1; status unexplained 2")

    def test_12_the_daily_count_takes_one_dubai_day_only_and_the_day_ends_at_midnight_dubai(self):
        mid = 1795032000      # an hour boundary; the Dubai date of that hour and of the hour before are read from the same zone the code uses
        import datetime
        day = datetime.datetime.fromtimestamp(mid, drift_job.DUBAI).strftime("%Y-%m-%d")
        before = {"kind": "status", "explained": False, "hour": mid // 3600 - 1}
        after = {"kind": "status", "explained": True, "hour": mid // 3600}
        nc = {"line": "NOT CHECKED: x", "hour": mid // 3600}
        want_day = datetime.datetime.fromtimestamp(mid, drift_job.DUBAI).strftime("%Y-%m-%d")
        self.assertEqual(drift_job.daily_count([before, after, nc], want_day), {"date": want_day, "diffs": 1, "unexplained": 0, "not_checked": 1})
        prev = datetime.datetime.fromtimestamp(mid - 3600, drift_job.DUBAI).strftime("%Y-%m-%d")
        self.assertEqual(drift_job.daily_count([before, after, nc], prev), {"date": prev, "diffs": 1, "unexplained": 1, "not_checked": 0})
        self.assertEqual(day, want_day)


class CompareExact(unittest.TestCase):
    def test_13_a_shadow_line_whole_value_with_and_without_a_note(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "x.jsonl")
            self.assertEqual(drift_job.compare_hour({"2": "3", "5": "1"}, {"2": "4", "5": "1"}, log, T0, note="seeded map"), 1)
            self.assertEqual(drift_job.compare_hour({"6": "3"}, {"6": "4"}, log, T0, known={"6": "duty 9"}), 1)
            with open(log, encoding="utf-8") as f:
                got = [json.loads(x) for x in f]
        self.assertEqual(got, [{"key": "shadow:2:3:4:%d" % H, "ticket": "2", "field": "stage", "shadow": "3", "keeper": "4", "reason": "unexplained (seeded map)", "action": "shadow diff",
                                "kind": "shadow", "explained": False, "hour": H},
                               {"key": "shadow:6:3:4:%d" % H, "ticket": "6", "field": "stage", "shadow": "3", "keeper": "4", "reason": "duty 9", "action": "shadow diff",
                                "kind": "shadow", "explained": True, "hour": H}])

    def test_14_not_checked_names_which_read_failed_and_the_key_is_per_hour(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "x.jsonl")
            drift_job.compare_hour(None, {}, log, T0)
            drift_job.compare_hour({}, None, log, T0 + HOUR)
            with open(log, encoding="utf-8") as f:
                got = [json.loads(x) for x in f]
        self.assertEqual(got, [{"key": "not-checked:shadow-compare:%d" % H, "line": "NOT CHECKED: shadow events could not be read, no shadow compare this hour", "hour": H},
                               {"key": "not-checked:shadow-compare:%d" % (H + 1), "line": "NOT CHECKED: Keeper ledger could not be read, no shadow compare this hour", "hour": H + 1}])


if __name__ == "__main__":
    unittest.main()
