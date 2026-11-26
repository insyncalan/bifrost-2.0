"""25-11 09:17, ruling h (M20417, PROVISIONAL; nearest to M20044 (2) 'map', FINAL); released by ALAN 10:28: POINT_MAP_CHANGED refused on a closed row lands at the reopening, as a new MAP_DRAFTED does."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_f18_25_11 import CLOSE, L, OBS  # noqa: E402
from xhelpers import H1  # noqa: E402

EV = {"kind": "POINT_MAP_CHANGED"}
KEEP = ("stage", "map", "ci_scan", "checks", "pt_ok", "read", "merge_state", "loops", "flags", "blocked_by", "merged", "late_alarm")


class Lands(unittest.TestCase):
    def test_it_lands_as_on_the_open_row(self):
        for step, opened in ((4, "REOPEN"), (5, "REOPEN"), (6, "REOPEN"), (7, "REOPEN"), (8, "REOPEN"), (8, "look")):
            t, u = L(step), L(step)
            t.do("Head", dict(CLOSE)) if opened == "REOPEN" else t.do("CI", OBS(t, "closed"))
            self.assertIn("closed", t.do("FDE", dict(EV)) or "")
            u.do("FDE", dict(EV))
            t.do("Head", {"kind": "REOPEN"}) if opened == "REOPEN" else t.do("CI", OBS(t, "open"))
            a, b = ({k: x.s.get(k) for k in KEEP} for x in (t, u))
            for x in (a, b):
                x["flags"].pop("paused_total", None)
            if step == 8:                                                                              # (Q1: the reopening takes the tag check)
                self.assertEqual((a.pop("blocked_by"), b.pop("blocked_by")), ("label withheld: the tag check has not passed", None))
            if opened == "look":
                a["blocked_by"] = b["blocked_by"] = None
                a.pop("blocked_by"), b.pop("blocked_by")
                a["flags"], b["flags"] = {}, {}
            self.assertEqual(a, b, (step, opened))
            self.assertEqual(t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "n" * 40}) is None, False)
            self.assertTrue(t.rebuilt_equal())


if __name__ == "__main__":
    unittest.main()
