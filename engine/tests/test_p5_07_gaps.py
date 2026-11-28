"""P5-07 gap tests: the 8 hour hard stop. The row's two tests check that the stop at hour 8 is named "hard_8h" in the rules file and that a moving build is
stopped at 8. They leave open: the whole set of envelopes of the hour-8 sweep (order, result, escalation text), that the stop does not need a number
(a measure that is missing), that a build already stopped before hour 8 gets no second stop at 8, the name when the ticket was stopped earlier, the
hours either side of 8, what a re-run of the same sweep adds, and that a missed hour 8 is not made up late. Real rules file, no clock waits."""
import json
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_p3_sweep import Case, T0, H  # noqa: E402


class HardStopAtEight(Case):
    def moving_build(self, upto):
        """A build whose number rises at every measure up to hour `upto` (exclusive); the sweeps up to it are run and written."""
        self.build()
        self.run_sweep(0)
        n = 0
        for hour in (2, 4, 6):
            if hour < upto:
                n += 1
                self.measures[("1800", "build_progress")]["tests_passing"] = n
                self.run_sweep(hour)
        return n

    def stop_events(self, out):
        return [e for e in out if e["event"]["kind"] == "BUILD_STOPPED"]

    def test_hour_8_makes_exactly_tick_measure_stop_escalation_in_that_order(self):
        n = self.moving_build(8)
        self.measures[("1800", "build_progress")]["tests_passing"] = n + 1
        out = self.run_sweep(8)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_STOPPED", "ESCALATED"])
        tick, measured, stop, esc = out
        self.assertEqual((tick["event"]["act"], tick["event"]["verify"], tick["event"]["hour"]), ("hard_stop", "never", 8))
        self.assertEqual([e.get("result") for e in out], ["fail", "fail", "fail", None])
        self.assertEqual({e["ts"] for e in out}, {T0 + 8 * H})
        self.assertEqual(stop["event"]["stop"], "hard_8h")
        self.assertEqual(stop["event"]["hour"], 8)
        self.assertEqual(stop["source_id"], f"1800:2:{T0}:8:BUILD_STOPPED:end")
        self.assertEqual(measured["event"]["measures"]["tests_passing"], n + 1)

    def test_the_escalation_goes_to_jarvis_and_wanda_with_the_text_never_failed(self):
        self.moving_build(8)
        esc = [e for e in self.run_sweep(8) if e["event"]["kind"] == "ESCALATED"]
        self.assertEqual(len(esc), 1)
        self.assertEqual(esc[0]["event"]["to"], ["Jarvis", "Wanda"])
        self.assertEqual(esc[0]["event"]["why"], "stage 2, hour 8: never failed")
        self.assertEqual(esc[0]["source_id"], f"1800:2:{T0}:8:ESCALATED")

    def test_the_stop_needs_no_number_a_missing_measure_still_stops_at_8(self):
        self.moving_build(8)
        self.measures.pop(("1800", "build_progress"))                               # the measuring script gave nothing
        out = self.run_sweep(8)
        stop = self.stop_events(out)
        self.assertEqual([e["event"]["stop"] for e in stop], ["hard_8h"])
        self.assertEqual([e.get("result") for e in out if e["event"]["kind"] == "BUILD_PROGRESS_MEASURED"], ["not checked"])
        self.assertEqual(stop[0]["result"], "fail")

    def test_no_stop_at_hour_7_when_moving(self):
        self.moving_build(8)
        self.assertEqual(self.stop_events(self.run_sweep(7)), [])

    def test_a_build_stopped_at_hour_4_for_no_movement_gets_no_stop_at_8(self):
        self.build()
        self.run_sweep(0)
        self.run_sweep(2)
        first = self.stop_events(self.run_sweep(4))
        self.assertEqual([e["event"]["stop"] for e in first], ["first"])
        out = self.run_sweep(8)
        self.assertEqual(self.stop_events(out), [])
        self.assertEqual([e["event"]["kind"] for e in out if e["event"]["kind"] in ("ESCALATED", "BUILD_STOPPED", "BUILD_PROGRESS_MEASURED")], [])

    def test_a_ticket_stopped_before_has_its_hour_8_stop_named_second_not_hard_8h(self):
        self.put("1800", "BUILD_STOPPED", T0 - 5, 2, stop="first")
        self.build("1801")                                                         # a second ticket with no earlier stop, for the contrast
        self.put("1800", "BRANCH_CREATED", T0, 2, branch="t-1800", base="a" * 40)
        self.measures[("1800", "build_progress")] = {"branch_exists": True, "tests_passing": 0, "commits": 0, "lines_changed": 0, "last_commit_ts": T0}
        self.run_sweep(0)
        for n, hour in enumerate((2, 4), 1):
            for t in ("1800", "1801"):
                self.measures[(t, "build_progress")]["tests_passing"] = n
            out = self.run_sweep(hour)
        self.assertEqual(self.stop_events(out), [])
        for t in ("1800", "1801"):
            self.measures[(t, "build_progress")]["tests_passing"] = 3
        self.run_sweep(6)
        out = self.run_sweep(8)
        self.assertEqual([(e["ticket"], e["event"]["stop"]) for e in self.stop_events(out)], [("1800", "second"), ("1801", "hard_8h")])

    def test_the_same_sweep_run_again_adds_nothing_and_the_stop_is_not_repeated_at_9(self):
        self.moving_build(8)
        self.assertEqual(len(self.stop_events(self.run_sweep(8))), 1)
        self.assertEqual(self.run_sweep(8, write=False), [])
        later = self.run_sweep(9)
        self.assertEqual(self.kinds(later), ["HOURLY_TICK"])
        self.assertEqual(later[0]["event"], {"kind": "HOURLY_TICK", "hour": 9, "act": "waiting"})

    def test_a_missed_hour_8_is_not_stopped_late_it_is_logged_not_checked(self):
        self.build()
        self.run_sweep(0)
        out = self.run_sweep(9, write=False)                                       # no sweep ran between hour 0 and 9
        self.assertEqual(self.stop_events(out), [])
        late = [e for e in out if e["event"].get("hour") == 8]
        self.assertEqual([(e["event"]["kind"], e["event"]["act"], e["event"]["missed"], e["result"]) for e in late], [("HOURLY_TICK", "hard_stop", True, "not checked")])
        self.assertEqual([e for e in out if e["event"]["kind"] == "ESCALATED"], [])

    def test_a_missed_hour_carries_no_measure(self):
        self.build()
        self.run_sweep(0)
        out = self.run_sweep(9, write=False)                                       # no sweep ran between hour 0 and 9: the rungs at 2, 4 and 8 are missed
        missed = [e for e in out if e["event"].get("missed")]
        self.assertEqual([e["event"]["hour"] for e in missed], [2, 4, 8])
        self.assertEqual([e["event"]["gathered"] for e in missed], [None] * 3)      # a measure is of now: none was taken for a missed hour

    def test_the_same_hour_on_time_carries_the_measure(self):
        self.build()
        self.run_sweep(0)
        self.measures[("1800", "build_progress")]["tests_passing"] = 1
        out = self.run_sweep(2, write=False)
        tick = [e for e in out if e["event"]["kind"] == "HOURLY_TICK"]
        self.assertEqual(len(tick), 1)
        self.assertEqual(tick[0]["event"]["gathered"], {"branch_exists": True, "tests_passing": 1, "commits": 0, "lines_changed": 0, "last_commit_ts": T0})
        self.assertNotIn("missed", tick[0]["event"])

    def test_the_rules_file_has_one_hard_stop_at_hour_8_of_stage_2_and_no_other_hard_8h(self):
        rules = json.loads((ENGINE / "rules" / "sweep.json").read_text(encoding="utf-8"))
        hard = [r for r in rules["rungs"] if r.get("act") == "hard_stop"]
        self.assertEqual([(r["stage"], r["hour"], r["verify"]) for r in hard], [(2, 8, "never")])
        self.assertEqual(hard[0]["action"]["fail"], {"event": "BUILD_STOPPED", "stop": "hard_8h", "escalate": ["Jarvis", "Wanda"], "ends": True})
        self.assertNotIn("pass", hard[0]["action"])
        names = [r["action"]["fail"].get("stop") for r in rules["rungs"] if isinstance(r["action"].get("fail"), dict) and r["action"]["fail"].get("event") == "BUILD_STOPPED"]
        self.assertEqual(sorted(names), ["first", "first", "hard_8h"])

    def test_a_rules_file_with_another_stop_name_is_refused_with_the_row_message(self):
        import tempfile
        from test_p3_sweep import rules_copy

        def change(rules):
            for r in rules["rungs"]:
                if r["act"] == "hard_stop":
                    r["action"]["fail"]["stop"] = "hard_9h"
        with tempfile.TemporaryDirectory() as d:
            p = rules_copy(d, change)
            with self.assertRaises(ValueError) as cm:
                self.sweep.load(p)
        self.assertIn("the rules file is refused", str(cm.exception))
        self.assertIn("action fail: event (a name), escalate (roles), ends and once (true or false; ends needs an event)", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
