"""Items 1.2 and 1.3: the full schema exists and refuses bad rows."""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bifrost import db  # noqa: E402

TABLES = {"events", "tickets", "rejected", "outbox", "rulesets", "pins", "gh_facts"}
NEW_COLS = {"partial", "part_x", "part_y", "follow_up_id", "points_version", "ticket_hash", "blocked_by", "state_since", "merged_in_pr", "acceptance_verified_sha"}


class Schema(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def bad(self, sql, params=()):
        with self.assertRaises(sqlite3.DatabaseError):
            self.con.execute(sql, params)

    def test_all_seven_tables_exist(self):
        have = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual(TABLES, have & TABLES)

    def test_tickets_has_the_design_columns(self):
        cols = {r[1] for r in self.con.execute("PRAGMA table_info(tickets)")}
        self.assertTrue(NEW_COLS <= cols, NEW_COLS - cols)

    def t(self, **kw):
        base = dict(ticket="T1", snapshot="{}", stage=0, flags="{}", state_since=1, version=1)
        base.update(kw)
        cols = ",".join(base)
        self.con.execute(f"INSERT INTO tickets ({cols}) VALUES ({','.join('?' * len(base))})", tuple(base.values()))

    def test_partial_fields_accept_a_good_part(self):
        self.t(partial=1, part_x=2, part_y=3, follow_up_id="1574")
        r = self.con.execute("SELECT partial, part_x, part_y, follow_up_id FROM tickets").fetchone()
        self.assertEqual(tuple(r), (1, 2, 3, "1574"))

    def test_part_x_beyond_y_is_refused(self):
        self.bad("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, part_x, part_y) VALUES ('T2','{}',0,'{}',1,1,4,3)")

    def test_part_y_without_x_is_refused(self):
        self.bad("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, part_y) VALUES ('T3','{}',0,'{}',1,1,3)")

    def test_partial_flag_must_be_0_or_1(self):
        self.bad("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, partial) VALUES ('T4','{}',0,'{}',1,1,2)")

    def test_per_point_maps_must_be_json(self):
        self.bad("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, merged_in_pr) VALUES ('T5','{}',0,'{}',1,1,'nope')")
        self.bad("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, acceptance_verified_sha) VALUES ('T6','{}',0,'{}',1,1,'nope')")

    def test_events_refuse_a_name_as_signer(self):
        with self.assertRaises(sqlite3.DatabaseError) as cm:
            self.con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts) VALUES ('T1','{}','Wanda','o',1)")
        self.assertIn("never a name", str(cm.exception))

    def test_events_refuse_a_missing_order(self):
        for o in ("", "   "):
            self.bad("INSERT INTO events (ticket, event, signed_by, order_ref, ts) VALUES ('T1','{}','Head',?,1)", (o,))

    def test_rejected_is_append_only(self):
        self.con.execute("INSERT INTO rejected (ts, reason, payload) VALUES (1,'x','{}')")
        self.bad("UPDATE rejected SET reason='y'")
        self.bad("DELETE FROM rejected")

    def test_outbox_same_key_twice_is_refused_and_status_checked(self):
        ins = "INSERT INTO outbox (ticket, kind, payload, idem_key, created_ts, updated_ts) VALUES ('T1','gh.close','{}',?,1,1)"
        self.con.execute(ins, ("k1",))
        self.bad(ins, ("k1",))
        self.bad("UPDATE outbox SET status='done'")

    def test_rulesets_are_approved_by_the_human_only(self):
        ins = "INSERT INTO rulesets (gate, version, hash, body, approved_by, approved_ts) VALUES ('LINT',1,'h','{}',?,1)"
        self.con.execute(ins, ("Human",))
        self.bad(ins, ("Head",))

    def test_pins_need_a_reason_and_a_role(self):
        self.con.execute("INSERT INTO pins VALUES ('T1','Head','held for the cut',99,1)")
        self.bad("INSERT INTO pins VALUES ('T2','Head','  ',99,1)")
        self.bad("INSERT INTO pins VALUES ('T3','Wanda','why',99,1)")

    def test_gh_facts_not_checked_has_no_value_and_observed_has_one(self):
        self.con.execute("INSERT INTO gh_facts VALUES ('pr/1/head','abc',1,'observed')")
        self.con.execute("INSERT INTO gh_facts VALUES ('pr/1/head',NULL,2,'not checked')")
        self.bad("INSERT INTO gh_facts VALUES ('pr/2/head','abc',1,'not checked')")
        self.bad("INSERT INTO gh_facts VALUES ('pr/2/head',NULL,1,'observed')")

    def test_constraints_survive_the_rebuild(self):                # the rules are CHECKs in the table, so dropping and recreating keeps them
        from bifrost import replay
        db.append_event(self.con, "T1", {"kind": "CREATED"}, "Head", "o1", 5, to_state="S0")
        replay.rebuild(self.con)
        self.bad("INSERT INTO tickets (ticket, snapshot, stage, flags, state_since, version, part_x, part_y) VALUES ('T9','{}',0,'{}',1,1,4,3)")


if __name__ == "__main__":
    unittest.main()
