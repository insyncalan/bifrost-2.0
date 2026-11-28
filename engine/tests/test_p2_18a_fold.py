"""P2-18a-7 (tests first): replay tolerance. Ruled yes (ruling of 28-11 05:49, WO-M27488): `rebuild` lets an already-accepted event through after a rule change.
Old engine: XEngine.decide(..., fold=True), ledger.py _apply. New engine: Dum-E's Gateway.rebuild with engine_gate.decide on rules/transitions.json.
PM 16:07 28-11, reading of the 05:49 fold ruling (plan row 7 says it; also derived from engine_gate.py:17-18 and migrations/0008_ledger_gateway.sql:6-30): EVERY logged event the new rules refuse is let through on rebuild (the new engine has no door layer, engine_gate.py:17-18). The tolerated event is
RECORDED (it stays in event_log) and the ticket KEEPS THE STATE IT HAD BEFORE it (event_log has no state column, migrations/0008_ledger_gateway.sql:6-30).
Run: cd engine && python3 -m unittest tests.test_p2_18a_fold"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
RULES = ENGINE.parent / "rules" / "transitions.json"


class TestReplayTolerance(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, engine_gate
        self.dume = dume
        self.dir = tempfile.TemporaryDirectory(prefix="p218a7-")
        self.addCleanup(self.dir.cleanup)
        self.now, self.n = T0, 0
        self.gw = dume.Gateway(os.path.join(self.dir.name, "ledger.db"), now=lambda: self.now, decide=engine_gate.decide)
        self.addCleanup(self.gw.close)
        self.old_env = os.environ.get("BIFROST_TRANSITIONS")
        self.addCleanup(self.restore_env)

    def restore_env(self):
        if self.old_env is None:
            os.environ.pop("BIFROST_TRANSITIONS", None)
        else:
            os.environ["BIFROST_TRANSITIONS"] = self.old_env

    def put(self, ticket, kind, **body):
        self.n += 1
        self.now += 60
        return self.gw.append({"ticket": ticket, "seq": self.gw.last_seq(ticket) + 1, "source": "engine", "source_id": f"{ticket}-{self.n}", "event": dict(body, kind=kind),
                               "actor": "dume-bot", "role": "Engine", "ts": self.now})

    def stricter_rules(self):
        """Today's rules after a change: the row that takes a ticket from Backlog to Ready for Build (T03) now asks for a fact the old event does not carry."""
        rules = json.loads(RULES.read_text(encoding="utf-8"))
        row = next(r for r in rules["rows"] if r["id"] == "T03")
        row["when"] = {"five_item_hash_ok": True}
        path = os.path.join(self.dir.name, "stricter.json")
        Path(path).write_text(json.dumps(rules), encoding="utf-8")
        return path

    def test_every_event_the_new_rules_refuse_is_let_through_and_the_ticket_keeps_its_state_before_it(self):
        for kind, body in (("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"})):
            self.assertEqual(self.put("1712", kind, **body)["status"], "accepted", kind)
        self.assertEqual(self.gw.state("1712")["stage"], 3)
        os.environ["BIFROST_TRANSITIONS"] = self.stricter_rules()      # READY_CHECK_PASSED is now refused (T03); so are the two events after it (no row out of Backlog for them)
        try:
            self.gw.rebuild()
        except self.dume.Refused as e:
            self.fail(f"rebuild refused an event the ledger had already accepted, after a rule change: {e.reason}")
        after = self.gw.state("1712")
        self.assertEqual(after["stage"], 0, "the ticket must keep the state it had before the refused events (Backlog, after TICKET_CREATED)")
        self.assertEqual(after["seq"], 4, "the refused events are recorded: the ticket's last event is still number 4")
        logged = [r[0] for r in self.gw.con.execute("SELECT kind FROM event_log WHERE ticket = '1712' ORDER BY seq")]
        self.assertEqual(logged, ["TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BUILD_EXIT_CHECKED"])

    def test_the_same_rule_change_still_refuses_a_new_event_at_the_door(self):
        os.environ["BIFROST_TRANSITIONS"] = self.stricter_rules()
        self.assertEqual(self.put("1800", "TICKET_CREATED")["status"], "accepted")
        got = self.put("1800", "READY_CHECK_PASSED")
        self.assertEqual(got["status"], "rejected", got)


if __name__ == "__main__":
    unittest.main()
