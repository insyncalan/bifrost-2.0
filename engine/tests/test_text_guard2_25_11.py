"""25-11 13:54, the Head (M21122 (2)): the same rule as M21090 (text with a letter or a digit in it) for RESUME's, HOLD's and UNPIN's reason, PIN's by and SET_WAITING_ON's set_by. READING: where a reason or a name may be left out (a RESUME of a HOLD, a HOLD, an UNPIN, a PIN without `by`), it may still be left out (null is left out);
where it is given it says something; a RESUME of a SET_HOLD needs one (RR:126). At the door; an accepted old event folds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import L  # noqa: E402
from xhelpers import XE, XT  # noqa: E402

ODD = ({}, [], 0, 5, True, False, ["x"], "", " ", "...", "​", "()", "ㅤ")
WORDS = ("r", "5", "Ж", "because: 1")
T = 4_000_000_000
PIN = {"kind": "PIN", "reason": "r", "expires": T}
WAIT = {"kind": "SET_WAITING_ON", "target": "#1", "since": 5, "set_by": "wanda"}


def held(kind):
    t = XT(4)
    t.do("Head", {"kind": "SET_HOLD", "why": "w", "release_condition": "c"} if kind == "SET_HOLD" else {"kind": "HOLD", "reason": "r"})
    return t


def pinned():
    t = XT(4)
    t.do("Head", dict(PIN))
    return t


CASES = ((lambda: held("SET_HOLD"), {"kind": "RESUME"}, "reason", False), (lambda: held("HOLD"), {"kind": "RESUME"}, "reason", True), (lambda: XT(4), {"kind": "HOLD"}, "reason", True),
         (pinned, {"kind": "UNPIN"}, "reason", True), (lambda: XT(4), PIN, "by", True), (lambda: XT(4), WAIT, "set_by", False))


class Words(unittest.TestCase):
    def test_what_says_nothing_is_refused_and_moves_nothing(self):
        for make, ev, field, _ in CASES:
            for value in ODD:
                t = make()
                self.assertIn(f"{field} must be text", t.refused("Head", dict(ev, **{field: value})) or "ACCEPTED", (ev["kind"], value))

    def test_words_are_taken(self):
        for make, ev, field, _ in CASES:
            for value in WORDS:
                self.assertIsNone(make().refused("Head", dict(ev, **{field: value})), (ev["kind"], value))

    def test_left_out(self):
        for make, ev, field, may in CASES:
            for over in ({}, {field: None}):
                e = {k: v for k, v in ev.items() if k != field} | over
                self.assertEqual(make().refused("Head", e) is None, may, (ev["kind"], field, over))

    def test_an_old_event_folds(self):
        for make, ev, field, _ in CASES:
            for value in ({}, 0, "", "..."):
                if ev["kind"] == "HOLD" and value == {}:
                    value = 5                                                                          # (what an old HOLD could hold: test_fuzz2)
                t = make()
                XE.decide(t._st, "Head", dict(ev, **{field: value}), t.ts + 60, fold=True)

    def test_live_and_rebuilt_guard2(self):
        t = L(4)
        for ev in ({"kind": "SET_HOLD", "why": "w", "release_condition": "c"}, {"kind": "RESUME", "reason": "done"}, PIN, {"kind": "UNPIN"}, WAIT):
            self.assertIsNone(t.do("Head", dict(ev)), ev)
        self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
