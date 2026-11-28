"""P2-18a-2: the `actor` condition on the signer rows (old EVENT_SIGNERS and gate signed_by_roles, mapped to ledger roles).
Run: cd engine && python3 -m unittest tests.test_p2_18a_actor
Mapping (docs/p2-18-old-to-new-mapping.md, role vocabulary): the old delegate word maps to the delegate role and the old owner word to the owner role of the ledger.
Mapped events: HOLD / SET_HOLD (HOLD_SET), RESUME / CLEAR_HOLD (HOLD_RELEASED), BUILDER_ASSIGNED / BUILDER_RELEASED (BUILD_REASSIGNED).
Not mapped: events the engine, the sweep, CI or the collector write themselves (QA_PASSED, BUILD_*_CHECKED, PR_REVERTED, MERGED ...): a refusal there would stop the live feed.
Writers that are real and send a role of their own: the sweep sends BUILD_REASSIGNED as role Sweep (rules/sweep.json), the seed step and the feed send HOLD_SET and HOLD_RELEASED as role Dum-E. The rows accept those roles; class TestRealWriters runs the writers' own code into engine_gate.decide."""
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from bifrost import cli, decider, drift, dume, engine_gate, feed, rowcheck, seed, sweep

REPO = Path(__file__).resolve().parents[2]
RULES = json.loads((REPO / "rules" / "transitions.json").read_text())
ROWS = {r["id"]: r for r in RULES["rows"]}
DELEGATE_OR_OWNER = ["Jarvis", "Alan"]
HOLD_SIGNERS = DELEGATE_OR_OWNER + ["Dum-E"]          # the seed step and the feed write holds as role Dum-E
REASSIGN_SIGNERS = ["Jarvis", "Sweep"]                # the sweep writes the no-movement reassign as role Sweep
WRONG = ("Builder", "Reader", "Engine", "CI", "Specialist", "unknown-role", "")


def at(state, work="active"):
    return {"state": state, "work": work, "done_check_failed": False}


class TestActorRows(unittest.TestCase):
    def refused(self, state, ev, who):
        got = decider.decide(state, dict(ev, actor=who))
        self.assertFalse(got["ok"], (ev, who))
        self.assertIn("no row for state", got["refused"])
        if state is not None:
            self.assertEqual(got["state"], state)

    def test_shipped_rows_pass_the_validator(self):
        self.assertEqual(rowcheck.check_transitions(RULES, "transitions.json"), [])

    def test_hold_set_wrong_role_refused(self):
        for who in WRONG:
            with self.subTest(who=who):
                self.refused(at("2"), {"type": "HOLD_SET"}, who)
        self.assertFalse(decider.decide(at("2"), {"type": "HOLD_SET"})["ok"])      # no actor at all

    def test_hold_set_right_role_accepted(self):
        for who in HOLD_SIGNERS:
            with self.subTest(who=who):
                got = decider.decide(at("2"), {"type": "HOLD_SET", "actor": who})
                self.assertEqual((got["ok"], got["row"], got["state"]["state"], got["state"]["work"]), (True, "T35", "2", "hold"))

    def test_hold_released_wrong_role_refused(self):
        for who in WRONG:
            with self.subTest(who=who):
                self.refused(at("2", "hold"), {"type": "HOLD_RELEASED"}, who)

    def test_hold_released_right_role_accepted(self):
        for who in HOLD_SIGNERS:
            with self.subTest(who=who):
                got = decider.decide(at("2", "hold"), {"type": "HOLD_RELEASED", "actor": who})
                self.assertEqual((got["ok"], got["row"], got["state"]["work"]), (True, "T36", "active"))

    def test_build_reassigned_wrong_role_refused(self):
        for who in WRONG + ("Alan", "Dum-E"):
            with self.subTest(who=who):
                self.refused(at("2"), {"type": "BUILD_REASSIGNED"}, who)

    def test_build_reassigned_right_role_accepted(self):
        for who in REASSIGN_SIGNERS:
            with self.subTest(who=who):
                got = decider.decide(at("2"), {"type": "BUILD_REASSIGNED", "actor": who})
                self.assertEqual((got["ok"], got["row"], got["state"]["state"]), (True, "T08", "2"))

    def test_rows_without_a_signer_stay_open(self):
        for rid in ("T01", "T07", "T17", "T26", "T27", "T29", "T34"):
            with self.subTest(row=rid):
                self.assertNotIn("actor", ROWS[rid]["when"])

    def test_every_mapped_event_has_its_actor_list(self):
        want = {"T08": REASSIGN_SIGNERS, "T35": HOLD_SIGNERS, "T36": HOLD_SIGNERS}
        for rid, who in want.items():
            with self.subTest(row=rid):
                self.assertEqual(ROWS[rid]["when"].get("actor"), who)

