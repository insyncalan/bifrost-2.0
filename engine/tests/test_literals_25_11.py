"""Lang's item 16 (25-11): no test pinned the NAMES of the required checks (the tests read them from the files under test), nor the size bands. Every value here is written by hand from its ruling:
required checks: Wanda 24-11 (gates draft); size: under 400 normal, 400 to 800 with a reason, over 800 split (RULES 4); hours 2/5/6, 0/2/4, (M18050 and 20:39), 4/8/12 (Alan's D4; R10a 25-11 12:47); stall 2 h at stage 2 only (25-11 00:35)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import rulesets, scheduler  # noqa: E402
from xhelpers import H1, POINTS, XE, XT  # noqa: E402

FIVE = ["Tests passed", "bifrost-point-map", "bifrost-closes-guard", "bifrost-test-exists", "nocards"]


class Values(unittest.TestCase):
    def test_the_five_required_checks_and_scan_by_name(self):
        self.assertEqual(sorted(rulesets.load_all()["PT_MAP_CI"]["required_checks"]), sorted(FIVE))
        self.assertEqual(sorted(XE.config["required_checks"]), sorted(FIVE))
        self.assertEqual(XE.config["required_at_merge"], ["Scan"])                  # LIMIT: from core.mjs, no gate file names it yet

    def test_each_of_the_five_alone_holds_a_row_at_3(self):
        for missing in FIVE:
            t = XT(3)
            t.green(H1, [n for n in FIVE if n != missing])
            self.assertEqual((t.stage, t.s["blocked_by"]), (3, f"{missing} is missing"))
            t.green(H1, [missing])
            self.assertEqual(t.stage, 4)

    def test_the_size_band_at_its_edges(self):
        for size, reason, stage in ((399, False, 4), (400, False, 3), (400, True, 4), (800, True, 4), (801, True, 3), (801, False, 3)):
            t = XT().reach(3, size=size)
            if reason:
                t.do("Head", {"kind": "SIZE_REASON", "reason": "one logical change"})
            t.green(H1, FIVE)
            self.assertEqual(t.stage, stage, (size, reason, t.s["blocked_by"]))

    def test_the_ruled_hours(self):
        self.assertEqual(scheduler.file_stage_hours(), {2: [2, 5, 6], 3: [0, 2, 4], 6: [4, 8, 12]})
        self.assertEqual(scheduler.file_stall_after(), {2: 2})


if __name__ == "__main__":
    unittest.main()
