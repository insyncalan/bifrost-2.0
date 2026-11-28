"""P9b-02 exact-value pins: the drift check's orders, log lines and alerts asserted as whole dicts, so a renamed key, a changed text or a wrong kind fails.
Before this file the keys and texts of the card-missing, no-ledger-row, old-stage and missing-events outputs were asserted only in part.
Run: cd engine && python3 -m unittest tests.test_p9b_drift_exact"""
import unittest

from bifrost import drift

NOW = 1795000000      # hour 498611
H = 498611
ROW = {"1712": {"stage": "2", "release": "1.4", "seq": 7}}
CARD_FIXES = [{"kind": "BOARD_SET", "ticket": "1712", "field": "status", "value": "2 Build", "key": "drift:1712:status:2 Build:7:%d" % H},
              {"kind": "BOARD_SET", "ticket": "1712", "field": "release", "value": "v1.4", "key": "drift:1712:release:1.4:7:%d" % H}]
CARD_DIFFS = [{"ticket": "1712", "field": "status", "board": None, "ledger": "2 Build"}, {"ticket": "1712", "field": "release", "board": None, "ledger": "1.4"}]


def card_line(reason, explained):
    return {"key": "drift:1712:card:not_on_board:7:%d" % H, "ticket": "1712", "field": "card", "board": None, "ledger": "2 Build", "action": "board fixed",
            "kind": "not_on_board", "reason": reason, "explained": explained, "hour": H}


def status_line(board, kind, reason, explained=False, key=None, action="board fixed"):
    return {"key": key or "drift:1712:status:2 Build:7:%d" % H, "ticket": "1712", "field": "status", "board": board, "ledger": "2 Build", "action": action,
            "kind": kind, "reason": reason, "explained": explained, "hour": H}


class NotOnBoard(unittest.TestCase):
    def check(self, got, line):
        self.assertEqual(got, {"checked": True, "diffs": CARD_DIFFS, "fixes": CARD_FIXES, "alerts": [], "log": [line]})

    def test_1_issue_state_unknown_open_and_closed_texts(self):
        self.check(drift.board_vs_ledger({}, ROW, NOW), card_line("not on board, issue state not checked", False))
        self.check(drift.board_vs_ledger({}, ROW, NOW, issue_states={"1712": "open"}), card_line("not on board, issue open", False))
        self.check(drift.board_vs_ledger({}, ROW, NOW, issue_states={"1712": "closed completed"}), card_line("not on board: issue closed (completed)", True))
        self.check(drift.board_vs_ledger({}, ROW, NOW, issue_states={"1712": "closed not_planned"}), card_line("not on board: issue closed (not planned)", True))
        self.check(drift.board_vs_ledger({}, ROW, NOW, issue_states={"1712": "closed duplicate"}), card_line("not on board: issue closed (duplicate)", True))

    def test_2_a_named_cause_wins_and_is_the_reason_text(self):
        self.check(drift.board_vs_ledger({}, ROW, NOW, causes={"1712": "moved"}, issue_states={"1712": "open"}), card_line("not on board: moved", True))

    def test_3_a_ledger_row_with_a_stage_but_no_release_is_ordered_for_the_status_only(self):
        got = drift.board_vs_ledger({}, {"1712": {"stage": "2", "release": None, "seq": 7}}, NOW)
        self.assertEqual((got["diffs"], got["fixes"]), (CARD_DIFFS[:1], CARD_FIXES[:1]))

    def test_4_the_board_could_not_be_read_returns_the_whole_not_checked_shape(self):
        self.assertEqual(drift.board_vs_ledger(None, ROW, NOW), {"checked": False, "diffs": None, "fixes": [], "alerts": [],
                                                                  "log": [{"line": "NOT CHECKED: the board could not be read, no drift check this hour"}]})


