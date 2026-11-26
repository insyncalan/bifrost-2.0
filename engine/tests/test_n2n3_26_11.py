"""Lang W1 item 4 (26-11), N2 and N3, copied from s72 tests/test_alan_1431_25_11.py (classes OneCaseRule :146-185 and NamesOfEveryObject :188-205, unchanged),
whose header reads: N2: one case rule: a whole head takes back a red told of it by its first letters, or whole, in other letters (a green told in capitals is no proof,
as before). N3: a head is never looked up among the names every object has. N6 is not here: no ruling found (break note 25-11 22:34 item 6: "LIMITs to list: N6")."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from test_repairs_r_25_11 import H3, push  # noqa: E402
from xhelpers import H2, REQ, XT  # noqa: E402


class OneCaseRule(unittest.TestCase):
    def red(self, t, head, name=REQ[0]):
        self.assertIsNone(t.refused("CI", {"kind": "CHECK_RED", "name": name, "head": head, "cause": "x"}))

    def green(self, t, head, name=REQ[0]):
        self.assertIsNone(t.refused("CI", {"kind": "CHECK_GREEN", "name": name, "head": head}))

    def test_a_whole_green_takes_back_a_red_told_in_capitals(self):
        for said in (H2[:8].upper(), H2.upper(), H2[:8], H2[:9].upper()[:4] + H2[4:9]):
            t = XT(6)
            self.red(t, said)
            self.green(t, H2)
            push(t)
            self.assertEqual((t.stage, t.s["blocked_by"]), (4, "scan and checks missing on the new head: ci_scan, Tests passed, bifrost-point-map, bifrost-closes-guard, bifrost-test-exists, nocards"), said)      # moved with 6.8 (Wanda 26-11 11:58, the hold names each missing piece): was "scan and checks missing on the new head"

    def test_a_red_in_capitals_counts_and_stays_without_it(self):
        for said in (H2[:8].upper(), H2.upper()):
            for after in (None, H2.upper(), H2[:8], H2[:8].upper(), H3):
                t = XT(6)
                self.red(t, said)
                if after:
                    self.green(t, after)
                push(t)
                self.assertNotEqual(t.stage, 4, (said, after))

    def test_a_green_in_capitals_takes_back_nothing(self):
        for said in (H2, H2[:8]):
            t = XT(6)
            self.red(t, said)
            self.green(t, H2.upper())
            push(t)
            self.assertNotEqual(t.stage, 4, said)

    def test_a_later_red_whole_in_capitals_counts(self):
        t = XT(6)
        self.red(t, H2[:8])
        self.green(t, H2)
        self.red(t, H2.upper())
        push(t)
        self.assertNotEqual(t.stage, 4)


class NamesOfEveryObject(unittest.TestCase):
    def test_a_head_called_like_one(self):
        for head in ("constructor", "toString", "__proto__", "hasOwnProperty", "valueOf"):
            for kind in ("CHECK_GREEN", "CHECK_RED"):
                t = XT(4)
                t.refused("CI", {"kind": kind, "name": REQ[0], "head": H2, "cause": "x"})
                u = XT(4)
                u.refused("CI", {"kind": kind, "name": REQ[0], "head": H2, "cause": "x"})
                push(t, head)
                push(u, "plain-head-x")
                self.assertEqual((t.stage, t.s["blocked_by"]), (u.stage, u.s["blocked_by"]), (head, kind))

    def test_told_of_it_and_then_pushed(self):
        for head in ("constructor", "toString"):
            t = XT(4)
            t.refused("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": head, "cause": "x"})
            push(t, head)
            self.assertIn("red", t.s["blocked_by"], head)


class OwnKeysWritten(unittest.TestCase):
    """New (26-11, not in s72): a red told of a head called like a name every object has, then that head pushed, counts as the red it was, and the store rebuilds to the same row."""
    def test_told_of_it_and_then_pushed_every_name(self):
        for head in ("__proto__", "constructor", "toString", "hasOwnProperty", "valueOf"):
            t = XT(4)
            t.refused("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": head, "cause": "x"})
            push(t, head)
            self.assertEqual((t.stage, t.s["blocked_by"]), (2, "required check red: " + REQ[0]), head)
            u = L(4)
            self.assertIsNone(u.do("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": head, "cause": "x"}), head)
            self.assertIsNone(u.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 9}), head)
            self.assertEqual((u.s["stage"], u.s["blocked_by"]), (2, "required check red: " + REQ[0]), head)
            self.assertTrue(u.rebuilt_equal(), head)


    def test_told_by_its_first_letters_and_kept_for_when_it_comes_back(self):
        for short, head in (("__proto", "__proto__"), ("constru", "constructor")):
            t = XT(4)
            t.refused("CI", {"kind": "CHECK_RED", "name": REQ[0], "head": short, "cause": "x"})
            push(t, head)
            self.assertEqual((t.stage, t.s["blocked_by"]), (2, "required check red: " + REQ[0]), head)
            self.assertEqual(t.s["early_checks"][REQ[0]], {head: {"head": head, "result": "red", "cause": "x", "counted": True}}, head)


if __name__ == "__main__":
    unittest.main()
