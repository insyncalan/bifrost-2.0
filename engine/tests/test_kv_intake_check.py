"""intake_check --kv: the decision (stage by name, provisional, not checked) is a pure function over rows = {ticket: row dict}; no store here."""
import io
import os
import sys
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout

from bifrost import intake_check, kv_ledger


def rows(stages):
    return {k: {"row": int(k), "stage": s, "stage_numbering": 2} for k, s in stages.items()}


def board(**kw):
    return {"tickets": {t: {"project_fields": {"Status": {"raw": raw}}, "issue_state": "open"} for t, raw in kw.items()}}


class KvIntake(unittest.TestCase):
    def setUp(self):
        self.rows = rows({"1": 5, "2": 6, "3": 3, "4": 4, "5": 2})

    def test_kv7_reads_as_engine_5_and_kv8_as_engine_6(self):
        flags, nc, st = intake_check.kv_decide(self.rows, board=board(**{"1": "5 Merged", "2": "6 Released"}))
        self.assertEqual(flags, [])
        self.assertEqual(st["1"], (5, False))
        self.assertEqual(st["2"], (6, False))

    def test_a_board_mismatch_uses_the_engine_stage(self):
        flags, _nc, _st = intake_check.kv_decide(self.rows, board=board(**{"1": "6 Released"}))
        f = [x for x in flags if x["ticket"] == "1"]
        self.assertEqual((len(f), f[0]["flag"], f[0]["ledger_stage"], f[0]["board_stage"]), (1, "c", 5, 6))

    def test_provisional_stage_is_flagged_in_words(self):
        _f, nc, st = intake_check.kv_decide(self.rows)
        self.assertEqual((st["3"], st["4"], st["5"]), ((3, True), (4, True), (2, False)))
        self.assertTrue(any("provisional" in x and x.startswith("not checked: 3 ") for x in nc))

    def test_sub_state_settles_the_stage_and_is_not_provisional(self):
        r = {"1": {"stage": 3, "sub_state": "qa", "stage_numbering": 2}, "2": {"stage": 4, "sub_state": "rework", "stage_numbering": 2}}
        _f, _nc, st = intake_check.kv_decide(r)
        self.assertEqual((st["1"], st["2"]), ((3, False), (4, False)))

    def test_provisional_board_mismatch_is_not_a_flag(self):
        flags, nc, _st = intake_check.kv_decide(self.rows, board=board(**{"4": "3 QA"}))
        self.assertEqual([f for f in flags if f["ticket"] == "4"], [])
        self.assertTrue(any("provisional" in x and "4" in x and "board" in x for x in nc))

    def test_missing_row_is_not_checked(self):
        flags, nc, st = intake_check.kv_decide(self.rows, tickets=["99"])
        self.assertEqual((flags, st), ([], {}))
        self.assertTrue(any("99" in x and "no row in the KV" in x for x in nc))

    def test_stage_outside_the_rules_is_not_checked(self):
        flags, nc, st = intake_check.kv_decide({"7": {"stage": 1, "sub_state": "qa", "stage_numbering": 2}})
        self.assertEqual((flags, st), ([], {}))
        self.assertTrue(any("7" in x and "not in the stage rules" in x for x in nc))

    def test_event_data_is_not_checked_for_every_ticket(self):
        flags, nc, _st = intake_check.kv_decide(self.rows, bodies={"1": "x"})
        self.assertEqual(flags, [])
        for t in "12345":
            self.assertTrue(any(x.startswith("not checked: %s " % t) and "NOT CHECKED: the KV holds no event bodies" in x for x in nc), t)
        self.assertEqual(intake_check.kv_clean(flags, nc), None)

    def test_decide_does_not_change_its_input_rows(self):
        before = {t: dict(r) for t, r in self.rows.items()}
        intake_check.kv_decide(self.rows, board=board(**{"1": "6 Released"}))
        self.assertEqual(self.rows, before)      # the tools never write the KV: the live check (live_kv/check_reads.py) runs this against the real rows

    def test_cli_kv_says_live_kv_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), redirect_stdout(out), redirect_stderr(err):
            rc = intake_check.main(["--kv"])
        self.assertEqual(rc, 2)
        self.assertEqual(err.getvalue().strip(), "NOT CHECKED: live KV not reachable: x")
        self.assertEqual(out.getvalue(), "")

    def test_sqlite_mode_still_needs_db(self):
        self.assertEqual(intake_check.main([]), 2)


if __name__ == "__main__":
    unittest.main()