class StatusKinds(unittest.TestCase):
    def one(self, status, release="1.4"):
        return drift.board_vs_ledger({"1712": {"status": status, "release": release}}, ROW, NOW)

    def test_5_a_plain_status_diff_whole_result(self):
        self.assertEqual(self.one("1 Ready for Build"), {"checked": True, "diffs": [{"ticket": "1712", "field": "status", "board": "1 Ready for Build", "ledger": "2 Build"}],
                                                         "fixes": [CARD_FIXES[0]], "alerts": [], "log": [status_line("1 Ready for Build", "status", "board differs from ledger")]})

    def test_6_a_release_diff_whole_result(self):
        got = self.one("2 Build", "v1.3")
        self.assertEqual(got["diffs"], [{"ticket": "1712", "field": "release", "board": "1.3", "ledger": "1.4"}])
        self.assertEqual(got["fixes"], [CARD_FIXES[1]])
        self.assertEqual(got["log"], [{"key": "drift:1712:release:1.4:7:%d" % H, "ticket": "1712", "field": "release", "board": "1.3", "ledger": "1.4", "action": "board fixed",
                                       "kind": "release", "reason": "board differs from ledger", "explained": False, "hour": H}])

    def test_7_old_3_old_4_and_ambiguous_texts_and_kinds(self):
        old3 = "old stage 3 PR open: the design keeps a draft PR in Build and starts QA at Ready for QA (design line 115), so no alias to 3 QA"
        self.assertEqual(self.one("3 PR open")["log"], [status_line("3 PR open", "status_old_stage", old3)])
        self.assertEqual(self.one("4 In reads")["log"], [status_line("4 In reads", "status_old_stage", "old stage 4, ruling open (P11-Q1 c)")])
        self.assertEqual(self.one("6 Reads")["log"], [status_line("6 Reads", "status_ambiguous", "ambiguous old stage")])
        for s in ("3 PR open", "4 In reads", "6 Reads"):
            self.assertEqual(self.one(s)["fixes"], [CARD_FIXES[0]], s)      # all three are still fixed from the ledger

    def test_8_an_alias_is_logged_with_its_key_and_ordered_nowhere(self):
        got = self.one("2 Building")
        self.assertEqual(got, {"checked": True, "diffs": [], "fixes": [], "alerts": [], "log": [
            status_line("2 Building", "status_alias", "board old numbering (alias map)", True, key="drift:1712:status:alias:2 Build:7:%d" % H, action="no order (board untouched until cutover)")]})


class NoLedgerRow(unittest.TestCase):
    def test_9_alert_and_log_line_whole_values(self):
        got = drift.board_vs_ledger({"9999": {"status": "2 Build", "release": "v1.4"}}, {}, NOW)
        self.assertEqual(got, {"checked": True, "diffs": [], "fixes": [],
                               "alerts": [{"to": ["Wanda"], "ticket": "9999", "key": "drift:9999:no-ledger-row", "why": "a board card has no ledger row: left as it is, a person must look"}],
                               "log": [{"key": "drift:9999:no-ledger-row", "ticket": "9999", "field": "card", "board": "2 Build", "ledger": None, "action": "alert", "kind": "no_ledger_row",
                                        "reason": "a board card has no ledger row", "explained": False, "hour": H}]})

    def test_10_the_alerts_are_in_ticket_order(self):
        got = drift.board_vs_ledger({"20": {"status": "x", "release": "1.4"}, "3": {"status": "x", "release": "1.4"}, "100": {"status": "x", "release": "1.4"}}, {}, NOW)
        self.assertEqual([a["ticket"] for a in got["alerts"]], ["100", "20", "3"])      # sorted as text


class MissingEvents(unittest.TestCase):
    FACTS = [{"source": "github", "source_id": "a", "ticket": "7"}, {"source": "github", "source_id": "b"}]
    WHY = "GitHub held an event the ledger never took in"

    def test_11_take_in_and_alerts_whole_values_in_the_order_read(self):
        self.assertEqual(drift.missing_events(self.FACTS, set(), NOW), {"checked": True, "take_in": self.FACTS, "alerts": [
            {"to": ["Wanda"], "event_id": "github:a", "ticket": "7", "why": self.WHY}, {"to": ["Wanda"], "event_id": "github:b", "ticket": None, "why": self.WHY}]})

    def test_12_a_failed_read_is_the_whole_not_checked_shape(self):
        self.assertEqual(drift.missing_events(None, {"github:a"}, NOW), {"checked": False, "take_in": [], "alerts": [], "line": "NOT CHECKED: GitHub could not be read, no catch-up this hour"})

    def test_13_an_empty_read_is_checked_and_takes_in_nothing(self):
        self.assertEqual(drift.missing_events([], set(), NOW), {"checked": True, "take_in": [], "alerts": []})

    def test_14_a_held_fact_between_two_new_ones_is_skipped_and_a_repeat_keeps_the_first(self):
        facts = [self.FACTS[0], {"source": "github", "source_id": "held", "ticket": "1"}, self.FACTS[1], dict(self.FACTS[0], ticket="other")]
        got = drift.missing_events(facts, {"github:held"}, NOW)
        self.assertEqual(got["take_in"], self.FACTS)
        self.assertEqual([a["event_id"] for a in got["alerts"]], ["github:a", "github:b"])

    def test_15_the_same_source_id_from_another_source_is_a_different_event(self):
        facts = [{"source": "engine", "source_id": "a", "ticket": "7"}]
        self.assertEqual(drift.missing_events(facts, {"github:a"}, NOW)["take_in"], facts)


if __name__ == "__main__":
    unittest.main()
