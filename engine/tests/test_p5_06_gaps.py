"""P5-06 gaps. The row's first tests (test_no_movement_at_2_reassigns..., test_second_stop_of_a_ticket..., test_sweep_command_stops_with_the_bundle) leave open:
the engine taking a SECOND stop to Backlog (state 0; only the label "second" is asserted there), the stop at hours other than 4 (6 and 8) with their own labels,
that a build that moved is neither reassigned nor stopped, that hour 2 reassigns without stopping, and that a stopped ticket gets no more rungs."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_p5_build as P

T0, H = P.T0, P.H


class Stops(unittest.TestCase):
    def setUp(self):
        from bifrost import build, dume, sweep
        self.build, self.dume, self.sweep = build, dume, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p506-")
        self.addCleanup(self.dir.cleanup)
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        P.git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        P.git(self.repo, "add", "-A")
        P.git(self.repo, "commit", "-q", "-m", "base")
        self.base = P.git(self.repo, "rev-parse", "HEAD")
        P.git(self.repo, "branch", "row-1712")
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.seq = T0, 0
        self.gw = dume.Gateway(self.path, now=lambda: self.now)
        self.addCleanup(self.gw.close)
        self.put("TICKET_CREATED", T0 - 10, 0)
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)

    def put(self, kind, ts, stage, **body):
        self.seq += 1
        self.now = max(self.now, ts)
        got = self.gw.append({"ticket": "1712", "seq": self.seq, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "stage": stage,
                              "actor": "dume-bot", "role": "Engine", "ts": ts})
        self.assertEqual(got["status"], "accepted", got)

    def run_sweep(self, hours, passing=0):
        self.now = T0 + hours * H
        measure = self.build.progress_measure(self.repo, self.path, tests_passing=lambda ticket: passing)
        out = [self.build.carry_out(e, self.repo, os.path.join(self.dir.name, "bundles")) for e in self.sweep.sweep(self.path, self.now, measure=measure)]
        for e in out:
            self.assertEqual(self.dume.queue_out(self.path, e, self.now), "queued", e)
        self.gw.replay()
        return out

    @staticmethod
    def kinds(out):
        return [e["event"]["kind"] for e in out]

    def stops(self, out):
        return [e["event"] for e in out if e["event"]["kind"] == "BUILD_STOPPED"]

    def test_second_stop_is_taken_by_the_engine_to_backlog(self):
        from bifrost import decider
        self.put("BUILD_STOPPED", T0 - 5, 2, stop="first")
        for h in (0, 2):
            self.run_sweep(h)
        body = self.stops(self.run_sweep(4))[0]
        self.assertEqual((body["stop"], body["delete_branch"]), ("second", True))
        got = decider.decide({"state": "2", "work": "active", "done_check_failed": False}, P.engine_event(body))
        self.assertEqual(got["state"]["state"], "0")

    def test_first_stop_goes_to_one_and_not_to_zero(self):
        from bifrost import decider
        for h in (0, 2):
            self.run_sweep(h)
        body = self.stops(self.run_sweep(4))[0]
        self.assertEqual(body["stop"], "first")
        got = decider.decide({"state": "2", "work": "active", "done_check_failed": False}, P.engine_event(body))
        self.assertEqual(got["state"]["state"], "1")

    def test_hour_2_reassigns_and_does_not_stop(self):
        self.run_sweep(0)
        out = self.run_sweep(2)
        self.assertIn("BUILD_REASSIGNED", self.kinds(out))
        self.assertEqual(self.stops(out), [])

    def test_a_build_that_moved_is_not_reassigned_at_2(self):
        self.run_sweep(0)
        out = self.run_sweep(2, passing=1)
        self.assertNotIn("BUILD_REASSIGNED", self.kinds(out))
        self.assertNotIn("BUILD_STOPPED", self.kinds(out))

    def test_a_build_that_moved_at_4_is_not_stopped_but_escalated(self):
        self.run_sweep(0)
        self.run_sweep(2, passing=1)
        out = self.run_sweep(4, passing=2)
        self.assertNotIn("BUILD_STOPPED", self.kinds(out))
        esc = [e["event"] for e in out if e["event"]["kind"] == "ESCALATED"]
        self.assertEqual([e["to"] for e in esc], [["Jarvis", "Wanda"]])
        self.assertEqual(esc[0]["live"], ["Jarvis"])

    def test_no_movement_at_6_stops_with_its_bundle(self):
        self.run_sweep(0)
        self.run_sweep(2, passing=1)
        self.run_sweep(4, passing=2)
        out = self.run_sweep(6, passing=2)
        stop = self.stops(out)
        self.assertEqual(len(stop), 1, self.kinds(out))
        self.assertEqual((stop[0]["stop"], stop[0]["hour"], stop[0]["branch"], stop[0]["delete_branch"]), ("first", 6, "row-1712", True))
        self.assertTrue(os.path.isfile(stop[0]["bundle"]), stop[0])

    def test_hard_stop_at_8_is_labelled_hard_8h_even_when_the_build_moved(self):
        self.run_sweep(0)
        for h, n in ((2, 1), (4, 2), (6, 3)):
            self.run_sweep(h, passing=n)
        out = self.run_sweep(8, passing=4)
        stop = self.stops(out)
        self.assertEqual([(s["stop"], s["hour"]) for s in stop], [("hard_8h", 8)])
        self.assertTrue(os.path.isfile(stop[0]["bundle"]), stop[0])

    def test_after_the_stop_the_next_sweep_gives_no_second_stop(self):
        for h in (0, 2, 4):
            self.run_sweep(h)
        out = self.run_sweep(6)
        self.assertEqual(self.stops(out), [])
        self.assertNotIn("BUILD_REASSIGNED", self.kinds(out))

    def test_after_the_stop_at_6_the_sweep_at_8_gives_no_second_stop_and_no_escalation(self):
        self.run_sweep(0)
        self.run_sweep(2, passing=1)
        self.run_sweep(4, passing=2)
        self.assertEqual(len(self.stops(self.run_sweep(6, passing=2))), 1)
        out = self.run_sweep(8, passing=2)
        self.assertEqual(self.stops(out), [], self.kinds(out))
        self.assertNotIn("ESCALATED", self.kinds(out))

    def test_after_the_hard_stop_at_8_the_sweep_at_10_gives_no_stop(self):
        self.run_sweep(0)
        for h, n in ((2, 1), (4, 2), (6, 3)):
            self.run_sweep(h, passing=n)
        self.assertEqual(len(self.stops(self.run_sweep(8, passing=3))), 1)
        out = self.run_sweep(10, passing=3)
        self.assertEqual(self.stops(out), [], self.kinds(out))
        self.assertNotIn("ESCALATED", self.kinds(out))


if __name__ == "__main__":
    unittest.main()
