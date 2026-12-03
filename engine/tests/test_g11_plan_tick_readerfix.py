"""Row 2046 (G11) reader fix: plan_tick clean_dry_runs and ticket_key (tests moved here from #856)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_g11_plan_tick import Base, tool  # noqa: E402


class ReaderFixTagAndKey(Base):
    """Reader fix: a malformed plan= tag is never clean; ticket_key takes ASCII [0-9]+ only."""
    SHA_A = "a" * 64
    SHA_B = "b" * 64

    def clean_for(self, summary_a, sha):
        lines = [json.dumps({"mode": "dry", "rc": 0, "summary": summary_a, "ts": "t"})] * 3
        self.put_log(lines)
        return tool().clean_dry_runs(self.log_path(), sha)

    def test_malformed_plan_tag_is_not_clean(self):
        for summ in ("x plan=%s junk" % self.SHA_A, "x plan=%s\n" % self.SHA_A,
                     "x plan=%s" % self.SHA_A.upper(), "x plan=%s" % self.SHA_A[:-1],
                     "x plan=", "x plan=%s " % self.SHA_A):
            self.assertFalse(self.clean_for(summ, self.SHA_B), summ)
            self.assertFalse(self.clean_for(summ, self.SHA_A), summ)

    def test_good_tag_and_legacy_line_still_clean(self):
        self.assertTrue(self.clean_for("x plan=%s" % self.SHA_A, self.SHA_A))
        self.assertFalse(self.clean_for("x plan=%s" % self.SHA_A, self.SHA_B))
        self.assertTrue(self.clean_for("plan-tick dry ok", self.SHA_B))

    def test_ticket_key_ascii_digits_only(self):
        key = tool().ticket_key
        self.assertEqual(key("007"), (1, "7", "007"))
        self.assertEqual(key("0"), (0, "", "0"))
        for bad in ("\u0661\u0662", "\u00b2", "1\n", "+1", " 1", "1_0", "", "-1", "1.0"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                key(bad)




if __name__ == "__main__":
    unittest.main()
