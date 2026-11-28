"""P2-18a-8 (tests first): the optional items of docs/p2-18-old-to-new-mapping.md, as ruled (ruling of 28-11 05:49, WO-M27488; rulings 28-11 15:44).
Ruled in: the cut-stuck alert after 6 h (alert only, never stops a cut), `waiting_on`, the rules version stored with each event (`.versions`).
Ruled out or unchanged (no test): circuit breaker (stays OFF), `stalled`, `done_pending_check`.
These ask for the items on the NEW side (Dum-E's Gateway with engine_gate.decide, bifrost/sweep.py with a sweep rules file); they live today only on the old engine.
What is documented and what is a PROPOSAL (not written in the docs; the names and shapes below are the rulings', to be confirmed):
  cut alert: the 6 h and "alert only, never stops a cut" are documented (row 8). PROPOSAL: CUT_STARTED and CUT_DONE are record kinds with no transitions row (engine_gate.py:58-61);
    the alert is a sweep envelope event {kind CUT_ALERT, hours, cut}, once per cut; the hours come from a NEW sweep.json key `cut_alert_after_h` (name from bifrost/common.py:18);
    a held period is not counted on the cut clock (PROPOSAL for the new side; it PINS what the old engine already does, see the test docstring).
  waiting_on: documented: a migration is needed (ticket_state work_state CHECK is ('active','hold','escalated'), 0008 sql:53; SQLite needs a table rebuild adding 'waiting_on').
    PROPOSAL: the event names SET_WAITING_ON / CLEAR_WAITING_ON (core.mjs:453,1064), as two rows of rules/transitions.json. The ledger columns waiting_on_target/since/set_by are not in the new table: not tested.
  rules version: PROPOSAL: a nullable column event_log.rules_version = hash of rules/transitions.json, kept out of content_sha (the docs do not name it; the test matches *version*/ruleset*/rules*).
Run: cd engine && python3 -m unittest tests.test_p2_18a_optional"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0, H = 1795000000, 3600
SWEEP_RULES = ENGINE / "rules" / "sweep.json"
TRANSITIONS = ENGINE.parent / "rules" / "transitions.json"


class TestOptionalItems(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, engine_gate
        self.dume, self.gate = dume, engine_gate
        self.dir = tempfile.TemporaryDirectory(prefix="p218a8-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.n = T0, 0
        self.old_env = os.environ.get("BIFROST_TRANSITIONS")
        self.addCleanup(self.restore_env)

    def restore_env(self):
        if self.old_env is None:
            os.environ.pop("BIFROST_TRANSITIONS", None)
        else:
            os.environ["BIFROST_TRANSITIONS"] = self.old_env

    def gateway(self, decide, path=None):
        gw = self.dume.Gateway(path or self.path, now=lambda: self.now, decide=decide)
        self.addCleanup(gw.close)
        return gw

    def put(self, gw, ticket, kind, ts=None, **body):
        self.n += 1
        self.now = max(self.now + 60, ts or 0)
        return gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": f"{ticket}-{self.n}", "event": dict(body, kind=kind),
                          "actor": "dume-bot", "role": "Engine", "ts": self.now if ts is None else ts})

    # ---- the cut-stuck alert

    def merged_ticket_in_a_cut(self, ticket="1800"):
        """A ticket merged (stage 5) whose cut started at T0 and is not done; the new engine decides every move."""
        gw = self.gateway(self.gate.decide)
        for i, (kind, body) in enumerate((("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}),
                                          ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {}), ("MERGED", {}))):
            self.assertEqual(self.put(gw, ticket, kind, ts=T0 - 700 + i * 100, **body)["status"], "accepted", kind)
        self.assertEqual(self.put(gw, ticket, "CUT_STARTED", ts=T0, cut="cut-1")["status"], "accepted")
        self.assertEqual(gw.state(ticket)["stage"], 5)
        return gw

    def rules_with_cut_alert(self):
        """A copy of the sweep rules with the new key (the test does not edit engine/rules/sweep.json)."""
        rules = json.loads(SWEEP_RULES.read_text(encoding="utf-8"))
        rules["cut_alert_after_h"] = 6
        path = os.path.join(self.dir.name, "sweep.json")
        Path(path).write_text(json.dumps(rules), encoding="utf-8")
        from bifrost import sweep
        return sweep.load(path)

    def alerts(self, rules, at):
        from bifrost import sweep
        return [e for e in sweep.sweep(self.path, at, rules=rules, measure=lambda t, n: None) if e["event"]["kind"] == "CUT_ALERT"]

    def test_cut_stuck_alert_after_6h_comes_once_per_cut_and_never_stops_a_cut(self):
        from bifrost import sweep
        gw, rules = self.merged_ticket_in_a_cut(), self.rules_with_cut_alert()
        self.assertEqual(self.alerts(rules, T0 + 6 * H - 1), [], "5 h 59 m 59 s into an open cut")
        out = self.alerts(rules, T0 + 6 * H)
        self.assertEqual(len(out), 1, "no CUT_ALERT envelope for a cut started and not done 6 h ago")
        self.assertEqual((out[0]["event"].get("hours"), out[0]["event"].get("cut")), (6, "cut-1"))
        for e in sweep.sweep(self.path, T0 + 30 * H, rules=rules, measure=lambda t, n: None):
            self.assertNotIn(e["event"].get("kind"), ("CUT_DONE", "BUILD_STOPPED"), "the sweep must not end or stop a cut")
        got = gw.append(dict(out[0], seq=gw.last_seq("1800") + 1))
        self.assertEqual(got["status"], "accepted", got)
        self.assertEqual(got["stage"], 5, "an alert must leave the row where it is")
        self.assertEqual(self.alerts(rules, T0 + 8 * H), [], "a second sweep must give no second alert for the same cut")

    def test_a_released_row_gets_no_cut_alert(self):
        """PM final 28-11 16:07: the cut alert fires at stage 5 (Merged) only, for rows not yet Released (the old trigger, scheduler.py:408, says stage >= 6)."""
        gw, rules = self.merged_ticket_in_a_cut(), self.rules_with_cut_alert()
        self.assertEqual(self.put(gw, "1800", "RELEASE_CHECK_PASSED", ts=T0 + 100)["status"], "accepted")
        self.assertEqual(gw.state("1800")["stage"], 6)
        self.assertEqual(self.alerts(rules, T0 + 6 * H), [], "a Released row must get no CUT_ALERT")

    def test_a_held_period_is_not_counted_toward_the_6h_of_a_cut(self):
        """PROPOSAL (the docs say only 'after 6 h'); PINS the old clock, which does take held time off the cut clock.
        Old engine, bifrost/scheduler.py:407-409 on main:
          407  cut = f.get("cut")   # 3.6: a cut started and not completed for 6 h ...
          408  if cut and not cut.get("done") and not cut.get("alerted") and stage >= 6 and now - cut["started"] - cut.get("paused", 0) >= t["cut_alert_after_h"] * H:   # N4(b): held time off the cut clock (core.mjs endHold); a held row never gets here
          409      out.append(_env(ticket, state, "CUT_ALERT", now, hours=(now - cut["started"]) // H, cut=cut["id"], ...))
        i.e. alert when wall time since CUT_STARTED minus the held part (flags.cut.paused, kept at hold end by core.mjs endHold) reaches 6 h;
        `hours` in the event stays wall time. Old tests: tests/test_n4b_cut_hold_26_11.py (a 6 h cut with a 2 h hold alerts at 8 h, not 6 h; silent while held).
        Here: held 3 h inside the cut, so the alert is due at start + 9 h."""
        gw, rules = self.merged_ticket_in_a_cut(), self.rules_with_cut_alert()
        self.assertEqual(self.put(gw, "1800", "HOLD_SET", ts=T0 + 1 * H, reason="waiting for the owner")["status"], "accepted")
        self.assertEqual(self.put(gw, "1800", "HOLD_RELEASED", ts=T0 + 4 * H)["status"], "accepted")      # held 3 h: the cut has run 6 h at T0 + 9 h
        self.assertEqual(self.alerts(rules, T0 + 6 * H), [], "6 h after the start, but 3 of them were held")
        self.assertEqual(self.alerts(rules, T0 + 9 * H - 1), [], "8 h 59 m 59 s after the start = 5 h 59 m 59 s of cut time")
        self.assertEqual(len(self.alerts(rules, T0 + 9 * H)), 1, "6 h of cut time with the hold taken off")

    # ---- waiting_on

    def test_waiting_on_is_a_work_state_of_the_new_engine(self):
        gw = self.gateway(self.gate.decide)
        for kind in ("TICKET_CREATED", "READY_CHECK_PASSED"):
            self.assertEqual(self.put(gw, "1712", kind)["status"], "accepted", kind)
        self.assertEqual(self.put(gw, "1712", "SET_WAITING_ON", target="#1602", set_by="agent-1")["status"], "accepted")
        ws = lambda: gw.con.execute("SELECT work_state, stage FROM ticket_state WHERE ticket = '1712'").fetchone()
        self.assertEqual(ws()[0], "waiting_on", "SET_WAITING_ON left the work state as it was")
        self.assertEqual(ws()[1], 1, "waiting_on is a work state, not a move")
        self.assertEqual(self.put(gw, "1712", "CLEAR_WAITING_ON")["status"], "accepted")
        self.assertEqual(ws()[0], "active")

    # ---- the rules version per event

    def test_the_rules_version_is_stored_with_each_event_and_is_not_part_of_content_sha(self):
        other = json.loads(TRANSITIONS.read_text(encoding="utf-8"))
        other["rows"][0]["design"] = "changed text: another rules file"      # a different file; the rows decide the same
        other_path = os.path.join(self.dir.name, "other.json")
        Path(other_path).write_text(json.dumps(other), encoding="utf-8")
        envs = [{"ticket": "1712", "seq": i, "source": "engine", "source_id": f"1712-{i}", "event": {"kind": kind}, "actor": "dume-bot", "role": "Engine", "ts": T0 + i * 60}
                for i, kind in ((1, "TICKET_CREATED"), (2, "READY_CHECK_PASSED"))]
        self.now = T0 + 600

        def written(path, rules_file):
            if rules_file:
                os.environ["BIFROST_TRANSITIONS"] = rules_file
            else:
                os.environ.pop("BIFROST_TRANSITIONS", None)
            gw = self.gateway(self.gate.decide, path)
            for env in envs:
                self.assertEqual(gw.append(dict(env))["status"], "accepted", env["event"])
            cols = [r[1] for r in gw.con.execute("PRAGMA table_info(event_log)")]
            named = [c for c in cols if "version" in c or "ruleset" in c or c.startswith("rules")]
            self.assertTrue(named, f"event_log has no column for the rules version of an event: {cols}")
            return [tuple(r) for r in gw.con.execute(f"SELECT {named[0]}, content_sha FROM event_log ORDER BY id")]

        one = written(self.path, None)
        again = written(os.path.join(self.dir.name, "again.db"), None)
        two = written(os.path.join(self.dir.name, "two.db"), other_path)
        for v, _ in one + two:
            self.assertTrue(v, "an event has no rules version")
        self.assertEqual({v for v, _ in one}, {v for v, _ in again}, "the same rules file must give the same version")
        self.assertEqual(len({v for v, _ in one}), 1, "one rules file, one version for every event")
        self.assertNotEqual({v for v, _ in one}, {v for v, _ in two}, "another rules file must give another version")
        self.assertEqual([s for _, s in one], [s for _, s in two], "content_sha must not change because of the rules version")


if __name__ == "__main__":
    unittest.main()
