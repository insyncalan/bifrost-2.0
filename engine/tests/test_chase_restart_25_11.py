"""25-11 13:14, Jarvis, tests only. R9b (ALAN 12:47: yes; S4): the chase count starts again for ANOTHER builder after a return, and only then: not for a builder put in place (no return), not for the same one told in other letters.
The guard on stage_return.builder is dead from the log: a row at Building without a builder is an imported one, and the stop takes it to 0, where its count goes (test below); pinned on a stored row all the same."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_stop_3_12 as stop  # noqa: E402
from xhelpers import XT  # noqa: E402

chased, H = stop.TheStage2Count.chased, stop.H


def assign(t, who):
    t.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": who, "points_hash": t.s["body_hash"]})
    return t


def chase(t):
    t.ts += 2 * H
    t.do("Scheduler", {"kind": "CHASE"})
    return t


class Restart(unittest.TestCase):
    def test_another_builder_after_a_return_starts_again(self):
        t = assign(chased(None, 1), "fde-8")
        self.assertEqual((t.stage, t.s["loops"].get("2")), (2, None))

    def test_a_builder_put_in_place_later_does_not(self):
        t = chase(assign(chased(None, 1), "fde-8"))                                                    # a return is on record, of fde-9; this count is fde-8's own
        self.assertEqual((t.s["stage_return"]["builder"]["actor"], t.s["loops"]["2"]["attempts"], t.s["loops"]["2"].get("kept_for_return")), ("fde-9", {"_": 1}, None))
        assign(t, "fde-7")                                                                             # no return: put in place
        self.assertEqual((t.stage, t.s["loops"]["2"]["attempts"]), (2, {"_": 1}))
        self.assertEqual(chase(t).s["loops"]["2"]["escalated"]["to"], "Head")

    def test_the_same_builder_in_other_letters_or_with_spaces_does_not(self):
        for who in ("fde-9", "FDE-9", " fde-9 ", "Fde-9\t"):
            t = assign(chased(None, 1), who)
            self.assertEqual((t.stage, t.s["loops"]["2"]["attempts"]), (2, {"_": 1}), who)
            self.assertEqual(chase(t).s["loops"]["2"]["escalated"]["to"], "Head", who)
        for first in ("FDE-9 ",):                                                                      # and the one who was returned said in other letters
            t = chased(None, 1)
            t._st["context"]["stage_return"]["builder"]["actor"] = first
            self.assertEqual(assign(t, "fde-9").s["loops"]["2"]["attempts"], {"_": 1})

    def test_a_stored_return_with_no_builder_takes_nothing(self):
        for gone in ("builder", "stage_return"):
            t = chased(None, 1)
            c = t._st["context"]
            if gone == "builder":
                c["stage_return"]["builder"] = None
            else:
                c["stage_return"] = None
            self.assertEqual(assign(t, "fde-8").s["loops"]["2"]["attempts"], {"_": 1}, gone)

    def test_the_stop_of_a_row_without_a_builder_leaves_no_count(self):
        t = XT()
        t._st, t.log = None, []
        t.do("Head", {"kind": "CREATED", "hash": "legacy", "points": [], "author_actor": None})
        t.do("Head", {"kind": "MIGRATED", "row": 9, "legacy": {"stage": 2}, "source": {"file": "f"}})
        chase(t)
        self.assertEqual((t.stage, t.s["builder"], t.s["loops"]["2"]["attempts"]), (2, None, {"_": 1}))
        stop.log(t, 1, 2)
        stop.log(t, 2, 5)
        self.assertIsNotNone(stop.door(t))                                                              # live it is not stopped at all; in a replay a logged stop is:
        t._st = t.E.decide(t._st, "Scheduler", {"kind": "STAGE_RETURN", "reason": "r"}, t.ts, fold=True)
        self.assertEqual((t.s["stage_return"]["builder"], t.stage, t.s["loops"]), (None, 0, {}))

    def test_a_count_not_kept_for_a_return_and_no_return_on_record(self):
        t = chase(XT(2))
        self.assertEqual(json.dumps(t.s["stage_return"]), "null")
        self.assertEqual(assign(t, "fde-8").s["loops"]["2"]["attempts"], {"_": 1})


if __name__ == "__main__":
    unittest.main()
