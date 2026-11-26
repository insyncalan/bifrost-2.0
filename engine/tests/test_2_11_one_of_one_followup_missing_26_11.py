"""Pin (Romanoff 26-11 12:07, relayed by Wanda 12:16 WO-M23385): core.mjs:892-893 and :918 stay y > 1; a 1-of-1 is whole, no follow-up is required,
so PART_FOLLOWUP_MISSING on a 1-of-1 sets no follow_up_missing and holds no merge (ledger.py _follow_up_p0 y >= 1 only checks a follow-up a 1-of-1 names)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, XT  # noqa: E402


class OneOfOneIsWhole(unittest.TestCase):
    def missing(self, t):
        t.do("CI", {"kind": "PART_FOLLOWUP_MISSING"})
        return t

    def test_a_1_of_1_naming_a_follow_up_gets_no_follow_up_missing(self):
        t = self.missing(XT().reach(6, parts=(1, 1)))                  # reach names follow_up_id 'T-next' (xhelpers.py:66)
        self.assertEqual((t.s["parts"]["x"], t.s["parts"]["y"], t.s["parts"].get("follow_up_id")), (1, 1, "T-next"))
        self.assertNotIn("follow_up_missing", t.s["parts"])
        self.assertEqual(t.s["last_void"]["event"], "PART_FOLLOWUP_MISSING")
        self.assertEqual(t.stage, 5)

    def test_a_1_of_1_follow_up_id_with_no_letter_or_digit_is_accepted_at_the_door(self):     # Romanoff PM ruling 26-11 12:29 (via Wanda WO-M23400): keep y > 1 at core.mjs:893
        for fid in ("--", "  ", "\u200b"):
            with self.subTest(repr(fid)):
                t = XT().reach(4)
                r = t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1, "follow_up_id": fid})
                self.assertFalse(isinstance(r, str) and "follow-up ticket id" in r, r)
                self.assertEqual((t.s["parts"]["y"], t.s["parts"].get("follow_up_id")), (1, fid))

    def test_control_a_1_of_2_with_such_an_id_is_refused(self):
        t = XT().reach(4)
        with self.assertRaises(Exception) as cm:
            t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 2, "follow_up_id": "--"})
        self.assertEqual(str(cm.exception), "a partial ticket needs a follow-up ticket id")

    def test_control_a_1_of_2_gets_it(self):                            # the same event on x of y > 1 does set it (so the pin is not vacuous)
        t = self.missing(XT().reach(6, parts=(1, 2)))
        self.assertIn("follow_up_missing", t.s["parts"])


if __name__ == "__main__":
    unittest.main()
