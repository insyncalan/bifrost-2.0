"""1792 P0 C3: one send path (AP1, AP2, AP3, AP6) and the replaced callers and digest (AP4, AP5, AP7). The sender is a fake; a live send is NOT CHECKED."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from bifrost import db, notifier, rework

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tower"))
import daily_cut as dc  # noqa: E402

NOW = 1_800_000_000
DL = "DL-1"
FLAG = {"ticket": "1792", "reason": "REASON-X", "lead": "LeadA"}


class Sender:
    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    def __call__(self, to, text, key):
        if to in self.fail:
            raise ConnectionError("down")
        self.sent.append((to, text, key))


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def rows(self, kind=None):
        q = "SELECT ticket, kind, payload, status FROM outbox" + (" WHERE kind = ?" if kind else "")
        return self.con.execute(q, (kind,) if kind else ()).fetchall()


class Send(Base):
    def test_one_flag_makes_one_message_to_the_lead(self):
        s = Sender()
        notifier.notify(self.con, FLAG, NOW, s, deadline="DL-1")
        self.assertEqual(len(s.sent), 1)
        to, text, _ = s.sent[0]
        self.assertEqual(to, "LeadA")
        self.assertIn("REASON-X", text)
        self.assertIn("1792", text)
        self.assertIn("DL-1", text)

    def test_a_repeated_flag_is_not_sent_twice(self):
        s = Sender()
        notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        again = notifier.notify(self.con, dict(FLAG), NOW + 5, s, deadline=DL)
        self.assertEqual(len(s.sent), 1)
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(len(self.rows("NOTIFY")), 1)

    def test_no_lead_sends_no_message(self):
        s = Sender()
        out = notifier.notify(self.con, {"ticket": "1792", "reason": "R"}, NOW, s, deadline=DL)
        self.assertEqual(s.sent, [])
        self.assertEqual(out["status"], "no_lead")


class Ledger(Base):
    def test_every_send_leaves_one_ledger_note(self):
        notifier.notify(self.con, FLAG, NOW, Sender(), deadline=DL)
        rows = self.rows("NOTIFY")
        self.assertEqual(len(rows), 1)
        note = json.loads(rows[0]["payload"])
        self.assertEqual(rows[0]["ticket"], "1792")
        self.assertEqual(note["lead"], "LeadA")
        self.assertEqual(note["reason"], "REASON-X")
        self.assertEqual(rows[0]["status"], "sent")


class Failure(Base):
    def test_a_failed_send_is_escalated(self):
        s = Sender(fail={"LeadA"})
        out = notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(sorted(t for t, _, _ in s.sent), ["Jarvis", "Wanda"])
        self.assertEqual(len(self.rows("NOTIFY_ESCALATION")), 2)
        self.assertEqual([r["status"] for r in self.rows("NOTIFY")], ["pending"])

    def test_a_failed_escalation_stays_pending(self):
        s = Sender(fail={"LeadA", "Jarvis"})
        notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        st = {json.loads(r["payload"])["to"]: r["status"] for r in self.rows("NOTIFY_ESCALATION")}
        self.assertEqual(st, {"Jarvis": "pending", "Wanda": "sent"})


class Replaces(Base):
    def test_the_rework_notice_is_sent(self):
        s = Sender()
        out = rework.send_feature_change(self.con, "1792", "a" * 40, "WHY-Y", NOW, s, deadline=DL)
        self.assertEqual(sorted(t for t, _, _ in s.sent), ["Alan", "Wanda"])
        self.assertTrue(all("WHY-Y" in x and "1792" in x for _, x, _ in s.sent))
        self.assertEqual(out["event"]["type"], "FEATURE_CHANGE_NEEDED")
        self.assertEqual(len(self.rows("NOTIFY")), 2)

    def test_a_failed_cut_reaches_jarvis(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(dc, "STATE", d), \
                mock.patch.object(dc, "main", side_effect=dc.NotChecked("READ-X")), \
                mock.patch.object(dc.os.path, "exists", return_value=True), \
                mock.patch.object(dc.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, mock.patch("builtins.print"):
            dc.cli([])
        self.assertEqual(run.call_count, 1)
        argv = run.call_args[0][0]
        self.assertIn("jarvis", argv)
        self.assertIn("READ-X", argv[-1])


class Digest(Base):
    def test_jarvis_gets_one_digest_a_day(self):
        s = Sender(fail={"LeadA", "LeadB"})
        notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        notifier.notify(self.con, {"ticket": "1793", "reason": "REASON-Z", "lead": "LeadB"}, NOW, s, deadline=DL)
        notifier.notify(self.con, {"ticket": "1794", "reason": "REASON-N"}, NOW, s, deadline=DL)
        s.sent.clear()
        d = Sender()
        notifier.digest(self.con, NOW + 3600, d)
        again = notifier.digest(self.con, NOW + 7200, d)
        self.assertEqual(len(d.sent), 1)
        to, text, _ = d.sent[0]
        self.assertEqual(to, "Jarvis")
        for x in ("1792", "REASON-X", "1793", "REASON-Z", "1794", "REASON-N"):
            self.assertIn(x, text)
        self.assertEqual(again["status"], "duplicate")
        self.assertEqual(len(s.sent) + len(d.sent), 1)   # s was cleared: the only message across both senders is the one digest
        self.assertEqual([t for t, _, _ in d.sent], ["Jarvis"])

    def test_a_day_with_no_escalation_sends_no_digest(self):
        d = Sender()
        self.assertEqual(notifier.digest(self.con, NOW, d)["status"], "empty")
        self.assertEqual(d.sent, [])


class Hostile(Base):
    def test_no_deadline_is_refused(self):
        s = Sender()
        for dl in (None, "", "  "):
            self.assertEqual(notifier.notify(self.con, FLAG, NOW, s, deadline=dl)["status"], "invalid")
        self.assertNotIn("LeadA", [t for t, _, _ in s.sent])   # never sent to the lead; Jarvis and Wanda are told (ruling: refuse and escalate, not silent)
        self.assertEqual(len(self.rows("NOTIFY")), 0)

    def test_empty_or_blank_reason_is_refused_and_escalated(self):
        for bad in ("", "   ", None):
            s = Sender()
            out = notifier.notify(self.con, {"ticket": "1792", "reason": bad, "lead": "LeadA"}, NOW, s, deadline=DL)
            self.assertEqual(out["status"], "invalid")
            self.assertEqual(sorted(t for t, _, _ in s.sent), ["Jarvis", "Wanda"])
        s = Sender()
        self.assertEqual(notifier.notify(self.con, {"ticket": "1792", "lead": "LeadA"}, NOW, s, deadline=DL)["status"], "invalid")

    def test_blank_lead_is_no_lead(self):
        s = Sender()
        self.assertEqual(notifier.notify(self.con, {"ticket": "1792", "reason": "R", "lead": "  "}, NOW, s, deadline=DL)["status"], "no_lead")
        self.assertEqual(s.sent, [])

    def test_a_pending_flag_is_retried_not_duplicate(self):
        down = Sender(fail={"LeadA"})
        notifier.notify(self.con, FLAG, NOW, down, deadline=DL)
        up = Sender()
        out = notifier.notify(self.con, FLAG, NOW + 60, up, deadline=DL)
        self.assertEqual(out["status"], "sent")
        self.assertEqual([t for t, _, _ in up.sent], ["LeadA"])
        self.assertEqual([r["status"] for r in self.rows("NOTIFY")], ["sent"])
        self.assertEqual(notifier.notify(self.con, FLAG, NOW + 90, up, deadline=DL)["status"], "duplicate")
        self.assertEqual(self.con.execute("SELECT attempts FROM outbox WHERE kind = 'NOTIFY'").fetchone()[0], 2)

    def test_a_flag_failing_twice_does_not_resend_a_sent_escalation(self):
        s = Sender(fail={"LeadA"})
        notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        s.sent.clear()
        out = notifier.notify(self.con, FLAG, NOW + 60, s, deadline=DL)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(s.sent, [])

    def test_both_escalation_targets_failing_is_surfaced(self):
        s = Sender(fail={"LeadA", "Jarvis", "Wanda"})
        out = notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["escalated"], [])
        self.assertEqual(sorted(out["escalation_failed"]), ["Jarvis", "Wanda"])
        self.assertEqual({r["status"] for r in self.rows("NOTIFY_ESCALATION")}, {"pending"})

    def test_escalation_text_names_the_failure(self):
        s = Sender(fail={"LeadA"})
        notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        for _, text, _ in s.sent:
            self.assertIn("LeadA", text)
            self.assertIn("send failed", text)
            self.assertIn("REASON-X", text)
        ok = Sender()
        notifier.notify(self.con, {"ticket": "9", "reason": "R9", "lead": "LeadB"}, NOW, ok, deadline=DL)
        self.assertNotIn("send failed", ok.sent[0][1])

    def test_lead_wanda_failing_escalates_to_jarvis(self):
        s = Sender(fail={"Wanda"})
        notifier.notify(self.con, {"ticket": "1", "reason": "R", "lead": "Wanda"}, NOW, s, deadline=DL)
        self.assertIn("Jarvis", [t for t, _, _ in s.sent])

    def test_ledger_write_failure_returns_failed_and_escalates(self):
        s = Sender()
        with mock.patch.object(notifier.ledger, "outbox_put", side_effect=RuntimeError("disk")):
            out = notifier.notify(self.con, FLAG, NOW, s, deadline=DL)
        self.assertEqual(out["status"], "failed")
        self.assertNotIn("LeadA", [t for t, _, _ in s.sent])
        self.assertEqual(sorted(t for t, _, _ in s.sent), ["Jarvis", "Wanda"])

    def test_ledger_update_failure_after_send_does_not_raise(self):
        s = Sender()
        real = self.con
        class Con:
            def execute(self, q, *a):
                if q.startswith("UPDATE outbox"):
                    raise RuntimeError("disk")
                return real.execute(q, *a)
        out = notifier.notify(Con(), FLAG, NOW, s, deadline=DL)
        self.assertEqual(out["status"], "sent")

    def test_rework_ledger_failure_still_tells_alan(self):
        s = Sender()
        calls = {"n": 0}
        real = notifier.ledger.outbox_put
        def flaky(*a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("disk")
            return real(*a, **k)
        with mock.patch.object(notifier.ledger, "outbox_put", side_effect=flaky):
            out = rework.send_feature_change(self.con, "1792", "a" * 40, "WHY-Y", NOW, s, deadline=DL)
        self.assertEqual(out["sent"]["Wanda"], "failed")
        self.assertIn("Alan", [t for t, _, _ in s.sent])

    def test_rework_send_failure_escalates_wanda_notice(self):
        s = Sender(fail={"Wanda"})
        out = rework.send_feature_change(self.con, "1792", "a" * 40, "WHY-Y", NOW, s, deadline=DL)
        self.assertEqual(out["sent"], {"Wanda": "failed", "Alan": "sent"})
        self.assertIn("Jarvis", [t for t, _, _ in s.sent])


class DigestRetry(Base):
    def _seed(self):
        s = Sender(fail={"LeadA"})
        notifier.notify(self.con, FLAG, NOW, s, deadline=DL)

    def test_failed_digest_is_retried_and_escalated(self):
        self._seed()
        bad = Sender(fail={"Jarvis"})
        out = notifier.digest(self.con, NOW + 3600, bad)
        self.assertEqual(out["status"], "failed")
        self.assertEqual([t for t, _, _ in bad.sent], ["Wanda"])
        self.assertIn("send failed", bad.sent[0][1])
        good = Sender()
        again = notifier.digest(self.con, NOW + 7200, good)
        self.assertEqual(again["status"], "sent")
        self.assertEqual([t for t, _, _ in good.sent], ["Jarvis"])
        self.assertEqual(notifier.digest(self.con, NOW + 7300, good)["status"], "duplicate")

    def test_digest_has_no_per_flag_message(self):
        self._seed()
        d = Sender()
        notifier.digest(self.con, NOW + 3600, d)
        self.assertEqual([t for t, _, _ in d.sent], ["Jarvis"])
        self.assertEqual(len(d.sent), 1)
        self.assertNotIn("LeadA", [t for t, _, _ in d.sent])

    def test_digest_leaves_out_a_flag_that_was_sent_ok(self):
        """Parker READ 535 (DoD-7): a flag sent to its lead is not a digest line; only the failed one is."""
        notifier.notify(self.con, {"ticket": "1801", "reason": "REASON-OK", "lead": "LeadB"}, NOW, Sender(), deadline=DL)
        self._seed()
        d = Sender()
        notifier.digest(self.con, NOW + 3600, d)
        self.assertEqual(len(d.sent), 1)
        self.assertNotIn("REASON-OK", d.sent[0][1])
        self.assertNotIn("1801", d.sent[0][1])


class ReadFindings(Base):
    def _seed(self):
        notifier.notify(self.con, FLAG, NOW, Sender(fail={"LeadA"}), deadline=DL)

    def test_a_failed_digest_does_not_resend_wanda_on_retry(self):
        self._seed()
        bad = Sender(fail={"Jarvis"})
        notifier.digest(self.con, NOW + 3600, bad)
        notifier.digest(self.con, NOW + 7200, bad)
        self.assertEqual([t for t, _, _ in bad.sent], ["Wanda"])

    def test_digest_escalation_row_is_not_a_line_next_day(self):
        self._seed()
        notifier.digest(self.con, NOW + 3600, Sender(fail={"Jarvis"}))
        nxt = Sender()
        notifier.digest(self.con, NOW + 86400 + 100, nxt)
        for _, text, _ in nxt.sent:
            self.assertNotIn("digest digest", text)

    def test_ledger_update_failure_after_send_does_not_resend(self):
        real = self.con
        class Con:
            def execute(self, q, *a):
                if q.startswith("UPDATE outbox"):
                    raise RuntimeError("disk")
                return real.execute(q, *a)
        s = Sender()
        con = Con()
        self.assertEqual(notifier.notify(con, FLAG, NOW, s, deadline=DL)["status"], "sent")
        self.assertEqual(notifier.notify(con, FLAG, NOW + 60, s, deadline=DL)["status"], "duplicate")
        self.assertEqual(len(s.sent), 1)

    def test_cut_alert_with_varied_text_sends_once_a_day(self):
        calls = []
        def run(argv, **k):
            calls.append(argv)
            return mock.Mock(returncode=0)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(dc, "STATE", d), \
                mock.patch.object(dc.os.path, "exists", return_value=True), mock.patch.object(dc.subprocess, "run", side_effect=run):
            dc.alert_jarvis("TEXT-ONE", NOW)
            dc.alert_jarvis("TEXT-TWO different", NOW + 3600)
        self.assertEqual(len(calls), 1)

    def test_rework_deadline_is_required(self):
        with self.assertRaises(TypeError):
            rework.send_feature_change(self.con, "1792", "a" * 40, "WHY-Y", NOW, Sender())


class Fix1792Reader(Base):
    def test_queue_alerts_raises_nothing_after_good_send_with_ledger_update_down(self):
        from bifrost import ledger
        real = self.con
        class Con:
            def execute(self, q, *a):
                if q.startswith("UPDATE outbox"):
                    raise RuntimeError("disk")
                return real.execute(q, *a)
        notifier.notify(Con(), FLAG, NOW, Sender(), deadline=DL)
        self.assertEqual(real.execute("SELECT status FROM outbox WHERE kind = 'NOTIFY'").fetchone()[0], 'pending')   # real state: the original stays pending, the marker says it was sent
        self.assertEqual(ledger.queue_alerts(real, NOW + 3600), [])
        self.assertEqual(real.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'NOTIFY_SENT_MARK'").fetchone()[0], 1)   # the marker is there, and raises nothing

    def test_no_lead_row_raises_no_stale_outbox_alert(self):
        """Romanoff READ on #535: a flag without a lead writes a NOTIFY_NOLEAD record that stays pending for the digest; it is not work waiting, so queue_alerts 20 minutes later is empty."""
        from bifrost import ledger
        out = notifier.notify(self.con, {"ticket": "1792", "reason": "R", "lead": ""}, NOW, Sender(), deadline=DL)
        self.assertEqual(out["status"], "no_lead")
        self.assertEqual(self.con.execute("SELECT status FROM outbox WHERE kind = 'NOTIFY_NOLEAD'").fetchone()[0], "pending")
        self.assertEqual(ledger.queue_alerts(self.con, NOW + 1200), [])

    def test_ledger_down_lead_gets_the_message_again(self):
        """Stated limit: if the ledger is down for the update and the marker, the next call sends again."""
        class Dead:
            def execute(self, q, *a):
                if q.startswith("UPDATE outbox") or "NOTIFY_SENT_MARK" in str(a):
                    raise RuntimeError("disk")
                return real.execute(q, *a)
        real = self.con
        orig = notifier.ledger.outbox_put
        def put(con, ticket, kind, *a):
            if kind == "NOTIFY_SENT_MARK":
                raise RuntimeError("disk")
            return orig(con, ticket, kind, *a)
        s = Sender()
        with mock.patch.object(notifier.ledger, "outbox_put", side_effect=put):
            self.assertEqual(notifier.notify(Dead(), FLAG, NOW, s, deadline=DL)["status"], "sent")
            self.assertEqual(notifier.notify(Dead(), FLAG, NOW + 60, s, deadline=DL)["status"], "sent")
        self.assertEqual(len(s.sent), 2)
        self.assertIn("ledger is down", notifier.__doc__)

    def test_explicit_key_dedupes_different_reasons(self):
        s = Sender()
        a = notifier.notify(self.con, dict(FLAG, reason="E-ONE"), NOW, s, deadline=DL, key="stable")
        b = notifier.notify(self.con, dict(FLAG, reason="E-TWO"), NOW + 60, s, deadline=DL, key="stable")
        self.assertEqual((a["status"], b["status"]), ("sent", "duplicate"))
        self.assertEqual(len(s.sent), 1)
        c = notifier.notify(self.con, dict(FLAG, reason="E-TWO"), NOW + 90000, s, deadline=DL, key="stable")
        self.assertEqual(c["status"], "sent")

    def test_default_key_unchanged(self):
        s = Sender()
        notifier.notify(self.con, dict(FLAG, reason="E-ONE"), NOW, s, deadline=DL)
        self.assertEqual(notifier.notify(self.con, dict(FLAG, reason="E-TWO"), NOW + 60, s, deadline=DL)["status"], "sent")

    def _alert(self, d, rc, *texts):
        calls = []
        def run(argv, **k):
            calls.append(argv)
            return mock.Mock(returncode=rc)
        with mock.patch.object(dc, "STATE", d), mock.patch.object(dc.os.path, "exists", return_value=True), mock.patch.object(dc.subprocess, "run", side_effect=run):
            for i, t in enumerate(texts):
                dc.alert_jarvis(t, NOW + 3600 * i)
        return calls

    def test_cut_alert_two_texts_one_message(self):
        with tempfile.TemporaryDirectory() as d:
            calls = self._alert(d, 0, "ERR-ONE", "ERR-TWO different")
        self.assertEqual(len(calls), 1)
        self.assertIn("ERR-ONE", calls[0][-1])

    def test_cut_alert_digest_shows_the_error(self):
        with tempfile.TemporaryDirectory() as d:
            self._alert(d, 1, "ERR-ONE")
            con = notifier.open_outbox(os.path.join(d, "notifier.db"))
            ds = Sender()
            notifier.digest(con, NOW + 7200, ds)
            con.close()
        self.assertTrue(ds.sent and "ERR-ONE" in ds.sent[0][1])
        self.assertNotIn("last release unknown", ds.sent[0][1])


