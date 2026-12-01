"""Row 1892: the operator tool live_kv/check_read_record.py report() says the same as the read gate for a record signed by a relay login: an APPROVE never counts, a CHANGES by such a name or a non-plain login is reported as a blocking read."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "live_kv"))
sys.path.insert(0, os.path.join(HERE, ".."))
import check_read_record as c  # noqa: E402
from bifrost import live_gates as lg  # noqa: E402

HEAD = "a" * 40
H8 = "a" * 8
RELAY = ("dume", "DUME", " dume ", "insyncalan", "InSyncAlan", "ｄｕｍｅ", "du​me")
BOT = ("dume[bot]", "insyncalan[bot]", "Dume[BOT]", "ｄｕｍｅ[bot]", "du​me[b​ot]")
NONPLAIN = ("the dume", "Re ader", "Réader")


def row(by, verdict, commenter=None, at=100, **kw):
    rec = dict(sha8=H8, verdict=verdict, by=by, commenter=by if commenter is None else commenter, at=at)
    return dict(dict(stage=6, owner="owner-a", gh_state=dict(head_sha=HEAD), read_record=rec), **kw)


def rep(by, verdict, **kw):
    return c.report(row(by, verdict, **kw), now=1000)


class Report(unittest.TestCase):
    def test_a_relay_signed_approve_does_not_count_and_says_why(self):
        for by in RELAY + BOT:
            for com in (by, "Reader"):
                _, _, counts, why = rep(by, "APPROVE", commenter=com)
                self.assertFalse(counts, by)
                self.assertEqual(why, "read_record by %s (a relay login) does not count" % by)

    def test_a_non_plain_approve_does_not_count(self):
        for by in NONPLAIN:
            self.assertFalse(rep(by, "APPROVE")[2], by)

    def test_a_changes_by_a_relay_bot_or_non_plain_name_is_reported_as_blocking(self):
        for by in RELAY + BOT + NONPLAIN:
            _, _, counts, why = rep(by, "CHANGES")
            self.assertTrue(counts, by)
            self.assertIn("CHANGES", why)

    def test_a_blocking_changes_still_follows_head_time_and_order(self):
        self.assertFalse(c.report(row("dume", "CHANGES", at=5000), now=1000)[2])      # a future time
        self.assertFalse(c.report(row("dume", "CHANGES"), now=1000, others=[(200, "APPROVE")])[2])      # a newer read decides
        self.assertTrue(c.report(row("dume", "CHANGES", at=300), now=1000, others=[(200, "APPROVE")])[2])
        r = row("dume", "CHANGES")
        r["gh_state"]["head_sha"] = "b" * 40
        self.assertFalse(c.report(r, now=1000)[2])

    def test_a_person_still_counts_and_a_relay_account_relaying_a_person_is_not_a_record_rule(self):
        self.assertTrue(rep("Reader", "APPROVE")[2])
        self.assertTrue(rep("Reader", "CHANGES")[2])
        self.assertFalse(rep("Reader", "APPROVE", commenter="Other")[2])      # unchanged: by and commenter must be equal
        self.assertFalse(rep("owner-a", "APPROVE")[2])

    def test_the_tool_and_the_gate_agree_on_the_signer_kind(self):
        for by in RELAY + BOT + NONPLAIN + ("Reader",):
            self.assertEqual(lg._bad_name(by), c.read_record.signer_kind(by), by)


if __name__ == "__main__":
    unittest.main()
