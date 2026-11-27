"""P9b (plan: hourly drift check, shadow beside Keeper 7 days). One test per done item: the board is fixed from the ledger (never the other way), a failed read is
'not checked', a GitHub fact the ledger never took in is taken in and alerted, the shadow diff gets a reason or stays unexplained, and the 7-day rule.
Run: cd engine && python3 -m unittest tests.test_p9b_drift"""
import unittest

from bifrost import drift

NOW = 1795000000
LEDGER = {"1712": {"stage": "2", "release": "1.4", "seq": 7}, "1713": {"stage": "3", "release": "1.4", "seq": 3}}


class Drift(unittest.TestCase):
    def test_1_the_board_is_fixed_from_the_ledger_and_a_retry_never_doubles(self):
        board = {"1712": {"status": "1 Ready for Build", "release": "1.4"}, "1713": {"status": "3 QA", "release": "1.4"}}
        got = drift.board_vs_ledger(board, LEDGER, NOW)
        self.assertEqual([(f["ticket"], f["field"], f["value"]) for f in got["fixes"]], [("1712", "status", "2 Build")])      # the ledger decides
        self.assertEqual([(l["ticket"], l["board"], l["ledger"], l["action"], l["explained"]) for l in got["log"]], [("1712", "1 Ready for Build", "2 Build", "board fixed", False)])
        self.assertEqual(drift.board_vs_ledger(board, LEDGER, NOW)["fixes"][0]["key"], got["fixes"][0]["key"])      # same drift, same key: a retry never doubles
        self.assertEqual(drift.board_vs_ledger({t: {"status": LEDGER[t]["stage"] and drift.STATUS[LEDGER[t]["stage"]], "release": "1.4"} for t in LEDGER}, LEDGER, NOW)["fixes"], [])
        extra = drift.board_vs_ledger(dict(board, **{"9999": {"status": "2 Build", "release": "1.4"}}), LEDGER, NOW)      # a board card with a real release and no ledger row: alert, never a fix (fixture release None -> 1.4 on Wanda's ruling 27-11 09:46)
        self.assertEqual(([f["ticket"] for f in extra["fixes"]], [a["ticket"] for a in extra["alerts"]]), (["1712"], ["9999"]))

    def test_1b_a_card_with_no_real_release_has_no_alert_but_a_real_release_has(self):
        for rel in (None, "", "  ", "backlog", "1", "Unscheduled", "Backlog - Windows porting release"):
            got = drift.board_vs_ledger({"8888": {"status": "2 Build", "release": rel}}, {}, NOW)
            self.assertEqual((got["alerts"], got["log"], got["fixes"]), ([], [], []), rel)
        for rel in ("1.4", " 1.3.6 ", "v1.3.6", "V1.4"):                         # the board names are 'v1.3.6' (Wanda 27-11 09:48: same as the ledger's 1.3.6)
            self.assertEqual([a["ticket"] for a in drift.board_vs_ledger({"8888": {"status": "2 Build", "release": rel}}, {}, NOW)["alerts"]], ["8888"], rel)

    def test_1c_the_board_release_v1_3_6_equals_the_ledger_release_1_3_6(self):
        ledger = {"1712": {"stage": "2", "release": "1.3.6", "seq": 4}}
        same = drift.board_vs_ledger({"1712": {"status": "2 Build", "release": "v1.3.6"}}, ledger, NOW)
        self.assertEqual((same["diffs"], same["fixes"]), ([], []))
        other = drift.board_vs_ledger({"1712": {"status": "2 Build", "release": "v1.3.9"}}, ledger, NOW)
        self.assertEqual([(d["field"], d["board"], d["ledger"]) for d in other["diffs"]], [("release", "1.3.9", "1.3.6")])
        self.assertEqual([(f["field"], f["value"]) for f in other["fixes"]], [("release", "v1.3.6")])      # the fix is written in the board's own form
        none = drift.board_vs_ledger({"1712": {"status": "2 Build", "release": None}}, ledger, NOW)
        self.assertEqual([(d["field"], d["board"]) for d in none["diffs"]], [("release", None)])

    def test_2_a_board_that_could_not_be_read_is_not_checked_never_no_change(self):
        got = drift.board_vs_ledger(None, LEDGER, NOW)
        self.assertEqual((got["checked"], got["fixes"], got["diffs"]), (False, [], None))
        self.assertTrue(got["log"][0]["line"].startswith("NOT CHECKED"))

    def test_3_a_github_fact_the_ledger_never_took_in_is_taken_in_and_alerted(self):
        facts = [{"source": "github", "source_id": "pr-merged:101", "ticket": "1712"}, {"source": "github", "source_id": "tag:v1.4.0", "ticket": None}]
        got = drift.missing_events(facts, {"github:tag:v1.4.0"}, NOW)
        self.assertEqual([e["source_id"] for e in got["take_in"]], ["pr-merged:101"])
        self.assertEqual([(a["to"], a["event_id"]) for a in got["alerts"]], [(["Wanda"], "github:pr-merged:101")])
        self.assertEqual(drift.missing_events(facts, {"github:tag:v1.4.0", "github:pr-merged:101"}, NOW)["take_in"], [])      # taken in already: nothing
        self.assertEqual(drift.missing_events(None, set(), NOW)["checked"], False)      # a failed GitHub read is not checked

    def test_4_a_shadow_difference_gets_a_reason_or_stays_unexplained(self):
        shadow, keeper = {"1": "5", "2": "3", "3": "2", "4": "4"}, {"1": "5", "2": "3", "3": "3", "4": "6"}
        got = drift.shadow_compare(shadow, keeper, {"4": "duty 9: release event not in the collector"})
        self.assertEqual([(d["ticket"], d["reason"], d["explained"]) for d in got], [("3", "unexplained", False), ("4", "duty 9: release event not in the collector", True)])

    def test_5_seven_clean_days_with_the_drills_pass_and_one_unexplained_day_restarts_the_count(self):
        days = [("27-11", 0, {"release_cut"}), ("28-11", 0, {"force_push"}), ("29-11", 0, {"revert"}), ("30-11", 0, set()), ("01-12", 0, {"hand_merge"}), ("02-12", 0, set()), ("03-12", 0, set())]
        self.assertEqual(drift.shadow_verdict(days)["pass"], True)
        self.assertEqual(drift.shadow_verdict(days[:6])["pass"], False)      # six days are not seven
        bad = days[:3] + [("30-11", 2, set())] + days[4:]
        got = drift.shadow_verdict(bad)
        self.assertEqual((got["pass"], got["clean_days"]), (False, 3))      # the bad day restarts the count: three clean days since it
        early = [("%02d" % i, 0, {"release_cut", "force_push", "revert", "hand_merge"} if i < 3 else set()) for i in range(10)]
        self.assertEqual((drift.shadow_verdict(early)["pass"], drift.shadow_verdict(early)["clean_days"]), (False, 10))      # drills only on days 0-2 of 10 clean days: not in the last 7
        self.assertEqual(drift.board_vs_ledger({"1712": {"status": "1 Ready for Build", "release": "1.4"}}, LEDGER, NOW + 7200)["fixes"][0]["key"] != drift.board_vs_ledger(
            {"1712": {"status": "1 Ready for Build", "release": "1.4"}}, LEDGER, NOW)["fixes"][0]["key"], True)      # a card moved back an hour later gets a new fix key
        twice = drift.missing_events([{"source": "github", "source_id": "x:1"}] * 2, set(), NOW)
        self.assertEqual(len(twice["take_in"]), 1)      # one fact listed twice in a read is taken in once
        self.assertIn("revert", drift.shadow_verdict([d for d in days if "revert" not in d[2]])["missing_drills"])


if __name__ == "__main__":
    unittest.main()
