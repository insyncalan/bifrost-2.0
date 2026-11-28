"""25-11 04:53, from the audit of every CHECKLIST tick (j-ticks): 87 one bad row never stops an import; 93 /api/partial lists
no merged row (gates-5-8:90) and /api/stuck no closed one. 260(a) (an early red told of the OLD text) was built in 0083983 and put back: without it a head whose only result is red merges; to be ruled. LIMIT: the other STILL WRONG ticks are with other builders, with the Human, or listed as findings."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi  # noqa: E402
from xhelpers import H1, H2, POINTS, REQ, XE, XT  # noqa: E402


def stored(t):
    con = db.migrate(db.connect())
    for n, (by, ev, ts) in enumerate(t.log):
        assert ledger.submit(con, {"ticket": "T", "event": ev, "signed_by": by, "order_ref": f"o{n}", "ts": ts}, XE)["status"] == "accepted"
    return con


class Lists(unittest.TestCase):
    def test_a_merged_row_is_not_partial(self):
        t = XT(6, parts=(1, 2))
        t.do("Head", {"kind": "MERGED", "head": H1, "merge_sha": "m" * 40})
        self.assertEqual(len(readapi.partial(stored(t))), 1)
        for _ in range(2):                                                                             # (a dropped part is named twice: ruling g, 25-11 09:17)
            t.do("FDE", {"kind": "PARTS_SET", "x": 1, "y": 1})
        self.assertEqual((t.stage, readapi.partial(stored(t))), (6, []))

    def test_a_closed_row_is_not_stuck(self):
        t = XT(4)
        t.do("Scheduler", {"kind": "STUCK_ALERT", "level": "alert", "stage": 4})
        self.assertEqual(len(readapi.stuck(stored(t))), 1)
        t.do("Head", {"kind": "CLOSE", "close_kind": "withdrawn", "ref": "r", "reason": "r"})
        self.assertEqual(readapi.stuck(stored(t)), [])


if __name__ == "__main__":
    unittest.main()