class CutAlert(Base):
    def _run(self, rc=0, exc=None):
        calls = []
        def run(argv, **k):
            calls.append(argv)
            if exc:
                raise exc
            return mock.Mock(returncode=rc)
        return calls, run

    def _cli(self, d, run, exists=True):
        with mock.patch.object(dc, "STATE", d), mock.patch.object(dc, "main", side_effect=dc.NotChecked("READ-X")), \
                mock.patch.object(dc.os.path, "exists", return_value=exists), \
                mock.patch.object(dc.subprocess, "run", side_effect=run), mock.patch("builtins.print"):
            dc.cli([])

    def test_repeat_in_one_day_sends_once(self):
        calls, run = self._run()
        with tempfile.TemporaryDirectory() as d:
            self._cli(d, run)
            self._cli(d, run)
            self.assertTrue(os.path.exists(os.path.join(d, "notifier.db")))
        self.assertEqual(len(calls), 1)

    def test_nonzero_return_is_escalated_to_wanda(self):
        calls, run = self._run(rc=1)
        with tempfile.TemporaryDirectory() as d:
            self._cli(d, run)
        leads = [c[c.index("--lead") + 1] for c in calls]
        self.assertEqual(leads, ["jarvis", "jarvis", "wanda"])

    def test_timeout_and_missing_wo_do_not_escape(self):
        import subprocess as sp
        calls, run = self._run(exc=sp.TimeoutExpired("x", 60))
        with tempfile.TemporaryDirectory() as d:
            self._cli(d, run)
        calls, run = self._run()
        with tempfile.TemporaryDirectory() as d:
            self._cli(d, run, exists=False)
        self.assertEqual(calls, [])

    def test_failed_send_is_retried_next_run(self):
        calls, run = self._run(rc=1)
        ok_calls, ok = self._run()
        with tempfile.TemporaryDirectory() as d:
            self._cli(d, run)
            self._cli(d, ok)
        self.assertEqual(len(ok_calls), 1)


class TheOutboxOnlySchema(unittest.TestCase):
    """AP3 of row 1879: the notifier file has the outbox and no ticket table (ticket-named test; the other cases are in test_notifier_outbox_only.py)."""

    def test_a_new_notifier_db_has_only_the_outbox(self):
        with tempfile.TemporaryDirectory() as d:
            con = notifier.open_outbox(os.path.join(d, "notifier.db"))
            try:
                names = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")}
            finally:
                con.close()
        self.assertEqual(names, {"outbox"})


if __name__ == "__main__":
    unittest.main()
