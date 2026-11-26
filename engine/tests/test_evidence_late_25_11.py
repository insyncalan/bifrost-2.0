"""25-11 10:40, E2 (Lang, the Head M20598, M20599; PROVISIONAL; ALAN's line 32 A, FINAL: evidence recorded after the second log counts whatever its date); released by ALAN 10:45 (M20607). Evidence of a build that is RECORDED after the second log counts for the 3.12 decision
also when it is dated before the first log: the row stays. Recorded before the second log and dated before the first it does not, as before. An old row without the numbers is decided as before."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_evidence_ahead_25_11 import L, LOG, PUSH  # noqa: E402
from xhelpers import XE  # noqa: E402

DECIDED = ("BUILD_STAYS", "STAGE_RETURN")


def build(*steps, until=6):
    """("log", h) or ("push", h), in the order they are recorded; then the sweeps up to `until`."""
    t = L(2)
    for what, h in steps:
        assert t.at("CI" if what == "log" else "FDE", dict(LOG if what == "log" else PUSH), h) == "accepted", (what, h)
    t.sweep(until)
    return t


class Late(unittest.TestCase):
    def test_recorded_after_the_second_log_whatever_its_date(self):
        for h in (-5, 0.5, 1.9, 2, 3, 5):
            t = build(("log", 2), ("log", 5), ("push", h))
            self.assertEqual(t.kinds(*DECIDED), ["BUILD_STAYS"], h)
            self.assertTrue(t.s["builder"])
            self.assertTrue(t.rebuilt_equal())

    def test_the_last_one_recorded_counts(self):
        self.assertEqual(build(("push", 0.5), ("log", 2), ("log", 5), ("push", 1)).kinds(*DECIDED), ["BUILD_STAYS"])

    def test_recorded_earlier_and_dated_before_the_first_log_it_does_not(self):
        for steps in ((("push", 0.5), ("log", 2), ("log", 5)), (("log", 2), ("push", 0.5), ("log", 5)), (("log", 2), ("log", 5))):
            self.assertEqual(build(*steps).kinds(*DECIDED), ["STAGE_RETURN"], steps)

    def test_the_next_pair_is_decided_on_its_own(self):
        t = build(("log", 2), ("log", 5), ("push", 1))
        self.assertEqual(t.kinds(*DECIDED), ["BUILD_STAYS"])
        for h in (8, 11):
            self.assertEqual(t.at("CI", dict(LOG), h), "accepted")
        t.sweep(13)
        self.assertEqual(t.kinds(*DECIDED), ["BUILD_STAYS", "STAGE_RETURN"])
        self.assertTrue(t.rebuilt_equal())

    def test_evidence_of_an_earlier_stay_at_2_is_not_of_this_one(self):
        t = L(2)
        self.assertEqual(t.at("FDE", dict(PUSH), 1), "accepted")
        for by, ev, h in (("Head", {"kind": "BUILDER_RELEASED"}, 1.1), ("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"}, 1.2)):
            self.assertEqual(t.at(by, ev, h), "accepted")
        t.e = t.s["stage_since"]
        for h in (2, 5):
            t.at("CI", dict(LOG), h)
        t.sweep(6)
        self.assertEqual(t.kinds(*DECIDED), ["STAGE_RETURN"])

    def test_the_machine_asks_the_same_as_the_sweep(self):
        t = build(("log", 2), ("log", 5), ("push", 1), until=5.5)
        self.assertEqual(t.at("Scheduler", {"kind": "STAGE_RETURN", "since": t.s["stage_since"], "stage": 2}, 6), "rejected")
        self.assertEqual(t.kinds(*DECIDED), [])

    def test_a_row_stored_before_the_numbers_were_kept(self):
        import json
        t = build(("log", 2), ("log", 5), ("push", 1), until=5.5)
        st = ledger.load_state(t.con, "T")
        c = st["context"]
        c.pop("evidence_n", None)
        for x in c["build_logs"]:
            x.pop("n", None)
        t.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        t.sweep(6)
        self.assertEqual(t.kinds(*DECIDED), ["STAGE_RETURN"])
        self.assertIsNotNone(view(XE.decide(st, "FDE", dict(PUSH), int(t.e + 5.5 * 3600))))


if __name__ == "__main__":
    unittest.main()
