"""audit_ready --kv: the decision is a pure function over rows = {ticket: row dict}; the ready events are NOT CHECKED (the KV holds no event bodies). No store here."""
import io
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout

from bifrost import audit_ready, kv_ledger

NC = "NOT CHECKED: the KV holds no event bodies"


def rows(stages):
    return {k: {"row": int(k), "stage": s, "stage_numbering": 2} for k, s in stages.items()}


class KvAudit(unittest.TestCase):
    def setUp(self):
        self.rows = rows({"1": 5, "2": 6, "3": 3, "4": 1})

    def test_stage_by_name_kv7_is_5_and_kv8_is_6(self):
        lines, _n, _rc = audit_ready.kv_decide(self.rows)
        self.assertIn("now at stage 5", [x for x in lines if x.startswith("1 ")][0])
        self.assertIn("now at stage 6", [x for x in lines if x.startswith("2 ")][0])

    def test_provisional_stage_says_provisional(self):
        lines, _n, _rc = audit_ready.kv_decide(self.rows)
        l3 = [x for x in lines if x.startswith("3 ")][0]
        self.assertIn("stage 3", l3)
        self.assertIn("provisional", l3)
        self.assertNotIn("provisional", [x for x in lines if x.startswith("4 ")][0])

    def test_every_ticket_is_not_checked_never_a_pass(self):
        lines, n, rc = audit_ready.kv_decide(self.rows)
        self.assertEqual((n, rc), (4, 2))
        self.assertEqual(len([x for x in lines if NC in x]), 4)
        self.assertFalse(any("without a body_hash" in x and x.startswith("0 ") for x in lines))

    def test_missing_row_is_not_checked(self):
        lines, n, rc = audit_ready.kv_decide(self.rows, tickets=["99"])
        self.assertEqual((n, rc), (1, 2))
        self.assertIn("no row in the KV", lines[0])

    def test_stage_outside_the_rules_is_not_checked(self):
        lines, n, rc = audit_ready.kv_decide({"7": {"stage": 1, "stage_numbering": 2, "sub_state": "qa"}})
        self.assertEqual((n, rc), (1, 2))
        self.assertIn("not in the stage rules", lines[0])

    def test_empty_rows_is_not_a_pass_it_has_nothing_read(self):
        lines, n, rc = audit_ready.kv_decide({})
        self.assertEqual((n, rc), (0, 2))
        self.assertIn("no tickets read", " ".join(lines))

    def test_decide_does_not_change_its_input_rows(self):
        before = {t: dict(r) for t, r in self.rows.items()}
        audit_ready.kv_decide(self.rows)
        self.assertEqual(self.rows, before)      # never writing the real KV is the live check (live_kv/check_reads.py)

    def test_cli_kv_says_live_kv_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), redirect_stdout(out), redirect_stderr(err):
            rc = audit_ready.main(["--kv"])
        self.assertEqual(rc, 2)
        self.assertEqual(err.getvalue().strip(), "NOT CHECKED: live KV not reachable: x")
        self.assertEqual(out.getvalue(), "")

    def test_sqlite_mode_still_needs_db(self):
        self.assertEqual(audit_ready.main([]), 2)


if __name__ == "__main__":
    unittest.main()
