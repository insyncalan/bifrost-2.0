"""P1-09 gap tests: the code for old engine log versions is deleted from what P1 owns (dume.py, roles.py, migration 0008). The first tests of the row are test_legacy_* in test_p1_ledger_gateway.
They scan for words, refuse one old-shape envelope and look at three tables' columns. These pin what those leave open: the exact refusal text of an old-shape envelope, what the refusal writes
(the rejected row whole, nothing in the ledger, the state, the inbox or the outbox), each old field and each old role refused on its own, the new role list as it is, and the exact columns of the new tables.
Not pinned here (they go with P2, P4 and P11): the old door, the 8-gate machine, the lint's old hash, the importer's MIGRATED."""
import json
import sqlite3
import sys
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

from tests.test_p1_ledger_gateway import Case, env, T0  # noqa: E402

OLD = {"ticket": "1712", "event": {"kind": "CREATED", "hash": "v1", "points": []}, "signed_by": "Head", "order_ref": "o-1", "ts": T0}
OLD_REASON = ("unknown field 'signed_by'; unknown field 'order_ref'; source is missing (the event id is source + source id); source_id is missing (the event id is source + source id); "
              "seq must be the ticket's next sequence number, a whole number from 1; actor is missing (the login); role 'None' is not a role")


class P109Gaps(Case):
    def cols(self, table):
        con = sqlite3.connect(self.path)
        try:
            return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
        finally:
            con.close()

    def test_an_old_shape_envelope_is_refused_with_every_problem_named_in_field_order(self):
        got = self.gw.append(dict(OLD))
        self.assertEqual(got, {"status": "rejected", "reason": OLD_REASON, "rejected_id": 1})

    def test_the_refusal_lists_the_old_envelope_whole_and_writes_nothing_else(self):
        self.gw.append(dict(OLD))
        con = sqlite3.connect(self.path)
        self.addCleanup(con.close)
        rows = con.execute("SELECT ts, ticket, reason, payload FROM rejected").fetchall()
        self.assertEqual(len(rows), 1)
        ts, ticket, reason, payload = rows[0]
        self.assertEqual((ts, ticket, reason), (T0, "1712", OLD_REASON))
        self.assertEqual(json.loads(payload), OLD)
        self.assertEqual(self.counts(), {"event_log": 0, "ticket_state": 0, "rejected": 1, "inbox": 0, "outbox": 0})
        self.assertIsNone(self.gw.state("1712"))
        self.assertEqual(self.gw.last_seq("1712"), 0)

    def test_the_same_old_envelope_sent_twice_is_listed_twice_and_never_becomes_an_event(self):
        a = self.gw.append(dict(OLD))
        b = self.gw.append(dict(OLD))
        self.assertEqual((a["status"], b["status"]), ("rejected", "rejected"))
        self.assertEqual((a["rejected_id"], b["rejected_id"]), (1, 2))
        self.assertEqual(self.n("event_log"), 0)

    def test_each_old_field_on_an_otherwise_good_envelope_is_refused_alone_and_nothing_is_written(self):
        for field in ("order_ref", "signed_by", "from_state", "to_state", "rulesets", "partial", "points_version", "merged_in_pr", "hash"):
            with self.subTest(field=field):
                before = self.counts()
                got = self.gw.append(env(**{field: "x"}))
                self.assertEqual(got["status"], "rejected", got)
                self.assertEqual(got["reason"], f"unknown field '{field}'")
                self.assertEqual(self.n("event_log"), before["event_log"])
                self.assertEqual(self.n("rejected"), before["rejected"] + 1)

    def test_an_old_role_is_refused_by_its_text_and_each_new_role_is_taken(self):
        for old in ("Head", "Product Manager", "FDE", "Human", "Scheduler", "wanda", "head", " Dum-E", ""):
            with self.subTest(role=old):
                got = self.gw.append(env(ticket=f"o-{len(old)}-{old.strip() or 'e'}", role=old))
                self.assertEqual(got["status"], "rejected", got)
                self.assertEqual(got["reason"], f"role {old!r} is not a role")
        self.assertEqual(self.n("event_log"), 0)
        for i, role in enumerate(__import__('bifrost.roles', fromlist=['x']).LEDGER_ROLES):
            with self.subTest(role=role):
                self.assertEqual(self.gw.append(env(ticket=f"n{i}", role=role))["status"], "accepted")

    def test_the_role_list_of_the_new_path_is_exactly_this_one_and_has_no_old_role(self):
        from bifrost import roles
        self.assertEqual(roles.LEDGER_ROLES, ("Alan", "Jarvis", "Wanda", "Builder", "Reader", "Merge specialist", "Dum-E", "Engine", "Sweep", "CI", "Mergify", "GitHub"))
        self.assertFalse(roles.is_ledger_role("Head"))
        self.assertFalse(roles.is_ledger_role("Product Manager"))
        self.assertFalse(roles.is_ledger_role("wanda"))
        self.assertFalse(roles.is_ledger_role(None))
        self.assertFalse(roles.is_ledger_role(["Alan"]))

    def test_stage_8_of_the_old_machine_is_refused_and_stage_7_is_taken(self):
        got = self.gw.append(env(stage=8))
        self.assertEqual((got["status"], got["reason"]), ("rejected", "stage must be a whole number 0 to 7"))
        self.assertEqual(self.n("event_log"), 0)
        self.assertEqual(self.gw.append(env(stage=7))["status"], "accepted")

    def test_the_old_shape_is_refused_at_the_inbox_and_the_outbox_too(self):
        self.assertEqual(self.gw.take_in(dict(OLD)), "rejected")
        self.assertEqual(self.n("inbox"), 0)
        self.assertEqual(self.n("rejected"), 1)
        from bifrost import dume
        with self.assertRaises(ValueError) as cm:
            dume.queue_out(self.path, dict(OLD), T0)
        self.assertIn("signed_by", str(cm.exception))
        self.assertEqual(self.n("outbox"), 0)

    def test_the_new_tables_have_exactly_the_columns_of_the_design_and_none_of_the_old_log(self):
        self.assertEqual(self.cols("event_log"), ["id", "ticket", "seq", "event_id", "source", "source_id", "kind", "body", "stage", "head", "actor", "role", "ts", "time_dubai",
                                                  "result", "evidence", "outside_pipeline", "run_id", "finished_ts", "content_sha", "writer"])
        self.assertEqual(self.cols("ticket_state"), ["ticket", "seq", "stage", "sub_state", "work_state", "state", "since"])
        self.assertEqual(self.cols("inbox"), ["id", "event_id", "payload", "status", "note", "received_ts", "updated_ts"])
        self.assertEqual(self.cols("watch_state"), ["queue", "told_ts"])
        self.assertEqual(tuple(self.cols("event_log")[1:]), self.dume.COLUMNS)

    def test_the_gateway_answers_from_the_new_tables_for_a_ticket_with_events_and_one_without(self):
        self.gw.append(env())
        self.assertEqual(self.n("event_log"), 1)
        self.assertEqual(self.gw.last_seq("1712"), 1)
        self.assertEqual(self.gw.state("1712")["seq"], 1)
        self.assertEqual(self.gw.last_seq("9999"), 0)


    # ---- follow-up pins: the CHECKs of migration 0008 by column name, the cut at 40 characters, a bool is not a whole number ----

    def table_of_migration(self, with_triggers=False):
        """A fresh in-memory database built from the migration FILE itself; the triggers go (they would refuse a bad row first, with other words), so a refusal here is the column's own CHECK."""
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript((ENGINE / "migrations" / "0008_ledger_gateway.sql").read_text(encoding="utf-8"))
        for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
            con.execute(f"DROP TRIGGER {name}")
        return con

    GOOD = {
        "event_log": {"ticket": "1712", "seq": 1, "event_id": "engine:a", "source": "engine", "source_id": "a", "kind": "K", "body": "{}", "stage": 0, "actor": "x", "role": "Engine",
                      "ts": 1, "time_dubai": "t", "result": "pass", "outside_pipeline": 0, "content_sha": "c", "writer": "Dum-E"},
        "ticket_state": {"ticket": "1712", "seq": 1, "stage": 0, "work_state": "active", "state": "{}", "since": 1},
        "inbox": {"event_id": "e", "payload": "{}", "status": "pending", "received_ts": 1, "updated_ts": 1},
        "watch_state": {"queue": "inbox", "told_ts": 1},
    }
    # (table, column) -> values the column's CHECK refuses
    BAD = {
        ("event_log", "ticket"): ["", "   "], ("event_log", "seq"): [0, -1], ("event_log", "body"): ["not json", ""], ("event_log", "stage"): [8, -1],
        ("event_log", "result"): ["maybe", ""], ("event_log", "outside_pipeline"): [2, -1], ("event_log", "writer"): ["Engine", "dum-e"],
        ("event_log", "event_id"): ["engine:b"],
        ("ticket_state", "seq"): [0], ("ticket_state", "stage"): [8, -1], ("ticket_state", "work_state"): ["idle", ""], ("ticket_state", "state"): ["not json"],
        ("inbox", "payload"): ["not json"], ("inbox", "status"): ["open", ""], ("watch_state", "queue"): ["other", ""],
    }

    def put(self, con, table, row):
        con.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))

    def test_each_check_of_migration_0008_refuses_its_column_and_the_good_row_goes_in(self):
        for (table, col), bad in self.BAD.items():
            for value in bad:
                with self.subTest(table=table, column=col, value=value):
                    con = self.table_of_migration()
                    self.put(con, table, self.GOOD[table])
                    con.execute(f"DELETE FROM {table}")
                    with self.assertRaises(sqlite3.IntegrityError) as cm:
                        self.put(con, table, dict(self.GOOD[table], **{col: value}))
                    self.assertIn("CHECK constraint failed", str(cm.exception))
                    self.assertEqual(con.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_the_checks_of_migration_0008_take_the_edges_of_their_ranges(self):
        for table, col, ok in (("event_log", "stage", (0, 7, None)), ("event_log", "result", ("pass", "fail", "not checked", None)), ("event_log", "outside_pipeline", (0, 1)),
                               ("ticket_state", "stage", (0, 7)), ("ticket_state", "work_state", ("active", "hold", "escalated")), ("inbox", "status", ("pending", "done", "rejected")),
                               ("watch_state", "queue", ("inbox", "outbox"))):
            for value in ok:
                with self.subTest(table=table, column=col, value=value):
                    con = self.table_of_migration()
                    self.put(con, table, dict(self.GOOD[table], **{col: value}))
                    self.assertEqual(con.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 1)

    def test_a_long_name_is_cut_to_exactly_40_characters_in_each_refusal_text(self):
        for n in (40, 41, 60):
            name = "u" * n
            kept = "u" * 40
            with self.subTest(n=n, where="unknown field"):
                self.assertEqual(self.gw.append(env(**{name: 1}))["reason"], f"unknown field {kept!r}")
            with self.subTest(n=n, where="role"):
                self.assertEqual(self.gw.append(env(role=name))["reason"], f"role {kept!r} is not a role")
            with self.subTest(n=n, where="writer"):
                self.assertEqual(self.open(writer=name).append(env())["reason"], f"only Dum-E writes the ledger (IR-2): the writer {kept!r} is refused")
            with self.subTest(n=n, where="ticket that holds the event id"):
                self.assertEqual(self.gw.append(env(ticket=name, sid=f"held{n}"))["status"], "accepted")
                got = self.gw.append(env(ticket="other", sid=f"held{n}", seq=1, kind="OTHER"))
                self.assertEqual(got["reason"], f"event id 'engine:held{n}' is already used by TICKET_CREATED (event 1 of ticket {kept}) with other content (IR-3): refused, nothing was written")
            with self.subTest(n=n, where="ticket in a seq conflict"):
                got = self.gw.append(env(ticket=name + "c", seq=3, sid="far"))
                self.assertEqual(got["status"], "conflict")
                self.assertEqual(got["reason"], f"event 'engine:far' of ticket {kept}: seq 3 is not the next one, the last event is 0: nothing was written")
            with self.subTest(n=n, where="board field"):
                self.gw.append(env(ticket=f"b{n}", sid=f"b{n}"))
                got = self.gw.append(env(ticket=f"b{n}", seq=2, sid=f"b{n}-m", kind="BOARD_MIRRORED", event={"kind": "BOARD_MIRRORED", "field": name, "value": "v", "written_ts": T0}))
                self.assertTrue(got["reason"].startswith(f"BOARD_MIRRORED: field {kept!r} is not one of "), got["reason"])

    def test_a_text_of_exactly_40_characters_is_shown_whole_and_41_is_cut_by_one(self):
        self.assertEqual(self.gw.append(env(**{"f" * 40: 1}))["reason"], "unknown field " + repr("f" * 40))
        self.assertEqual(self.gw.append(env(**{"f" * 41: 1}))["reason"], "unknown field " + repr("f" * 40))
        self.assertEqual(self.gw.append(env(role="r" * 39))["reason"], "role " + repr("r" * 39) + " is not a role")

    def test_true_and_false_are_not_whole_numbers_for_seq_stage_ts_and_finished_ts(self):
        """The code today (dume._whole): a bool is refused although True == 1 and False == 0; the number 1 beside it is taken."""
        want = {"seq": "seq must be the ticket's next sequence number, a whole number from 1", "stage": "stage must be a whole number 0 to 7",
                "ts": "ts is missing or not whole seconds above 0", "finished_ts": "finished_ts must be whole seconds above 0"}
        for field, reason in want.items():
            for value in (True, False):
                with self.subTest(field=field, value=value):
                    got = self.gw.append(env(**{field: value}))
                    self.assertEqual((got["status"], got["reason"]), ("rejected", reason))
        self.assertEqual(self.n("event_log"), 0)
        self.assertEqual(self.gw.append(env(finished_ts=1))["status"], "accepted")
        self.assertEqual(self.dume._whole(True), False)
        self.assertEqual(self.dume._whole(False, 0), False)
        self.assertEqual(self.dume._whole(1), True)


if __name__ == "__main__":
    unittest.main()
