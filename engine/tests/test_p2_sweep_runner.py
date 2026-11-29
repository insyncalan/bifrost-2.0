"""P2 (row 1808, plan C5): the sweep runner walks every ticket not on the skip list once, applies the sweep.json rung for its stage and hour, logs "waiting" when none applies, and in shadow writes nothing."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import sweep_runner  # noqa: E402

H = 3600
SW = sweep_runner.load()


def tk(stage=2, hours_ago=0, event="BUILD_ENTRY_CHECKED", **kw):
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
        rep = sweep_runner.run({"1": tk(), "2": tk(3), "3": tk(2, 1, "QA_FAILED"), "4": tk(2, 2, closed_by_hand=True)}, NOW, got)
        self.assertEqual(sorted(rep["visits"]), ["1", "2", "3"])      # "4" is closed by hand: not visited
        self.assertEqual(len(rep["visits"]), 3)
        self.assertEqual(len(set(rep["visits"])), 3)                    # each once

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
        rep = sweep_runner.run({"1": tk(2, 3)}, NOW, got)
        self.assertEqual([(i["log"], i["rung"]) for i in rep["items"]], [("waiting", None)])      # stage 2 has rungs at hours 0, 1, 2, 4, 5 (1809 added hour 1)
        self.assertEqual(rep["writes"], [])

    def test_stage_2_hour_1_checks_the_branch_and_sends_the_lead_a_job_on_failure(self):
        """Row 1809 added the hour-1 rung (branch_exists); stage 2 now has rungs at 0, 1, 2, 4, 5."""
        self.assertEqual(sorted(r["hour"] for r in SW["rungs"] if r["stage"] == 2), [0, 1, 2, 4, 5])
        it = sweep_runner.run({"1": tk(2, 1)}, NOW, got, lambda n, t, d: False)["items"][0]
        self.assertEqual((it["hour"], it["rung"]["gather"], it["result"]), (1, "branch_exists", "fail"))
        self.assertIn({"fail": {"event": None, "escalate": [], "job": "lead"}}, it["would"])

    def test_an_unread_gather_is_not_checked_never_a_pass(self):
        rep = sweep_runner.run({"1": tk(2, 2)}, NOW, lambda n, t: None)
        self.assertEqual(rep["items"][0]["result"], "not checked")
        self.assertEqual([n["ticket"] for n in rep["not_checked"]], ["1"])
        self.assertEqual(rep["writes"], [])

    def test_changing_sweep_json_changes_behaviour(self):
        sw = copy.deepcopy(SW)
        for r in sw["rungs"]:
            if r["stage"] == 2 and r["hour"] == 2:
                r["hour"] = 3
        a = sweep_runner.run({"1": tk(2, 3)}, NOW, got, sweep=sw)
        b = sweep_runner.run({"1": tk(2, 3)}, NOW, got, sweep=SW)
        self.assertEqual(a["items"][0]["rung"]["act"], "measure")
        self.assertEqual(b["items"][0]["log"], "waiting")
        # a second variant: moving the stage 2 rung from hour 5 to hour 3 moves the would-fail with it
        sw2 = copy.deepcopy(SW)
        for r in sw2["rungs"]:
            if r["stage"] == 2 and r["hour"] == 5:
                r["hour"] = 3
        nv = lambda n, t, d: False
        self.assertEqual(sweep_runner.run({"1": tk(2, 3)}, NOW, got, nv, sweep=SW)["items"][0]["log"], "waiting")
        moved = sweep_runner.run({"1": tk(2, 3)}, NOW, got, nv, sweep=sw2)
        self.assertEqual(moved["items"][0]["result"], "fail")
        self.assertEqual(sweep_runner.run({"1": tk(2, 5)}, NOW, got, nv, sweep=sw2)["items"][0]["log"], "waiting")

    def test_a_failing_verify_gives_the_fail_entry_at_stage_2_hour_5(self):
        rep = sweep_runner.run({"1": tk(2, 5)}, NOW, got, lambda n, t, d: False)
        it = rep["items"][0]
        self.assertEqual((it["hour"], it["result"]), (5, "fail"))
        fail = {"event": "BUILD_STOPPED", "escalate": ["Jarvis", "Wanda"], "ends": True}
        self.assertIn({"fail": fail}, it["would"])
        self.assertIn({"ticket": "1", "fail": fail}, rep["writes"])
        ok = sweep_runner.run({"1": tk(2, 5)}, NOW, got, lambda n, t, d: True)["items"][0]
        self.assertEqual(ok["result"], "pass")
        self.assertFalse([w for w in ok["would"] if "fail" in w])

    def test_an_every_from_rung_applies_at_stages_0_1_and_5(self):
        for stage, ev, hours in ((0, None, (0, 1, 7)), (1, "READY_CHECK_PASSED", (0, 3)), (5, "MERGED", (1, 2, 9))):
            for h in hours:
                t = {"stage": stage, "events": [{"event": ev, "ts": NOW - h * H}] if ev else [], "entered": NOW - h * H}
                it = sweep_runner.run({"1": t}, NOW, got, lambda n, tk_, d: True)["items"][0]
                self.assertEqual((stage, it["hour"], it["log"] != "waiting"), (stage, h, True))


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


class Live(unittest.TestCase):
    def test_live_with_no_writer_is_refused(self):
        """READ 544 (Romanoff, Jarvis 03:25): live=True with no writer is an error, never a report that says shadow=False and wrote nothing (same as ready_driver.drive)."""
        with self.assertRaises(sweep_runner.DriverError):
            sweep_runner.run({"1": tk(2, 2)}, NOW, got, live=True)
        with self.assertRaises(sweep_runner.DriverError):
            sweep_runner.run({"1": tk(2, 2)}, NOW, got, writer=object(), live=True)     # no write method

    def test_a_raising_write_is_not_checked_and_the_rest_is_written(self):
        class Flaky(Rec):
            def write(self, x):
                if not self.w and not getattr(self, "tried", False):
                    self.tried = True
                    raise RuntimeError("disk")
                self.w.append(x)
        rec = Flaky()
        rep = sweep_runner.run({"1": tk(2, 2)}, NOW, got, writer=rec, live=True)
        self.assertEqual(len(rep["writes"]), 2)
        self.assertEqual(len(rec.w), 1)                                              # the second write still happened
        failed = [n for n in rep["not_checked"] if "write" in n["why"]]
        self.assertEqual(len(failed), 1)                                             # the first write is listed, not lost
        self.assertEqual(failed[0]["ticket"], "1")
        self.assertIn("disk", failed[0]["why"])


if __name__ == "__main__":
    unittest.main()
