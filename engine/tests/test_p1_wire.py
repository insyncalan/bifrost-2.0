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

    def put(self, kind, stage=None, **body):
        self.seq += 1
        self.now += 60
        env = {"ticket": "1712", "seq": self.gw.last_seq("1712") + 1, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "actor": "dume-bot", "role": "Engine", "ts": self.now}
        if stage is not None:
            env["stage"] = stage
        return self.gw.append(env)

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
        self.to_build()
        before = (self.row(), self.count("event_log"))
        fake = Path(self.dir.name, "bin", "node")
        fake.parent.mkdir()
        fake.write_text("#!/bin/sh\necho v20.0.0\n")
        fake.chmod(0o755)
        old = os.environ["PATH"]
        os.environ["PATH"] = str(fake.parent) + os.pathsep + old
        try:
            got = self.put("BUILD_REASSIGNED")                                                   # P2 done box 7, through the gateway
        finally:
            os.environ["PATH"] = old
        self.assertEqual(got["status"], "rejected", got)
        self.assertIn("is not the pinned", got["reason"])
        self.assertEqual((self.row(), self.count("event_log")), before)

    def test_a_record_is_written_and_moves_nothing(self):
        refused = self.put("BUILD_PROGRESS_MEASURED", measures={"commits": 0})                    # a record of a ticket the ledger does not have
        self.assertEqual(refused["status"], "rejected", refused)
        self.to_build()
        got = self.put("BUILD_PROGRESS_MEASURED", stage=4, measures={"commits": 0})              # not a row of the transition list: logged, the state as it was
        self.assertEqual((got["status"], got["stage"]), ("accepted", 2))
        self.assertEqual(self.row(), (2, None, "active", 4))
        self.assertEqual(self.put("BUILD_STOPPED", stop="first")["stage"], 1)                    # and the engine still knows where the ticket is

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


if __name__ == "__main__":
    unittest.main()
