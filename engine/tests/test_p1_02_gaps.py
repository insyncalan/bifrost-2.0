"""P1-02 gaps (docs/implementation-plan.md, P1-02, migration 0008): the parts of the plan sentence that tests.test_p1_ledger_gateway does not name.
(a) the stage set as a list, 0 to 7; (b) Reverted after release is stage 7; (c) the Rework sub-state is set and cleared; (d) the ledger roles; (e) the event id is UNIQUE at the database.
LIMIT: the role list itself is pinned by its size, its uniqueness and by the gateway taking each entry; no explicit list of names exists in the docs to compare it with. Rework (c) goes through the state engine (needs Node)."""
import sqlite3
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from tests.test_p1_ledger_gateway import Case, env  # noqa: E402


class StageSet(Case):
    def test_a_the_stage_set_is_0_to_7_and_the_gateway_takes_each_and_refuses_others(self):
        from bifrost import dume
        self.assertEqual(list(dume.STAGES), [0, 1, 2, 3, 4, 5, 6, 7])
        for n in range(8):
            with self.subTest(stage=n):
                self.assertEqual(dume.problems(env(ticket=str(100 + n), stage=n)), [])
        for bad in (8, -1, "x", 7.0, True):
            with self.subTest(stage=bad):
                self.assertTrue(any("stage must be" in p for p in dume.problems(env(stage=bad))), bad)

    def test_b_reverted_after_release_is_stage_7_in_the_log_and_in_ticket_state(self):
        self.gw.append(env(seq=1, stage=6))
        self.gw.append(env(seq=2, stage=7, kind="PR_REVERTED"))
        self.assertEqual(self.gw.state("1712")["stage"], 7)
        self.assertEqual(self.n("event_log", "stage = 7"), 1)
        self.assertEqual(self.n("ticket_state", "stage = 7"), 1)


class ReworkSubState(Case):
    """sub_state is set by the state engine's 4R (stage 4, 'rework') and cleared when the rework passes; the stand-in fold never sets it."""

    def engine_gw(self):
        from bifrost import engine_gate
        return self.open(decide=engine_gate.decide)

    def seed_at(self, stage):
        self.gw.append(env(seq=1, kind="SEEDED_FROM_OLD_LEDGER", stage=stage))
        self.gw.close()
        return self.engine_gw()

    def sub(self):
        con = sqlite3.connect(self.path)
        try:
            return con.execute("SELECT stage, sub_state FROM ticket_state WHERE ticket = '1712'").fetchone()
        finally:
            con.close()

    def test_c_the_fold_stand_in_leaves_sub_state_empty(self):
        self.gw.append(env(seq=1, stage=4))
        self.assertEqual(self.sub(), (4, None))

    def test_c_a_failed_merge_sets_rework_and_it_is_cleared_when_the_rework_passes(self):
        gw = self.seed_at(4)
        self.assertEqual(self.sub(), (4, None))
        gw.append(env(seq=2, kind="MERGE_FAILED", stage=None))
        self.assertEqual(self.sub(), (4, "rework"))
        self.assertEqual(gw.state("1712")["sub_state"], "rework")
        e = env(seq=3, stage=None)
        e["event"] = {"kind": "REWORK_SUBMITTED", "result": "fail"}
        gw.append(e)
        self.assertEqual(self.sub(), (4, "rework"))                  # a failed rework stays in 4R
        e = env(seq=4, stage=None)
        e["event"] = {"kind": "REWORK_SUBMITTED", "result": "pass"}
        gw.append(e)
        self.assertEqual(self.sub(), (4, None))                  # T22: the fix passed, back to 4 with the sub-state cleared

    def test_b_the_engine_takes_a_released_ticket_to_stage_7_on_revert(self):
        gw = self.seed_at(6)
        gw.append(env(seq=2, kind="PR_REVERTED", stage=None))
        self.assertEqual(self.sub(), (7, None))


class LedgerRoles(Case):
    def test_d_every_ledger_role_is_accepted_and_a_name_or_unknown_role_is_refused(self):
        from bifrost import dume, roles
        self.assertEqual(len(roles.LEDGER_ROLES), 12)
        self.assertEqual(len(set(roles.LEDGER_ROLES)), len(roles.LEDGER_ROLES))
        for r in roles.LEDGER_ROLES:
            with self.subTest(role=r):
                self.assertTrue(roles.is_ledger_role(r))
                self.assertEqual(dume.problems(env(role=r)), [])
        other = roles.LEDGER_ROLES[0]
        for bad in (other.lower(), " " + other, other + " ", "", None, 5, "unknown-role", other + "x"):
            with self.subTest(role=bad):
                self.assertFalse(roles.is_ledger_role(bad))
                self.assertTrue(any("is not a role" in p for p in dume.problems(env(role=bad))), bad)

    def test_d_the_gateway_lists_an_envelope_with_an_unknown_role_in_rejected(self):
        self.gw.append(env(role="nobody"))
        self.assertEqual(self.n("event_log"), 0)
        self.assertEqual(self.n("rejected"), 1)


class EventIdUnique(Case):
    def test_e_the_database_refuses_a_second_row_with_the_same_event_id_written_around_the_gateway(self):
        self.gw.append(env())
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        cols = [r[1] for r in con.execute("PRAGMA table_info(event_log)")]
        row = dict(zip(cols, con.execute("SELECT * FROM event_log").fetchone()))
        row.update(id=None, seq=2)                                   # the next number, the same event id
        with self.assertRaises(sqlite3.IntegrityError):
            con.execute(f"INSERT INTO event_log ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", [row[c] for c in cols])
        self.assertEqual(self.n("event_log"), 1)
        unique = [r[1] for r in con.execute("PRAGMA index_list(event_log)") if r[2] == 1 and [c[2] for c in con.execute(f"PRAGMA index_info({r[1]!r})")] == ["event_id"]]
        self.assertTrue(unique, "no UNIQUE index on event_id (the no-overwrite trigger alone would also refuse the row)")


if __name__ == "__main__":
    unittest.main()
