"""P9b-02 pins: exact-line tests for mutants of drift.py and drift_job.py that the drift, job, hourly and alias tests left alive.
Run: cd engine && python3 -m unittest tests.test_p9b_drift_pins"""
import json
import os
import tempfile
import unittest

from bifrost import drift, drift_job, dume

T0 = 1_795_000_000
HOUR = 3600


def env(ticket, seq, kind, stage, sid=None, source="engine"):
    return {"ticket": ticket, "seq": seq, "source": source, "source_id": sid or f"{ticket}-{seq}", "event": {"kind": kind}, "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": T0}


class Pins(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="p9b-pin-")
        self.addCleanup(d.cleanup)
        self.gw = dume.Gateway(os.path.join(d.name, "l.db"), now=lambda: T0, alert=lambda a: None)
        self.addCleanup(self.gw.close)

    def test_1_a_ledger_field_with_no_value_is_never_ordered(self):
        got = drift.board_vs_ledger({"1712": {"status": "2 Build", "release": "1.4"}}, {"1712": {"stage": "2", "release": None, "seq": 1}}, T0)
        self.assertEqual((got["diffs"], got["fixes"], got["log"]), ([], [], []))      # the ledger has no release: the board's is left alone
        got = drift.board_vs_ledger({"1712": {"status": "9 Unknown", "release": "1.4"}}, {"1712": {"stage": "none", "release": "1.4", "seq": 1}}, T0)
        self.assertEqual(got["fixes"], [])      # a stage with no board text is not ordered as None

    def test_a_status_that_differs_only_in_case_is_a_diff(self):
        got = drift.board_vs_ledger({"7": {"status": "2 build", "release": "v1.3"}}, {"7": {"stage": "2", "release": "1.3", "seq": 1}}, T0)
        self.assertEqual([(f["kind"], f["ticket"], f["field"], f["value"]) for f in got["fixes"]], [("BOARD_SET", "7", "status", "2 Build")])
        self.assertEqual(len(got["log"]), 1)

    def test_2_the_fix_key_changes_at_the_exact_hour_boundary_and_not_inside_the_hour(self):
        board, ledger = {"1": {"status": "1 Ready for Build", "release": None}}, {"1": {"stage": "2", "release": None, "seq": 4}}
        key = lambda now: drift.board_vs_ledger(board, ledger, now)["fixes"][0]["key"]
        h = 1_794_999_600      # a multiple of 3600
        self.assertEqual(h % HOUR, 0)
        self.assertEqual((key(h), key(h + HOUR - 1), key(h + HOUR)), (f"drift:1:status:2 Build:4:{h // HOUR}", f"drift:1:status:2 Build:4:{h // HOUR}", f"drift:1:status:2 Build:4:{h // HOUR + 1}"))
        self.assertEqual(drift._hour(h * 1.0 + 0.5), h // HOUR)

    def test_3_a_shadow_pair_of_equal_stages_is_no_diff_even_when_the_strings_are_different_objects(self):
        a, b = "".join(["1", "0"]), "".join(["1", "0"])
        self.assertIsNot(a, b)
        self.assertEqual(drift.shadow_compare({"1": a}, {"1": b}), [])

    def test_4_held_ids_is_the_event_log_and_the_inbox_together(self):
        self.gw.append(env("1712", 1, "TICKET_CREATED", 0))
        self.assertEqual(self.gw.take_in(env("1712", 2, "PR_MERGED", None, sid="pr-merged:5", source="github")), "queued")
        held = drift_job.held_ids(self.gw)
        self.assertIn("engine:1712-1", held)      # in the ledger only
        self.assertIn("github:pr-merged:5", held)      # in the inbox only
        self.assertEqual(held, {"engine:1712-1", "github:pr-merged:5"})      # exactly these two ids
        self.assertEqual(len(held), 2)

    def test_5_ledger_rows_read_stage_and_release_and_seq_from_the_ticket_state(self):
        e = env("1712", 1, "TICKET_CREATED", 0)
        self.gw.append(e)
        self.gw.append(dict(env("1712", 2, "BRANCH_CREATED", 2), event={"kind": "BRANCH_CREATED"}))
        self.gw.con.execute("UPDATE ticket_state SET state = ? WHERE ticket = '1712'", ('{"release": "1.4"}',))
        row = drift_job.ledger_rows(self.gw)["1712"]
        self.assertEqual((row["stage"], row["release"], row["seq"]), ("2", "1.4", 2))
        self.gw.append(env("1713", 1, "TICKET_CREATED", 0))
        self.gw.append(env("1713", 2, "BRANCH_CREATED", 3))
        self.assertEqual(drift_job.ledger_rows(self.gw)["1713"]["stage"], "3")      # the stage comes from the row, not a fixed one

    def test_6_a_failed_github_read_is_one_not_checked_line_per_hour(self):
        class T:
            def board(self):
                return {}

            def github_facts(self, since):
                return None
        d = tempfile.TemporaryDirectory(prefix="p9b-pin6-")
        self.addCleanup(d.cleanup)
        log = os.path.join(d.name, "d.jsonl")
        for hour in (0, 0, 1):
            drift_job.run_hour(T(), self.gw, log, T0 + hour * HOUR, lambda o: None)
        with open(log, encoding="utf-8") as f:
            lines = [json.loads(x) for x in f]
        self.assertEqual(sorted(l["key"] for l in lines if l["line"].startswith("NOT CHECKED: GitHub")), [f"not-checked:github:{T0 // HOUR}", f"not-checked:github:{T0 // HOUR + 1}"])

    def test_7_the_hour_is_cut_not_rounded(self):
        h = 1_794_999_600 // HOUR      # an odd hour number; at 3599.6 s in, a round() instead of int() would give the NEXT hour
        self.assertEqual(h % 2, 1)
        now = h * HOUR + 3599.6
        self.assertEqual(round(now) // HOUR, h + 1)      # the wrong reading would differ
        self.assertEqual(drift._hour(now), h)
        board, ledger = {"1": {"status": "1 Ready for Build", "release": None}}, {"1": {"stage": "2", "release": None, "seq": 4}}
        self.assertEqual(drift.board_vs_ledger(board, ledger, now)["fixes"][0]["key"], f"drift:1:status:2 Build:4:{h}")

    def test_8_one_unexplained_diff_in_a_day_restarts_the_clean_count(self):
        every = set(drift.DRILLS)
        days = [(f"d{i}", 1 if i == 3 else 0, every) for i in range(7)]      # exactly ONE unexplained diff on day 3, seven days in all
        self.assertEqual(drift.shadow_verdict(days), {"pass": False, "clean_days": 3, "missing_drills": []})
        self.assertEqual(drift.shadow_verdict([(f"d{i}", 0, every) for i in range(7)])["pass"], True)      # the same days with no diff pass

    def test_9_a_sub_state_that_names_a_board_status_is_the_ledger_stage(self):
        self.gw.append(env("1712", 1, "TICKET_CREATED", 0))
        self.gw.append(env("1712", 2, "BRANCH_CREATED", 4))
        self.assertEqual(drift_job.ledger_rows(self.gw)["1712"]["stage"], "4")      # no sub_state: the stage number
        self.gw.con.execute("UPDATE ticket_state SET sub_state = '4R' WHERE ticket = '1712'")
        self.assertIn("4R", drift.STATUS)
        self.assertEqual(drift_job.ledger_rows(self.gw)["1712"]["stage"], "4R")      # sub_state is a STATUS key: it is the stage
        self.gw.con.execute("UPDATE ticket_state SET sub_state = 'something else' WHERE ticket = '1712'")
        self.assertEqual(drift_job.ledger_rows(self.gw)["1712"]["stage"], "4")      # not a STATUS key: the stage number again

    def test_10_a_transport_without_issue_states_is_not_asked(self):
        class T:
            def board(self):
                return {}

            def github_facts(self, since):
                return []
        self.gw.append(env("1712", 1, "TICKET_CREATED", 0))
        d = tempfile.TemporaryDirectory(prefix="p9b-pin10-")
        self.addCleanup(d.cleanup)
        got = drift_job.run_hour(T(), self.gw, os.path.join(d.name, "d.jsonl"), T0, lambda o: None)      # the ticket has no card: an issue_states call would fail on this transport
        self.assertTrue(got["checked"])
        self.assertEqual(got["kinds"], [("not_on_board", False, 1)])      # no "NOT CHECKED: issues" line either


if __name__ == "__main__":
    unittest.main()
