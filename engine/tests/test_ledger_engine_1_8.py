"""Item 1.8 on the database: events and ticket rows in one transaction, refused events kept in `rejected`, a retried order is a no-op (4.3),
and the rebuild (drop `tickets`, replay `events` through the engine) equals the live table on a long fictional stream."""
import json
import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger  # noqa: E402
import fixtures_engine as fx  # noqa: E402


def load(seed, **kw):
    con = db.migrate(db.connect())
    eng = ledger.default_engine()
    res = Counter()
    for s in fx.make_stream(seed=seed, **kw):
        res[ledger.submit(con, dict(s), eng)["status"]] += 1
    return con, res


def rows(con):
    return [dict(r) for r in con.execute("SELECT * FROM tickets ORDER BY ticket")]


class OnTheDatabase(unittest.TestCase):
    def test_accepted_rejected_and_duplicate_are_all_counted_and_nothing_is_lost(self):
        con, res = load(1)
        self.assertGreater(res["accepted"], 1000)
        self.assertGreater(res["rejected"], 100)
        self.assertGreater(res["duplicate"], 10)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events").fetchone()[0], res["accepted"])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], res["rejected"])
        self.assertEqual(con.execute("SELECT COUNT(DISTINCT ticket) FROM tickets").fetchone()[0], 20)

    def test_every_stage_0_to_8_is_reached_on_the_stream(self):
        seen = Counter()
        for seed in (1, 2, 3):
            con, _ = load(seed)
            seen.update(r["stage"] for r in con.execute("SELECT stage FROM tickets"))
            seen.update(int(r["to_state"][1:]) for r in con.execute("SELECT to_state FROM events"))
        self.assertEqual(set(range(8)) - set(seen), set(), seen)      # eight stages, no hole (fold of old 5 and 6, then the renumber of 24-11)
        self.assertNotIn(8, seen)

    def test_rebuild_equals_the_live_table_over_five_seeds(self):
        for seed in (1, 2, 3, 4, 5):
            with self.subTest(seed=seed):
                con, _ = load(seed)
                live = rows(con)
                ledger.rebuild(con)
                self.assertEqual(rows(con), live)

    def test_the_stage_column_is_the_derived_stage_never_a_typed_one(self):
        con, _ = load(2)
        for r in con.execute("SELECT stage, snapshot FROM tickets"):
            self.assertEqual(ledger.default_engine().derive(json.loads(r["snapshot"]))[0], r["stage"])

    def test_an_edited_stage_column_is_wiped_by_the_rebuild(self):
        con, _ = load(3)
        live = rows(con)
        con.execute("UPDATE tickets SET stage = (stage + 3) % 9")
        self.assertNotEqual(rows(con), live)
        ledger.rebuild(con)
        self.assertEqual(rows(con), live)

    def test_a_retry_of_the_same_order_writes_nothing(self):
        con = db.migrate(db.connect())
        env = dict(ticket="T1", event={"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, signed_by="Head", order_ref="ORD-1", ts=100)
        first = ledger.submit(con, dict(env))
        again = ledger.submit(con, dict(env, ts=200))
        self.assertEqual((first["status"], again["status"]), ("accepted", "duplicate"))
        self.assertEqual(again["seq"], first["seq"])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)

    def test_the_database_also_refuses_a_second_event_for_the_same_order(self):
        con = db.migrate(db.connect())
        con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts) VALUES ('T1','{}','Head','O1',1)")
        with self.assertRaises(Exception):
            con.execute("INSERT INTO events (ticket, event, signed_by, order_ref, ts) VALUES ('T1','{}','Head','O1',2)")

    def test_a_refused_event_leaves_a_reason_and_changes_no_ticket(self):
        con = db.migrate(db.connect())
        ledger.submit(con, dict(ticket="T1", event={"kind": "CREATED", "hash": "v1", "points": ["AP1"]}, signed_by="Head", order_ref="O1", ts=1))
        before = rows(con)
        r = ledger.submit(con, dict(ticket="T1", event={"kind": "DONE_CHECK", "head8": "deadbeef"}, signed_by="Product Manager", order_ref="O2", ts=2))
        self.assertEqual(r["status"], "rejected")
        self.assertIn("nothing is merged", r["reason"])
        self.assertEqual(rows(con), before)
        row = con.execute("SELECT * FROM rejected ORDER BY id DESC LIMIT 1").fetchone()
        self.assertIn("nothing is merged", row["reason"])
        self.assertEqual(json.loads(row["payload"])["event"]["kind"], "DONE_CHECK")

    def test_a_bad_envelope_is_refused_before_the_engine_sees_it(self):
        con = db.migrate(db.connect())
        for env in (dict(ticket="T1", event={"kind": "CREATED"}, signed_by="Wanda", order_ref="O", ts=1),
                    dict(ticket="T1", event={"kind": "CREATED"}, signed_by="Head", order_ref="", ts=1),
                    dict(ticket="T1", event={"kind": "CREATED"}, signed_by="Head", order_ref="O", ts=0)):
            self.assertEqual(ledger.submit(con, env)["status"], "rejected")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], 3)

    def test_the_1_3_columns_are_filled_from_the_state(self):
        from helpers_engine import T
        t = T().reach(8, parts=None)
        con = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(t.log):
            self.assertEqual(ledger.submit(con, dict(ticket="T1", event=ev, signed_by=by, order_ref=f"o{n}", ts=ts))["status"], "accepted")
        r = con.execute("SELECT * FROM tickets WHERE ticket='T1'").fetchone()
        self.assertEqual((r["stage"], r["partial"], r["ticket_hash"], r["points_version"], r["blocked_by"]), (7, 0, "v1", "v1", None))
        self.assertEqual(json.loads(r["merged_in_pr"]), {"AP1": "2100", "AP2": "2100"})
        self.assertEqual(json.loads(r["acceptance_verified_sha"]), {"AP1": "m" * 40, "AP2": "m" * 40})
        # a partial ticket: part 1 of 2 merged, held at Ready to merge
        p = T().reach(7 - 1, parts=(1, 2))
        p.do("Head", {"kind": "MERGED", "head": p.s["pr"]["head"], "merge_sha": "m" * 40})
        con2 = db.migrate(db.connect())
        for n, (by, ev, ts) in enumerate(p.log):
            ledger.submit(con2, dict(ticket="T2", event=ev, signed_by=by, order_ref=f"o{n}", ts=ts))
        r2 = con2.execute("SELECT * FROM tickets WHERE ticket='T2'").fetchone()
        self.assertEqual((r2["stage"], r2["partial"], r2["part_x"], r2["part_y"], r2["follow_up_id"]), (5, 1, 1, 2, "T-next"))
        self.assertIn("PARTIAL 1 of 2", r2["blocked_by"])


class StillAppendOnly(unittest.TestCase):
    def test_the_engine_never_updates_or_deletes_an_event(self):
        con, _ = load(4)
        n = con.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        with self.assertRaises(Exception):
            con.execute("UPDATE events SET signed_by = 'Human' WHERE seq = 1")
        with self.assertRaises(Exception):
            con.execute("DELETE FROM events WHERE seq = 1")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM events").fetchone()[0], n)


if __name__ == "__main__":
    unittest.main()
