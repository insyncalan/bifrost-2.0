"""P1-07 and P1-08: the hourly run (bifrost.hourly.main) also runs the ledger self-check once per hour (P1-07) and the queue-age watch (P1-08).
The only alert path the hourly run has is its shadow file (the emit of drift_job); the watch line says 'for the head'. Delivery of that file to a person is NOT built here.
Fixtures: a stub http and a temp ledger. Run: cd engine && python3 -m unittest tests.test_p1_07_08_hourly"""
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from bifrost import dume, hourly, ledger_check
from tests.test_p1_ledger_gateway import env

T0 = 1_795_000_000 - 1_795_000_000 % 3600 + 60       # a minute into an hour
HOUR, MIN = 3600, 60


def http(method, url, headers, data=None):
    if url.endswith("/graphql"):
        return 200, None, {"data": {"user": {"projectV2": {"items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}}}}
    return 200, "e", []


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(prefix="p107-")
        self.addCleanup(self.dir.cleanup)
        d = self.dir.name
        self.ledger, self.drift, self.shadow, self.state = (os.path.join(d, n) for n in ("l.db", "drift.jsonl", "shadow.jsonl", "state.json"))
        self.argv = ["--ledger", self.ledger, "--drift-log", self.drift, "--shadow", self.shadow, "--state", self.state]
        gw = dume.Gateway(self.ledger, now=lambda: T0)
        gw.append(env())
        gw.close()

    def run_it(self, now=T0):
        return hourly.main(self.argv, http=http, env={"BIFROST_GH_TOKEN": "t"}, now=lambda: now)

    def shadow_lines(self):
        return [json.loads(x) for x in open(self.shadow) if x.strip()]

    def alerts(self, word):
        return [l for l in self.shadow_lines() if word in json.dumps(l)]

    def break_row(self):
        con = sqlite3.connect(self.ledger)
        con.execute("UPDATE ticket_state SET stage = 5")
        con.commit()
        con.close()

    def spy(self):
        return mock.patch.object(ledger_check, "selfcheck", wraps=ledger_check.selfcheck)


class SelfCheck(Base):
    def test_a_selfcheck_runs_once_per_hour(self):
        with self.spy() as s:
            self.assertEqual(self.run_it(T0), 0)
            self.run_it(T0 + 30 * MIN)
            self.assertEqual(s.call_count, 1)
            self.run_it(T0 + HOUR)
            self.assertEqual(s.call_count, 2)

    def test_b_code_0_gives_no_alert_and_one_ok_line(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.run_it()
        self.assertEqual(self.alerts("ALERT"), [])
        self.assertEqual([l for l in self.shadow_lines() if l.get("kind") == "SELFCHECK"], [])      # design: the OK line is stdout, the shadow file stays as before
        ok = [l for l in out.getvalue().splitlines() if l.startswith("self-check OK: ")]
        self.assertEqual(len(ok), 1, out.getvalue())

    def test_c_code_1_gives_one_alert_line_told_once_per_problem_set(self):
        self.break_row()
        self.run_it(T0)
        self.run_it(T0 + HOUR)
        got = self.alerts("self-check")
        self.assertEqual([l["kind"] for l in got if l["kind"] == "ALERT"], ["ALERT"], got)
        self.assertIn("ticket 1712", json.dumps(got))
        con = sqlite3.connect(self.ledger)
        con.execute("UPDATE ticket_state SET stage = 6")      # another problem set: told again
        con.commit()
        con.close()
        self.run_it(T0 + 2 * HOUR)
        self.assertEqual(len([l for l in self.alerts("self-check") if l["kind"] == "ALERT"]), 2)

    def test_a2_a_self_check_problem_is_told_again_after_a_clean_hour(self):
        con = sqlite3.connect(self.ledger)
        good = con.execute("SELECT stage FROM ticket_state").fetchall()
        con.close()

        def set_stage(rows):
            c = sqlite3.connect(self.ledger)
            c.execute("UPDATE ticket_state SET stage = ?", (rows,))
            c.commit()
            c.close()

        def told_key():
            return json.load(open(self.state)).get("selfcheck", {}).get("told")

        def count():
            return len([l for l in self.alerts("self-check") if l["kind"] == "ALERT"])

        def pin_key_text():
            want = hashlib.sha256(json.dumps(ledger_check.selfcheck(self.ledger)["lines"]).encode()).hexdigest()
            self.assertEqual(told_key(), want)                                  # state["selfcheck"]["told"] is the full hash of the problem lines
            keys = [l["key"] for l in self.alerts("self-check") if l["kind"] == "ALERT"]
            self.assertEqual(keys, ["selfcheck:" + want[:12]] * count(), keys)  # every ALERT carries exactly selfcheck:<first 12 hex>
        self.assertEqual(len(good), 1, good)
        self.break_row()
        self.run_it(T0)                       # hour 1: problem present, told
        self.assertEqual(count(), 1)
        self.assertEqual(len(told_key() or ""), 64)
        pin_key_text()
        self.run_it(T0 + HOUR)                # hour 2: same problem, told once only
        self.assertEqual(count(), 1)
        set_stage(good[0][0])
        self.run_it(T0 + 2 * HOUR)            # hour 3: clean, the marker is gone and nothing is sent
        self.assertEqual(count(), 1)
        self.assertNotIn("told", json.load(open(self.state))["selfcheck"])
        self.break_row()
        self.run_it(T0 + 3 * HOUR)            # hour 4: the same problem comes back, told again
        self.assertEqual(count(), 2)
        self.assertEqual(len(told_key() or ""), 64)
        pin_key_text()

    def test_d_code_2_is_not_checked_and_never_ok(self):
        with mock.patch.object(ledger_check, "selfcheck", return_value={"code": 2, "lines": ["not checked: the ledger file x is gone"]}):
            self.run_it()
        lines = [l for l in self.shadow_lines() if l.get("kind") == "SELFCHECK"]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0]["line"].startswith("NOT CHECKED: "), lines)
        self.assertNotIn("OK", lines[0]["line"])
        self.assertEqual(self.alerts("ALERT"), [])

    def test_d2_no_ledger_path_is_not_checked_on_stderr_only_and_emits_nothing(self):
        from bifrost import hourly_checks
        sent, said = [], []
        gw = mock.Mock()
        failed = hourly_checks.run(gw, None, {}, T0, sent.append, say=said.append)
        self.assertEqual((sent, said), ([], []))
        self.assertEqual(len(failed), 1, failed)
        self.assertTrue(failed[0].startswith("NOT CHECKED: "), failed)
        self.assertNotIn("OK", failed[0])

    def test_e_the_selfcheck_writes_nothing(self):
        def sha():
            return {n: hashlib.sha256(open(os.path.join(self.dir.name, n), "rb").read()).hexdigest() for n in sorted(os.listdir(self.dir.name)) if n.startswith("l.db")}
        gw = dume.Gateway(self.ledger, now=lambda: T0)
        try:
            before = sha()
            from bifrost import hourly_checks
            hourly_checks.run(gw, self.ledger, {}, T0, lambda o: None)
            self.assertEqual(before, sha())
        finally:
            gw.close()


class Watch(Base):
    def old_item(self):
        e = env(sid="q-old")
        del e["seq"]
        dume.queue_out(self.ledger, e, T0 - 20 * MIN)

    def test_f_an_item_older_than_15_min_gives_one_alert_line_not_repeated_next_hour(self):
        self.old_item()
        with mock.patch.object(dume.Gateway, "replay", lambda self: None):      # keep the item waiting: the queue is not drained in this test
            self.run_it(T0)
            self.run_it(T0 + HOUR)
        got = self.alerts("queue alert")
        self.assertEqual(len(got), 1, got)

    def test_g_a_failed_alert_send_is_retried_next_hour(self):
        self.old_item()
        real, calls = hourly.shadow_sink.Sink.emit, []

        def flaky(sink, o):
            if isinstance(o, str) and "queue alert" in o:
                calls.append(o)
                if len(calls) == 1:
                    raise OSError("send failed")
            return real(sink, o)
        with mock.patch.object(dume.Gateway, "replay", lambda self: None), mock.patch.object(hourly.shadow_sink.Sink, "emit", flaky):
            self.assertEqual(self.run_it(T0), 0)
            self.assertEqual(len(calls), 1)
            self.run_it(T0 + HOUR)
        self.assertEqual(len(calls), 2, calls)
        self.assertEqual(len(self.alerts("queue alert")), 1)

    def alerts_at_age(self, age):
        """Queue one item that has waited `age` seconds at T0, run the hourly checks with the real watch; -> the queue alert lines it sent."""
        from bifrost import hourly_checks
        e = env(sid=f"q-age-{age}")
        del e["seq"]
        dume.queue_out(self.ledger, e, T0 - age)
        sent = []
        gw = dume.Gateway(self.ledger, now=lambda: T0, alert=sent.append)
        try:
            with mock.patch.object(dume.Gateway, "replay", lambda self: None):
                hourly_checks.run(gw, self.ledger, {}, T0, lambda o: None, say=lambda x: None)
        finally:
            gw.close()
        return [x for x in sent if "queue alert" in x]

    def test_h_the_rule_is_above_900_s_age_899_gives_no_alert(self):
        self.assertEqual(self.alerts_at_age(899), [])

    def test_i_exactly_900_s_gives_no_alert(self):
        self.assertEqual(self.alerts_at_age(900), [])

    def test_j_901_s_gives_the_alert(self):
        got = self.alerts_at_age(901)
        self.assertEqual(len(got), 1, got)
        self.assertIn("waiting more than 15 min", got[0])

    def test_k_the_threshold_constant_is_900(self):
        self.assertEqual(dume.QUEUE_ALERT_AGE, 900)

    def queue_item(self, table, sid, age):
        """One pending item in `table` that has waited `age` seconds at T0."""
        e = env(sid=sid)
        del e["seq"]
        con = dume._open(self.ledger)
        try:
            dume._queue(con, table, e, T0 - age)
        finally:
            con.close()

    def set_status(self, table, status):
        con = sqlite3.connect(self.ledger)
        try:
            con.execute(f"UPDATE {table} SET status = ?", (status,))
            con.commit()
        finally:
            con.close()

    def told_rows(self, table):
        con = sqlite3.connect(self.ledger)
        try:
            return con.execute("SELECT queue FROM watch_state WHERE queue = ?", (table,)).fetchall()
        finally:
            con.close()

    def watch_lines(self, now):
        sent = []
        gw = dume.Gateway(self.ledger, now=lambda: now, alert=sent.append)
        try:
            gw.watch(now)
        finally:
            gw.close()
        return [x for x in sent if "queue alert" in x]

    def check_told_once_then_cleared_then_again(self, table):
        self.queue_item(table, f"{table}-first", 901)
        first = self.watch_lines(T0)
        self.assertEqual(len(first), 1, first)
        self.assertIn(f"{table}:", first[0])
        self.assertEqual(len(self.told_rows(table)), 1)
        again = self.watch_lines(T0 + 60)                       # still old: told once, no second alert
        self.assertEqual(again, [], again)
        self.assertEqual(len(self.told_rows(table)), 1)
        self.set_status(table, "sent" if table == "outbox" else "done")                           # drained
        self.assertEqual(self.watch_lines(T0 + 120), [])
        self.assertEqual(self.told_rows(table), [], "the told state is cleared once the queue holds no old item")
        self.queue_item(table, f"{table}-second", 901 + 180)     # a new old item after the drain
        again = self.watch_lines(T0 + 180)
        self.assertEqual(len(again), 1, again)
        self.assertEqual(len(self.told_rows(table)), 1)

    def test_l_outbox_alert_told_once_cleared_after_drain_and_given_again(self):
        self.check_told_once_then_cleared_then_again("outbox")

    def test_m_inbox_alert_told_once_cleared_after_drain_and_given_again(self):
        self.check_told_once_then_cleared_then_again("inbox")


if __name__ == "__main__":
    unittest.main()
