"""P7-05 / P7-07 gaps found by a hostile read: mutations that the first tests let live.
P7-05: T20 must carry no effect (a failed merge does not hold), must carry the ticket, and fires from stage 4 only.
P7-07: the stored FEATURE_CHANGE_NEEDED row names who reported and under which role; a second report with other content is not folded into the first.
Run: cd engine && python3 -m unittest tests.test_p7_05_07_gaps"""
import io
import json
import unittest
from contextlib import redirect_stdout

from bifrost import decider, merge_path
from tests.test_p7_07_feature_change import FeatureChange, H

S4 = {"state": "4", "work": "active", "done_check_failed": False}


class MergeFailedGaps(unittest.TestCase):
    def test_1_merge_failed_does_not_hold_the_row(self):
        got = decider.decide(S4, merge_path.merge_failed(H, "conflict", "1712"))
        self.assertEqual((got["state"]["state"], got["state"]["work"], got["effects"]), ("4R", "active", {}))

    def test_2_the_event_carries_ticket_head_and_reason(self):
        ev = merge_path.merge_failed(H, "conflict", "1712")
        self.assertEqual((ev["type"], ev["ticket"], ev["head_sha"], ev["reason"]), ("MERGE_FAILED", "1712", H, "conflict"))

    def test_3_a_second_merge_failed_inside_rework_is_refused(self):
        got = decider.decide({"state": "4R", "work": "active", "done_check_failed": False}, merge_path.merge_failed(H, "red", "1712"))
        self.assertFalse(got["ok"])
        self.assertEqual(got["state"]["state"], "4R")


class FeatureChangeGaps(FeatureChange):
    def stored(self):
        row = self.gw.con.execute("SELECT body, role FROM event_log WHERE ticket = '1712' ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row[0]), row[1]

    def apply(self, why, *extra):
        return self.run_cmd("1712", "--by", "Merge specialist", "--reason", why, "--db", self.path, *extra, "--apply")

    def test_6_the_stored_row_names_the_reporter_and_the_role(self):
        self.to_rework()
        self.assertEqual(self.apply("needs a new setting", "--head", H)[0], 0)
        self.gw.replay()
        body, role = self.stored()
        self.assertEqual(body["reported_by"], "Merge specialist")
        self.assertEqual(role, "Merge specialist")

    def test_6b_by_delegate_keeps_the_role_and_the_queued_envelope_holds_the_head(self):
        self.to_rework()
        code, out = self.run_cmd("1712", "--by", "delegate", "--reason", "needs a new setting", "--db", self.path, "--head", H, "--apply")
        self.assertEqual(code, 0, out)
        queued = json.loads(self.gw.con.execute("SELECT payload FROM outbox WHERE ticket = '1712'").fetchone()[0])
        self.assertEqual(queued["head"], H)                      # the head in the queued envelope is the one given
        self.assertEqual(queued["event"]["head_sha"], H)
        self.assertEqual(queued["role"], "Merge specialist")     # the backup reports under the same ledger role
        self.gw.replay()
        body, role = self.stored()
        self.assertEqual(body["reported_by"], "delegate")
        self.assertEqual(role, "Merge specialist")

    def test_7_another_reason_on_the_same_row_is_its_own_envelope_not_a_fold(self):
        self.to_rework()
        self.assertEqual(self.apply("needs a new setting")[0], 0)
        code, out = self.apply("needs a new column")
        self.assertEqual(code, 0, out)
        self.assertNotIn("already", out)
        self.assertEqual(self.outbox(), 2)

    def test_8_another_head_on_the_same_reason_is_its_own_envelope(self):
        self.to_rework()
        self.assertEqual(self.apply("needs a new setting", "--head", H)[0], 0)
        code, out = self.apply("needs a new setting", "--head", "c" * 40)
        self.assertEqual(code, 0, out)
        self.assertNotIn("already", out)
        self.assertEqual(self.outbox(), 2)

    def test_9_the_same_input_at_another_ts_is_the_same_source_id(self):
        self.to_rework()
        argv = ["1712", "--by", "Merge specialist", "--reason", "needs a new setting", "--db", self.path, "--head", H, "--apply"]
        out = io.StringIO()
        with redirect_stdout(out):
            first = self.cmd.main(list(argv), now=self.now)
            second = self.cmd.main(list(argv), now=self.now + 500)
        self.assertEqual((first, second), (0, 1), out.getvalue())     # same id, other ts = other content: refused, not queued twice
        self.assertIn("already holds this report", out.getvalue())
        self.assertEqual(self.outbox(), 1)


if __name__ == "__main__":
    unittest.main()
