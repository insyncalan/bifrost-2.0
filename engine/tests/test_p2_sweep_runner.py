"""P2 (row 1808, plan C5): the sweep runner walks every ticket not on the skip list once, applies the sweep.json rung for its stage and hour, logs "waiting" when none applies, and in shadow writes nothing."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import sweep_runner  # noqa: E402

H = 3600
SW = sweep_runner.load()


def tk(stage=2, hours_ago=0, event="BRANCH_CREATED", **kw):
    return {"stage": stage, "events": [{"event": event, "ts": 1000000 - hours_ago * H}], "entered": None, **kw}


NOW = 1000000


def got(name, ticket):
    return {"count": 1}


class Rec:
    def __init__(self):
        self.w = []

    def write(self, x):
        self.w.append(x)


class Walk(unittest.TestCase):
    def test_every_ticket_is_visited_once(self):
        rep = sweep_runner.run({"1": tk(), "2": tk(3), "3": tk(2, 1, "QA_FAILED")}, NOW, got)
        self.assertEqual(sorted(rep["visits"]), ["1", "2", "3"])
        self.assertEqual(len(rep["visits"]), 3)

    def test_a_skipped_ticket_gets_no_rung(self):
        for stage, ev in ((2, "BRANCH_CREATED"), (3, "BUILD_EXIT_CHECKED"), (4, "QA_PASSED"), (5, "MERGED")):
            rep = sweep_runner.run({"9": tk(stage, 2, ev, closed_by_hand=True)}, NOW, got)
            self.assertEqual((rep["visits"], rep["items"], rep["writes"]), ([], [], []))


class Rungs(unittest.TestCase):
    def test_the_rung_for_the_stage_and_hour_is_applied(self):
        rep = sweep_runner.run({"1": tk(2, 2)}, NOW, got)
        r = rep["items"][0]
        self.assertEqual((r["hour"], r["rung"]["gather"], r["rung"]["act"], r["rung"]["verify"]), (2, "build_progress", "measure", "always"))
        self.assertEqual(r["result"], "pass")
        self.assertIn({"ticket": "1", "log": "BUILD_PROGRESS_MEASURED"}, rep["writes"])

    def test_an_hour_with_no_rung_is_logged_waiting(self):
        rep = sweep_runner.run({"1": tk(2, 1)}, NOW, got)
        self.assertEqual([(i["log"], i["rung"]) for i in rep["items"]], [("waiting", None)])
        self.assertEqual(rep["writes"], [])

    def test_an_unread_gather_is_not_checked_never_a_pass(self):
        rep = sweep_runner.run({"1": tk(2, 2)}, NOW, lambda n, t: None)
        self.assertEqual(rep["items"][0]["result"], "not checked")
        self.assertEqual([n["ticket"] for n in rep["not_checked"]], ["1"])
        self.assertEqual(rep["writes"], [])

    def test_changing_sweep_json_changes_behaviour(self):
        sw = copy.deepcopy(SW)
        for r in sw["rungs"]:
            if r["stage"] == 2 and r["hour"] == 2:
                r["hour"] = 1
        a = sweep_runner.run({"1": tk(2, 1)}, NOW, got, sweep=sw)
        b = sweep_runner.run({"1": tk(2, 1)}, NOW, got, sweep=SW)
        self.assertEqual(a["items"][0]["rung"]["act"], "measure")
        self.assertEqual(b["items"][0]["log"], "waiting")
        src = Path(sweep_runner.__file__).read_text()
        self.assertNotIn('"hour": 5', src)


class Clock(unittest.TestCase):
    def test_hours_count_from_the_stage_clock_event(self):
        t = tk(2, 4)
        t["events"].append({"event": "COMMIT_PUSHED", "ts": NOW - 10})      # not a clock event: ignored
        self.assertEqual(sweep_runner.hour_of(SW, t, NOW), 4)
        t["events"].append({"event": "QA_FAILED", "ts": NOW - 2 * H})       # the later clock event restarts it
        self.assertEqual(sweep_runner.hour_of(SW, t, NOW), 2)
        self.assertIsNone(sweep_runner.hour_of(SW, {"stage": 2, "events": []}, NOW))


class Shadow(unittest.TestCase):
    def test_shadow_writes_nothing(self):
        rec = Rec()
        rep = sweep_runner.run({"1": tk(2, 2)}, NOW, got, writer=rec)
        self.assertTrue(rep["shadow"])
        self.assertEqual(rec.w, [])
        self.assertTrue(rep["writes"])                                       # what it would do is reported
        rec2 = Rec()
        sweep_runner.run({"1": tk(2, 2)}, NOW, got, writer=rec2, live=True)
        self.assertEqual(len(rec2.w), 2)                                   # the measure act and the log line
        rec3 = Rec()
        sweep_runner.run({"1": tk(2, 2)}, NOW, got, writer=rec3, live="yes")
        self.assertEqual(rec3.w, [])


if __name__ == "__main__":
    unittest.main()