NOW = 1_795_000_000


class TestRealWriters(unittest.TestCase):
    """The writers' own code, offline, into engine_gate.decide with a ledger file in a temp folder. A refusal of what a writer sends would stop its feed."""
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.src, self.db = os.path.join(self.d.name, "list.json"), os.path.join(self.d.name, "ledger.db")

    def seed(self, rows, now=NOW, gated=False):
        with open(self.src, "w") as f:
            json.dump({"rows": rows}, f)
        with redirect_stdout(io.StringIO()):
            if gated:
                with mock.patch.object(seed, "decide", engine_gate.decide):
                    return seed.main([self.src, "--ledger", self.db, "--apply"], now=lambda: now)
            return seed.main([self.src, "--ledger", self.db, "--apply"], now=lambda: now)

    def gateway(self, now=NOW):
        gw = dume.Gateway(self.db, now=lambda: now, decide=engine_gate.decide, backup=False, catch_up=False)
        self.addCleanup(gw.close)
        return gw

    def row(self, stage, hold="", ts=NOW - 90000):
        return {"row": 1, "stage": stage, "release": "1.4", "owner": "", "hold": hold, "pr": None, "title": "t", "src": "x", "ts": ts}

    def work(self):
        con = sqlite3.connect(self.db)
        try:
            return con.execute("SELECT work_state FROM ticket_state WHERE ticket = '1'").fetchone()[0]
        finally:
            con.close()

    def test_sweep_build_reassigned_is_taken_by_the_engine(self):
        """The sweep's own fail path at hour 2 of stage 2 with no movement (baseline measured at hour 0): its envelope has role Sweep, the engine takes it."""
        self.seed([self.row(2)])
        gw = self.gateway()
        measure = lambda ticket, name: {"branch_exists": True, "tests_passing": 0, "commits": 0, "lines_changed": 0, "last_commit_ts": NOW}
        since = sqlite3.connect(self.db).execute("SELECT since FROM ticket_state WHERE ticket = '1'").fetchone()[0]
        for hour in (0, 2):
            envs = sweep.sweep(self.db, since + hour * 3600, measure=measure)
            for e in envs:
                if e["event"]["kind"] == "BUILD_REASSIGNED":
                    self.assertEqual(e["role"], "Sweep")
                got = gw.append(dict(e, seq=gw.last_seq("1") + 1))
                self.assertEqual(got["status"], "accepted", (e["event"]["kind"], got))
        kinds = [r[0] for r in sqlite3.connect(self.db).execute("SELECT kind FROM event_log WHERE ticket = '1'")]
        self.assertIn("BUILD_REASSIGNED", kinds)

    def test_seed_hold_and_release_are_taken_by_the_engine(self):
        """seed.main with the engine as the gateway's decide: HOLD_SET then HOLD_RELEASED, role Dum-E, exit 0 (not 'an event was refused')."""
        self.assertEqual(self.seed([self.row(3)]), 0)
        self.assertEqual(self.seed([self.row(3, hold="HOLD: waits")], now=NOW + 10, gated=True), 0)
        self.assertEqual(self.work(), "hold")
        self.assertEqual(self.seed([self.row(3)], now=NOW + 20, gated=True), 0)
        self.assertEqual(self.work(), "active")

    def test_feed_hold_and_release_are_taken_by_the_engine(self):
        """feed.run with the engine as the gateway's decide: no row of the feed's hold change is refused."""
        self.assertEqual(self.seed([self.row(3)]), 0)
        gw = self.gateway()
        log = os.path.join(self.d.name, "drift.jsonl")
        for at, hold, work in ((NOW + 3600, "waiting", "hold"), (NOW + 7200, "", "active")):
            gw.close()
            gw = dume.Gateway(self.db, now=lambda at=at: at, decide=engine_gate.decide, backup=False, catch_up=False)
            self.addCleanup(gw.close)
            res = feed.run(gw, [self.row(3, hold=hold)], log, at)
            self.assertEqual(res["refused"], [], res)
            self.assertEqual(self.work(), work)


if __name__ == "__main__":
    unittest.main()
