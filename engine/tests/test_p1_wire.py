"""P1 wiring: Dum-E's gateway decides with the state engine of P2 (bifrost/engine_gate.py) instead of the P1 stand-in. One test per done box of
docs/p1-wire/done.json. Every ledger is made here; nothing reads GitHub."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000


class Wired(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, engine_gate
        self.dume, self.gate = dume, engine_gate
        self.dir = tempfile.TemporaryDirectory(prefix="p1w-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.seq = T0, 0
        self.gw = dume.Gateway(self.path, now=lambda: self.now, decide=engine_gate.decide)
        self.addCleanup(self.gw.close)

    def env(self, kind, stage=None, role="Engine", **body):
        self.seq += 1
        self.now += 60
        env = {"ticket": "1712", "seq": self.gw.last_seq("1712") + 1, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "actor": "dume-bot", "role": role, "ts": self.now}
        if stage is not None:
            env["stage"] = stage
        return env

    def put(self, kind, stage=None, role="Engine", **body):
        return self.gw.append(self.env(kind, stage, role, **body))

    def state(self):
        return json.loads(self.gw.con.execute("SELECT state FROM ticket_state WHERE ticket = '1712'").fetchone()[0])

    def row(self):
        r = self.gw.con.execute("SELECT stage, sub_state, work_state, seq FROM ticket_state WHERE ticket = '1712'").fetchone()
        return tuple(r) if r else None

    def count(self, table):
        return self.gw.con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def to_build(self):
        for kind, body in (("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {}), ("BUILD_ENTRY_CHECKED", {"result": "pass"})):
            self.assertEqual(self.put(kind, **body)["status"], "accepted", kind)

    def test_a_listed_move_is_decided_by_the_engine(self):
        self.assertEqual(self.put("TICKET_CREATED", stage=5)["stage"], 0)                        # the stage an envelope names is not a move: the transition list is
        self.assertEqual(self.put("READY_CHECK_PASSED")["stage"], 1)
        self.assertEqual(self.put("BUILD_ENTRY_CHECKED", result="pass")["stage"], 2)
        self.assertEqual(self.put("HOLD_SET", reason="waiting")["status"], "accepted")
        self.assertEqual(self.row(), (2, None, "hold", 4))
        live, again = self.gw.rebuild()
        self.assertEqual(live, again)                                                            # the same engine folds the log again to the same table

    def test_a_move_not_in_the_file_is_listed_in_rejected_and_the_state_stays(self):
        self.to_build()
        before = (self.row(), self.count("event_log"), self.count("rejected"))
        got = self.put("QA_PASSED")                                                              # P2 done box 3, through the gateway
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("no row for state 2 and event QA_PASSED", got["reason"])
        self.assertEqual((self.row(), self.count("event_log"), self.count("rejected")), (before[0], before[1], before[2] + 1))

    def test_a_node_that_is_not_the_pinned_version_writes_nothing(self):
        """P2 done box 7, through the gateway. Review finding 6: an engine that cannot answer is not the event's fault: nothing is written, nothing is listed
        in rejected, and a queued item stays waiting for the next replay."""
        self.to_build()
        before = (self.row(), self.count("event_log"), self.count("rejected"))
        fake = Path(self.dir.name, "bin", "node")
        fake.parent.mkdir()
        fake.write_text("#!/bin/sh\necho v20.0.0\n")
        fake.chmod(0o755)
        queued = self.env("BUILD_REASSIGNED")
        del queued["seq"]
        self.assertEqual(self.dume.queue_out(self.path, queued, self.now), "queued")
        old = os.environ["PATH"]
        os.environ["PATH"] = str(fake.parent) + os.pathsep + old
        try:
            with self.assertRaises(self.dume.Unavailable) as said:
                self.put("BUILD_REASSIGNED")
            self.assertIn("is not the pinned", str(said.exception))
            with self.assertRaises(self.dume.Unavailable):
                self.gw.replay()
        finally:
            os.environ["PATH"] = old
        self.assertEqual((self.row(), self.count("event_log"), self.count("rejected")), before)
        self.assertEqual(self.gw.con.execute("SELECT status FROM outbox").fetchall()[0][0], "pending")
        os.environ["BIFROST_TRANSITIONS"] = os.path.join(self.dir.name, "not-there.json")       # the same for a rules file that cannot be read, even for a record
        try:
            with self.assertRaises(self.dume.Unavailable):
                self.put("BUILD_PROGRESS_MEASURED", measures={})
        finally:
            del os.environ["BIFROST_TRANSITIONS"]
        self.assertEqual(self.gw.replay()["applied"], 1)                                         # the engine is back: the queued order is taken in

    def test_a_record_is_written_and_moves_nothing(self):
        refused = self.put("BUILD_PROGRESS_MEASURED", measures={"commits": 0})                    # a record of a ticket the ledger does not have
        self.assertEqual(refused["status"], "rejected", refused)
        self.to_build()
        got = self.put("BUILD_PROGRESS_MEASURED", stage=4, measures={"commits": 0})              # not a row of the transition list: logged, the state as it was
        self.assertEqual((got["status"], got["stage"]), ("accepted", 2))
        self.assertEqual(self.row(), (2, None, "active", 4))
        self.assertEqual(self.put("BUILD_STOPPED", stop="first")["stage"], 1)                    # and the engine still knows where the ticket is

    def test_a_record_never_changes_the_work_state(self):
        """Review finding 1: an ESCALATED line is a record; the table said escalated, the engine did not, and the next move put it back silently."""
        self.to_build()
        self.assertEqual(self.put("ESCALATED", to=["Jarvis", "Wanda"], why="hour 4")["status"], "accepted")
        self.assertEqual(self.row()[2], "active")
        self.put("BUILD_REASSIGNED")
        self.assertEqual(self.row()[2], "active")

    def test_the_hold_and_who_it_is_escalated_to_follow_the_engine(self):
        """Review finding 2: the columns and the stored state say the same."""
        self.to_build()
        self.put("BUILD_ROUND_LIMIT_HIT", rounds=3, to=["Jarvis", "Wanda"])                       # row T09: escalated, to Jarvis and Wanda
        st = self.state()
        self.assertEqual((st["work_state"], st["escalated_to"], st["hold"]), ("escalated", ["Jarvis", "Wanda"], None))
        self.put("HOLD_SET", reason="waiting", role="Wanda")
        st = self.state()
        self.assertEqual((st["work_state"], st["hold"]["reason"], st["hold"]["actor"], st["escalated_to"]), ("hold", "waiting", "Wanda", None))
        self.put("HOLD_RELEASED", role="Wanda")
        st = self.state()
        self.assertEqual((st["work_state"], st["hold"], st["escalated_to"]), ("active", None, None))

    def test_who_decides_is_the_role_of_the_envelope_not_a_typed_name(self):
        """Review finding 5: rows T24 and T25 are Wanda's or Alan's; a body that says so is not who sent it."""
        self.to_build()
        for kind, body in (("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}), ("MERGE_FAILED", {}), ("FEATURE_CHANGE_NEEDED", {})):
            self.assertEqual(self.put(kind, **body)["status"], "accepted", kind)
        self.assertEqual(self.row()[:3], (4, "rework", "hold"))
        typed = self.put("DECISION_RECORDED", route="build_lead", actor="Wanda")                 # sent by the engine's role
        self.assertEqual(typed["status"], "rejected", typed)
        self.assertEqual(self.put("DECISION_RECORDED", route="build_lead", role="Wanda")["stage"], 2)
        self.assertEqual(self.state()["hold"], None)                                             # row T24 sets the work active: no hold is left behind

    def test_a_state_the_engine_did_not_write_is_not_guessed(self):
        other = os.path.join(self.dir.name, "old.db")
        gw = self.dume.Gateway(other, now=lambda: T0 + 60)                                        # the P1 stand-in wrote this ticket
        self.addCleanup(gw.close)
        env = {"ticket": "9", "seq": 1, "source": "engine", "source_id": "9-1", "event": {"kind": "TICKET_CREATED"}, "stage": 2, "actor": "dume-bot", "role": "Engine", "ts": T0}
        self.assertEqual(gw.append(env)["status"], "accepted")
        gw.close()
        gw2 = self.dume.Gateway(other, now=lambda: T0 + 120, decide=self.gate.decide)
        self.addCleanup(gw2.close)
        got = gw2.append(dict(env, seq=2, source_id="9-2", event={"kind": "QA_PASSED"}, ts=T0 + 100))
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("rebuild", got["reason"])

    def fresh(self, name):
        """A new ledger for one more ticket path: the numbers and the clock go on."""
        self.gw = self.dume.Gateway(os.path.join(self.dir.name, f"{name}.db"), now=lambda: self.now, decide=self.gate.decide)
        self.addCleanup(self.gw.close)
        self.path = os.path.join(self.dir.name, f"{name}.db")

    def to_stage(self, n):
        """Build -> QA (3) -> merge queue (4) -> merged (5) -> release checked (6), by the engine's own moves."""
        self.to_build()
        for kind, body in (("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}), ("MERGED", {}), ("RELEASE_CHECK_PASSED", {}))[:n - 2]:
            self.assertEqual(self.put(kind, **body)["status"], "accepted", kind)

    def test_a_ticket_reverted_after_the_release_check_is_in_stage_7_with_no_sub_state(self):
        self.to_stage(6)
        self.assertEqual(self.row()[:3], (6, None, "active"))
        got = self.put("PR_REVERTED")                                                            # row T34: 6 -> REV
        self.assertEqual((got["status"], got["stage"]), ("accepted", 7), got)
        self.assertEqual(self.row()[:3], (7, None, "active"))
        self.assertEqual(self.state()["stage"], 7)

    def test_a_move_that_goes_back_sets_since_to_the_time_of_the_event_as_a_forward_move_does(self):
        def back_from_2():                                                                       # T10: 2 -> 1
            self.to_build()
            return self.put("BUILD_STOPPED", stop="first")

        def back_from_3():                                                                       # T16: 3 -> 2
            self.to_build()
            self.put("BUILD_EXIT_CHECKED", result="pass")
            return self.put("QA_FAILED")

        def back_from_4r():                                                                      # T24: 4R -> 2
            self.to_build()
            for kind, body in (("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}), ("MERGE_FAILED", {}), ("FEATURE_CHANGE_NEEDED", {})):
                self.put(kind, **body)
            return self.put("DECISION_RECORDED", route="build_lead", role="Wanda")

        for name, run, stage in (("T10", back_from_2, 1), ("T16", back_from_3, 2), ("T24", back_from_4r, 2)):
            with self.subTest(row=name):
                self.fresh(name)
                got = run()
                self.assertEqual((got["status"], got["stage"]), ("accepted", stage), got)
                self.assertEqual(self.state()["since"], self.now)                                # the event's own time, not the time the ticket reached the stage it left
                self.assertEqual(self.gw.con.execute("SELECT count(*) FROM ticket_state").fetchone()[0], 1)
        self.fresh("same")
        self.to_stage(3)
        before = self.state()["since"]
        self.put("RISK_RAISED")                                                                  # T15: 3 -> 3, the stage is the same: since stays
        self.assertEqual(self.state()["since"], before)


if __name__ == "__main__":
    unittest.main()
