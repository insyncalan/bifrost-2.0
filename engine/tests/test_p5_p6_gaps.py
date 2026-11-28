"""Gaps a checker found in P5-06, P6-03 and P6-04: the second stop of a ticket goes to Backlog (state 0) and a stop at hour 6 behaves as at 4; the checks a QA entry
started are ordered together and only after the entry; the read is required for a declared L ticket and for a declared risk on an S ticket. The fixtures are the
ones of test_p5_build and test_p6_checks (a scratch repository and a scratch ledger); nothing reads GitHub."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE / "tests"))
import test_p5_build as p5                                     # noqa: E402
import test_p6_checks as p6                                    # noqa: E402

A = "a" * 40


class SecondStop(unittest.TestCase):
    """P5-06: first stop back to 1, second stop to 0, at hour 4 or later."""
    setUp, put, run_sweep = p5.Progress.setUp, p5.Progress.put, p5.Progress.run_sweep

    def decide(self, body, state="2"):
        from bifrost import decider
        return decider.decide({"state": state, "work": "active", "done_check_failed": False}, p5.engine_event(body))

    def stops(self, out):
        return [e["event"] for e in out if e["event"]["kind"] == "BUILD_STOPPED"]

    def test_a_second_stop_of_the_ticket_goes_to_0_through_the_sweep_and_the_decider(self):
        self.put("BUILD_STOPPED", p5.T0 - 5, 2, stop="first")                                    # an earlier build of this ticket was stopped
        self.run_sweep(0)
        self.run_sweep(2)
        stop = self.stops(self.run_sweep(4))
        self.assertEqual([b["stop"] for b in stop], ["second"])
        got = self.decide(stop[0])
        self.assertEqual((got["ok"], got["state"]["state"]), (True, "0"))

    def test_the_first_stop_goes_to_1_and_the_same_event_of_a_second_stop_to_0(self):
        self.run_sweep(0)
        self.run_sweep(2)
        first = self.stops(self.run_sweep(4))[0]
        self.assertEqual((first["stop"], self.decide(first)["state"]["state"]), ("first", "1"))
        self.assertEqual(self.decide(dict(first, stop="second"))["state"]["state"], "0")         # the same facts, only the stop named second
        self.assertEqual(self.decide(dict(first, stop="hard_8h"))["state"]["state"], "1")

    def test_a_second_BUILD_STOPPED_for_the_same_ticket_moves_a_ticket_back_in_2_to_0(self):
        """The engine alone: the ticket is sent to 1 by the first stop, built again, stopped again."""
        first = {"kind": "BUILD_STOPPED", "stop": "first", "ticket": "1712"}
        back = self.decide(first)
        self.assertEqual(back["state"]["state"], "1")
        again = self.decide({"kind": "BUILD_ENTRY_CHECKED", "result": "pass"}, state="1")
        self.assertEqual(again["state"]["state"], "2")
        self.assertEqual(self.decide(dict(first, stop="second"), state=again["state"]["state"])["state"]["state"], "0")

    def test_a_stop_at_hour_6_behaves_as_at_4_and_a_second_one_goes_to_0(self):
        self.run_sweep(0)
        self.run_sweep(2)
        out = self.run_sweep(6)                                                                   # no measure at 4: the next rung that is due is 6
        stop = self.stops(out)
        self.assertEqual(len(stop), 1, [e["event"]["kind"] for e in out])
        body = stop[0]
        self.assertEqual((body["stop"], body["branch"], body["head"], body["delete_branch"]), ("first", "row-1712", self.base, True))
        self.assertTrue(Path(body["bundle"]).is_file(), body)
        self.assertEqual(self.decide(body)["state"]["state"], "1")
        self.assertEqual(self.decide(dict(body, stop="second"))["state"]["state"], "0")


class Orders(unittest.TestCase):
    """P6-03: the starts of one entry are independent, and written only after the entry."""
    setUp, at, file, put, run_qa, take_in, entered = (p6.Checks.setUp, p6.Checks.at, p6.Checks.file, p6.Checks.put, p6.Checks.run_qa, p6.Checks.take_in,
                                                       p6.Checks.entered)
    kinds = p6.Checks.kinds

    def files(self):
        return sorted(str(p.relative_to(self.at("orders"))) for p in Path(self.at("orders")).rglob("*.json"))

    def test_the_orders_of_all_the_blocking_checks_are_written_in_the_same_run_with_the_same_time(self):
        self.entered()
        code, said = self.run_qa("starts", "--orders", self.at("orders"))
        self.assertEqual(code, 0, said)
        want = [c for c in p6.BLOCKING if c in self.qa.load()["ordered"]]
        self.assertEqual(sorted(o["check"] for o in said), sorted(want))
        self.assertEqual(len({o["ordered_at"] for o in said}), 1, said)                          # one tick, one time: none waited for another

    def test_one_check_that_failed_or_came_late_does_not_hold_back_the_start_of_the_others(self):
        self.entered()
        self.put("QA_CHECK_RESULT", check="test_honesty", head=self.head, result="fail", run_id=1, finished_at=self.now)
        code, said = self.run_qa("starts", "--orders", self.at("orders"))
        self.assertEqual(code, 0, said)
        name = "1712-%s.json" % self.head
        self.assertEqual(self.files(), ["by_eye/" + name, "read/" + name, "scope/" + name])        # the failed one is not ordered again; the others are, in the same run
        self.assertEqual({o["check"] for o in said}, {"by_eye", "read", "scope"})
        self.put("QA_CHECK_RESULT", check="scope", head=self.head, result="pass", run_id=1, finished_at=self.now)        # a late line of one check
        self.assertEqual(self.run_qa("starts", "--orders", self.at("orders")), (0, []))
        self.assertEqual(len(self.files()), 3)

    def test_the_orders_come_only_after_the_entry_event_and_none_before(self):
        self.assertEqual(self.run_qa("starts", "--orders", self.at("orders")), (0, []))          # a ledger with no entry: nothing ordered
        self.assertEqual(self.files(), [])
        self.assertNotIn("QA_CHECK_STARTED", self.kinds())
        self.entered()
        self.assertEqual(self.kinds().count("QA_CHECK_STARTED"), 6)                               # the four ordered checks, CI and the Mac run, all from the entry
        self.assertEqual(self.files(), [])                                                        # taking the entry in orders nothing: the starts command does
        self.assertEqual(len(self.run_qa("starts", "--orders", self.at("orders"))[1]), 4)

    def test_the_tick_writes_no_order_before_the_entry_fact_and_all_of_them_in_the_tick_that_takes_it(self):
        Path(self.at("facts", "qa-entry")).mkdir(parents=True)

        def tick():
            self.now += 60
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                code = self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", self.at("bundles"), "--facts", self.at("facts"),
                                       "--orders", self.at("orders")])
            return code, json.loads(out.getvalue())
        self.assertEqual(tick()[0], 0)
        self.assertEqual(self.files(), [])
        self.file("facts/qa-entry/1712.json", self.entry_facts)
        self.assertEqual(tick()[0], 0)
        self.assertEqual(len(self.files()), 4)


class ReadRequired(unittest.TestCase):
    """P6-04: the read is required for a declared L ticket and for a declared risk other than none on an S ticket."""
    def setUp(self):
        from bifrost import qa
        self.qa = qa

    def entry(self, size, risk):
        return self.qa.entry("1712", {"size": size, "risk": risk}, self.qa.computed(10, ["src/calc.py"]), head=A, ts=p6.T0)

    def test_a_declared_l_ticket_needs_the_read(self):
        got = self.entry("L", "none")
        self.assertEqual((got["size"], got["raised"], got["required"]["read"], got["required"]["by_eye"]), ("L", False, True, False))
        self.assertIn("read", [e["event"]["check"] for e in got["envelopes"]])

    def test_a_declared_risk_other_than_none_on_an_s_ticket_needs_the_read(self):
        risks = [r for r in self.qa.load()["risks"] if r != "none"]
        self.assertTrue(risks)
        for risk in risks:
            with self.subTest(risk):
                got = self.entry("S", risk)
                self.assertEqual((got["size"], got["raised"], got["required"]["read"]), ("S", False, True))
                self.assertIn("read", [e["event"]["check"] for e in got["envelopes"]])
                self.assertEqual(got["required"]["by_eye"], risk == "visible UI")
        self.assertFalse(self.entry("S", "none")["required"]["read"])                             # the contrast: S with no risk has no read

    def test_a_declared_m_ticket_with_no_risk_needs_the_read_but_not_by_eye(self):
        got = self.entry("M", "none")
        self.assertEqual((got["size"], got["raised"], got["required"]["read"], got["required"]["by_eye"]), ("M", False, True, False))
        self.assertIn("read", [e["event"]["check"] for e in got["envelopes"]])


if __name__ == "__main__":
    unittest.main()
