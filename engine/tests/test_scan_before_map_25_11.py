"""25-11 05:19, the Head (M19772, PROVISIONAL): a CI scan given while the row had NO point map does not count for a later map: a fresh scan is owed. Found by Lang's hostile pack A at 3000 streams ('old map').
LIMIT: only the scan; the checks given before a map count as before (no ruling). A scan that came before its head (another head) is dropped with it when the first map is drafted."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from xhelpers import H1, H2, POINTS, REQ, XT  # noqa: E402

MAP = {"kind": "MAP_DRAFTED", "points": {p: "Covered" for p in POINTS}}
SCAN = {"kind": "CI_SCAN_GREEN", "head": H1}


def rest(t, head=H1):
    for by, ev in [("CI", {"kind": "CHECK_GREEN", "name": n, "head": head}) for n in (*REQ, "Scan")] + [("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "r9", "points": list(POINTS)}), ("CI", {"kind": "MERGE_STATE", "state": "clean"})]:
        t.refused(by, ev)


def merged(t, head=H1):
    return t.refused("Head", {"kind": "MERGED", "head": head, "merge_sha": "m" * 40}) is None


def opened():
    t = XT(2)
    t.do("CI", {"kind": "PR_OPENED", "pr": 5, "head": H1, "size": 9})
    return t


class ScanBeforeMap(unittest.TestCase):
    def test_a_scan_before_the_first_map_is_owed_again(self):
        t = opened()
        t.do("CI", dict(SCAN))
        t.do("FDE", dict(MAP))
        self.assertEqual((t.stage, t.s["ci_scan"]), (2, None))
        rest(t)
        self.assertFalse(merged(t))
        t.do("CI", dict(SCAN))
        rest(t)
        self.assertTrue(merged(t))

    def test_a_scan_after_the_map_counts_and_the_same_map_again_keeps_it(self):
        t = opened()
        t.do("FDE", dict(MAP))
        t.do("CI", dict(SCAN))
        t.do("FDE", dict(MAP))
        self.assertEqual(t.s["ci_scan"]["head"], H1)
        rest(t)
        self.assertTrue(merged(t))

    def test_after_a_scope_change_the_next_map_is_a_first_map(self):
        t = XT(6)
        t.do("Head", {"kind": "SCOPE_CHANGE"})
        h = t.s["body_hash"]
        for by, ev in (("FDE", {"kind": "REVIEW_APPROVE", "hash": h, "actor": "fde-2", "lint_ok": True}), ("Product Manager", {"kind": "READY_SIGNED", "hash": h}), ("CI", dict(SCAN)), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-9", "points_hash": h}), ("FDE", dict(MAP))):
            t.do(by, ev)
        rest(t)
        self.assertFalse(merged(t))

    def test_the_checks_given_before_the_map_still_count(self):
        t = opened()
        t.green(H1, [*REQ, "Scan"])
        t.do("FDE", dict(MAP))
        t.do("CI", dict(SCAN))
        self.assertEqual(t.stage, 4)

    def test_a_new_head_scan_kept_for_a_coming_head_goes_with_the_first_map(self):
        t = opened()
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": H2})
        t.do("FDE", dict(MAP))
        t.do("CI", {"kind": "NEW_COMMIT", "head": H2, "size": 9})
        self.assertIsNone(t.s["ci_scan"])


if __name__ == "__main__":
    unittest.main()
