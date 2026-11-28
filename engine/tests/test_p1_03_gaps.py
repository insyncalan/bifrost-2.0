"""P1-03 gap tests: the event fields of the design (actor, Dubai time, result, evidence, OUTSIDE_PIPELINE, run id and finish time).
What tests.test_p1_ledger_gateway already pins is only the status of a refusal and one full row; these pin the exact reason text of each field, the edges, the stored defaults,
and that a refused envelope writes no event and no ticket row. LIMIT: the built-in fold of bifrost/dume.py, real temp sqlite files, no clock read."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

T0 = 1_795_000_000


def env(seq=1, sid=None, ts=T0, **kw):
    out = {"ticket": "1712", "seq": seq, "source": "engine", "source_id": sid or f"1712-{seq}", "event": {"kind": "TICKET_CREATED"},
           "stage": 0, "actor": "dume-bot", "role": "Engine", "ts": ts}
    out.update(kw)
    return out


class EventFieldGaps(unittest.TestCase):
    def setUp(self):
        from bifrost import dume
        self.dume = dume
        self.dir = tempfile.TemporaryDirectory(prefix="p103-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.gw = dume.Gateway(self.path, now=lambda: T0, alert=lambda m: None)
        self.addCleanup(self.gw.close)

    def q(self, sql, *a):
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        try:
            return con.execute(sql, a).fetchall()
        finally:
            con.close()

    def counts(self):
        return {t: self.q(f"SELECT count(*) c FROM {t}")[0]["c"] for t in ("event_log", "ticket_state", "rejected")}

    def refused(self, e, reason):
        before = self.counts()
        got = self.gw.append(e)
        self.assertEqual(got["status"], "rejected", got)
        self.assertEqual(got["reason"], reason)
        after = self.counts()
        self.assertEqual((after["event_log"], after["ticket_state"]), (before["event_log"], before["ticket_state"]))
        self.assertEqual(after["rejected"], before["rejected"] + 1)
        self.assertEqual(self.q("SELECT reason FROM rejected WHERE id = ?", got["rejected_id"])[0]["reason"], reason)

    def test_each_field_is_refused_with_its_own_reason_text(self):
        self.gw.append(env())
        cases = [
            ({"actor": " "}, "actor is missing (the login)"),
            ({"actor": None}, "actor is missing (the login)"),
            ({"role": "Nobody"}, "role 'Nobody' is not a role"),
            ({"role": None}, "role 'None' is not a role"),
            ({"ts": 0}, "ts is missing or not whole seconds above 0"),
            ({"ts": True}, "ts is missing or not whole seconds above 0"),
            ({"result": "ok"}, "result must be pass, fail or not checked"),
            ({"result": "PASS"}, "result must be pass, fail or not checked"),
            ({"evidence": ""}, "evidence must be text"),
            ({"evidence": 5}, "evidence must be text"),
            ({"run_id": "  "}, "run_id must be text"),
            ({"run_id": 991}, "run_id must be text"),
            ({"finished_ts": 0}, "finished_ts must be whole seconds above 0"),
            ({"finished_ts": 1.5}, "finished_ts must be whole seconds above 0"),
            ({"outside_pipeline": 1}, "outside_pipeline must be true or false"),
            ({"stage": True}, "stage must be a whole number 0 to 7"),
            ({"stage": -1}, "stage must be a whole number 0 to 7"),
            ({"stage": 8}, "stage must be a whole number 0 to 7"),
            ({"head": "C" * 40}, "head must be a full sha (40 hex)"),
            ({"head": "c" * 39}, "head must be a full sha (40 hex)"),
        ]
        for i, (change, reason) in enumerate(cases):
            with self.subTest(change=change):
                self.refused(env(seq=2, sid=f"bad-{i}", **change), reason)

    def test_two_problems_are_listed_together_in_field_order(self):
        self.gw.append(env())
        self.refused(env(seq=2, sid="two", actor="", result="maybe", evidence=""),
                     "actor is missing (the login); result must be pass, fail or not checked; evidence must be text")

    def test_an_unknown_field_is_refused_by_name(self):
        self.gw.append(env())
        self.refused(env(seq=2, sid="extra", signed_by="Engine"), "unknown field 'signed_by'")
        self.refused(env(seq=2, sid="extra2", finished_at=5), "unknown field 'finished_at'")

    def test_the_edges_of_stage_and_the_fields_given_empty_are_accepted(self):
        for i, stage in enumerate((0, 7, None), 1):
            e = env(seq=i, sid=f"s{i}", stage=stage)
            if stage is None:
                del e["stage"]
            self.assertEqual(self.gw.append(e)["status"], "accepted", stage)
        rows = self.q("SELECT stage FROM event_log ORDER BY seq")
        self.assertEqual([r["stage"] for r in rows], [0, 7, None])

    def test_the_fields_not_given_are_stored_empty_and_the_flag_as_zero(self):
        self.gw.append(env())
        r = self.q("SELECT result, evidence, run_id, finished_ts, head, outside_pipeline FROM event_log")[0]
        self.assertEqual(tuple(r), (None, None, None, None, None, 0))
        self.gw.append(env(seq=2, sid="f", outside_pipeline=False))
        self.assertEqual(self.q("SELECT outside_pipeline FROM event_log WHERE seq = 2")[0]["outside_pipeline"], 0)

    def test_the_flag_true_is_stored_as_one_and_comes_back_in_the_envelope(self):
        self.gw.append(env())
        self.gw.append(env(seq=2, sid="o", outside_pipeline=True))
        self.assertEqual(self.q("SELECT outside_pipeline FROM event_log WHERE seq = 2")[0]["outside_pipeline"], 1)
        row = self.q("SELECT * FROM event_log WHERE seq = 2")[0]
        self.assertIs(self.dume._envelope(row)["outside_pipeline"], True)
        first = self.q("SELECT * FROM event_log WHERE seq = 1")[0]
        self.assertNotIn("outside_pipeline", self.dume._envelope(first))

    def test_the_dubai_time_is_made_from_ts_at_the_edges(self):
        self.assertEqual(self.dume.dubai(1), "1970-01-01 04:00:01 +04:00")
        self.assertEqual(self.dume.dubai(1_795_031_999), "2026-11-18 23:59:59 +04:00")      # a second before midnight in Dubai
        self.assertEqual(self.dume.dubai(1_795_032_000), "2026-11-19 00:00:00 +04:00")      # midnight Dubai is 20:00 UTC the day before
        late = self.dume.Gateway(os.path.join(self.dir.name, "late.db"), now=lambda: 1_795_032_000, alert=lambda m: None)
        self.addCleanup(late.close)
        self.assertEqual(late.append(env(ts=1_795_032_000 - 600))["status"], "accepted")
        con = sqlite3.connect(os.path.join(self.dir.name, "late.db"))
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT time_dubai FROM event_log").fetchone()[0], "2026-11-18 23:50:00 +04:00")

    def test_a_date_ahead_is_refused_past_ten_minutes_and_accepted_at_ten(self):
        self.gw.append(env())
        self.assertEqual(self.gw.append(env(seq=2, sid="at-limit", ts=T0 + 600))["status"], "accepted")
        self.refused(env(seq=3, sid="over", ts=T0 + 601), "ts is 601 s in the future (limit 600 s, IR-8)")

    def test_a_check_result_keeps_run_id_and_finish_time_and_a_refused_one_keeps_nothing(self):
        self.gw.append(env())
        ok = env(seq=2, sid="c", result="fail", run_id="run-7", finished_ts=T0 - 5, evidence="log line")
        self.assertEqual(self.gw.append(ok)["status"], "accepted")
        r = self.q("SELECT result, run_id, finished_ts, evidence FROM event_log WHERE seq = 2")[0]
        self.assertEqual(tuple(r), ("fail", "run-7", T0 - 5, "log line"))
        self.refused(env(seq=3, sid="c2", result="fail", run_id="run-8", finished_ts=-3), "finished_ts must be whole seconds above 0")
        self.assertEqual(self.gw.state("1712")["seq"], 2)
        self.assertEqual(self.q("SELECT count(*) c FROM event_log WHERE run_id = 'run-8'")[0]["c"], 0)

    def test_a_refusal_in_the_inbox_is_listed_once_with_the_reason_and_queues_nothing(self):
        fact = env(source="github", sid="g1", actor="")
        del fact["seq"]
        self.assertEqual(self.gw.take_in(fact, T0), "rejected")
        self.assertEqual(self.gw.take_in(fact, T0 + 1), "rejected")
        rows = self.q("SELECT reason FROM rejected")
        self.assertEqual([r["reason"] for r in rows], ["actor is missing (the login)"])
        self.assertEqual(self.q("SELECT count(*) c FROM inbox")[0]["c"], 0)

    def test_an_outbox_order_with_a_bad_field_raises_with_the_reason_and_queues_nothing(self):
        bad = env(sid="o1", result="no")
        del bad["seq"]
        with self.assertRaises(ValueError) as cm:
            self.dume.queue_out(self.path, bad, T0)
        self.assertEqual(str(cm.exception), "result must be pass, fail or not checked")
        self.assertEqual(self.q("SELECT count(*) c FROM outbox")[0]["c"], 0)

    def test_false_and_a_missing_flag_are_the_same_content(self):
        a, b = env(), env(outside_pipeline=False)
        self.assertEqual(self.dume.content_sha(a), self.dume.content_sha(b))
        self.assertNotEqual(self.dume.content_sha(a), self.dume.content_sha(env(outside_pipeline=True)))
        self.assertNotEqual(self.dume.content_sha(env(stage=0)), self.dume.content_sha(env(stage=None)))


if __name__ == "__main__":
    unittest.main()
