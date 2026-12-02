"""Row 1884 AP7: the ready fix escalation text goes to each of ESCALATE_TO once a day through the notifier outbox (notifier.escalate_ready_fix) and the live adapter that calls it."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bifrost import notifier, ready_fix_live as live  # noqa: E402
from test_ready_fix_live import GOOD, Rig, UNFIXABLE, clean_env  # noqa: E402

DAY1 = 1_800_000_000                 # a Dubai day; 20:00 UTC is 00:00 Dubai
MIDNIGHT = (DAY1 // 86400 + 1) * 86400 - 4 * 3600
SHA = "0123456789abcdef" * 4
FAILED = ("READY FIX FAILED: ticket 7 body still fails the Ready template after 1 try and 2 retries. Failing codes: HOLD_TEXT, RISK_X. "
          "The body was left as the last lint-clean version (or unchanged). Nothing was invented. The ticket needs a human edit; it stays in Backlog. Original body kept (sha 01234567).")


class Sender:
    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    def __call__(self, to, text, key):
        if to in self.fail:
            raise RuntimeError("down")
        self.sent.append((to, text))


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.con = notifier.open_outbox(os.path.join(self.d.name, "n.db"))

    def tearDown(self):
        self.con.close()
        self.d.cleanup()

    def rows(self):
        return self.con.execute("SELECT status, attempts FROM outbox ORDER BY id").fetchall()


class Escalate(Base):
    def test_escalation_text_and_targets(self):
        s = Sender()
        r = notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1, s)
        self.assertEqual(r["status"], "sent")
        self.assertEqual(s.sent, [("Jarvis", FAILED), ("Wanda", FAILED)])      # 1 note, 2 recipients
        self.assertEqual([tuple(x) for x in self.rows()], [("sent", 1), ("sent", 1)])

    def test_same_dubai_day_is_a_duplicate_and_the_next_day_sends_again(self):
        s = Sender()
        notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1, s)
        r = notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1 + 60, s)
        self.assertEqual((r["status"], len(s.sent)), ("duplicate", 2))
        first = notifier._day(MIDNIGHT - 1)
        self.assertNotEqual(first, notifier._day(MIDNIGHT))
        s2, c2 = Sender(), self.con
        notifier.escalate_ready_fix(c2, 8, FAILED, MIDNIGHT - 1, s2)
        notifier.escalate_ready_fix(c2, 8, FAILED, MIDNIGHT - 2, s2)
        self.assertEqual(len(s2.sent), 2)
        notifier.escalate_ready_fix(c2, 8, FAILED, MIDNIGHT, s2)
        self.assertEqual(len(s2.sent), 4)

    def test_a_changed_body_with_the_same_codes_sends_once_a_day(self):
        s = Sender()
        t1, t2 = live.escalation_text(7, ["HOLD_TEXT"], "a" * 64), live.escalation_text(7, ["HOLD_TEXT"], "b" * 64)
        self.assertNotEqual(t1, t2)
        notifier.escalate_ready_fix(self.con, 7, t1, DAY1, s)
        notifier.escalate_ready_fix(self.con, 7, t2, DAY1 + 60, s)             # one line added the same day: the same codes
        self.assertEqual(s.sent, [("Jarvis", t1), ("Wanda", t1)])
        notifier.escalate_ready_fix(self.con, 7, live.escalation_text(7, ["HOLD_TEXT", "RISK"], "b" * 64), DAY1 + 90, s)
        self.assertEqual(len(s.sent), 4)                                        # another code list: 2 more
        notifier.escalate_ready_fix(self.con, 7, t2, MIDNIGHT + 86400, s)
        self.assertEqual(len(s.sent), 6)                                        # the next Dubai day: 2 more
        p = Sender(fail=("Wanda",))
        notifier.escalate_ready_fix(self.con, 8, t1, DAY1, p)
        p.fail.clear()
        r = notifier.escalate_ready_fix(self.con, 8, t2, DAY1 + 5, p)           # a pending recipient is still retried
        self.assertEqual((r["status"], [to for to, _ in p.sent]), ("sent", ["Jarvis", "Wanda"]))

    def test_other_ticket_or_other_text_is_its_own_note(self):
        s = Sender()
        notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1, s)
        notifier.escalate_ready_fix(self.con, 9, FAILED, DAY1, s)
        notifier.escalate_ready_fix(self.con, 7, FAILED + " x", DAY1, s)
        self.assertEqual(len(s.sent), 6)

    def test_failed_send_stays_pending_and_only_that_one_is_retried(self):
        s = Sender(fail=("Wanda",))
        r = notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1, s)
        self.assertEqual((r["status"], r["sent"], r["pending"]), ("failed", ["Jarvis"], ["Wanda"]))
        self.assertEqual([tuple(x) for x in self.rows()], [("sent", 1), ("pending", 1)])
        s.fail.clear()
        r = notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1 + 5, s)
        self.assertEqual((r["status"], r["sent"], r["pending"]), ("sent", ["Jarvis", "Wanda"], []))
        self.assertEqual(s.sent, [("Jarvis", FAILED), ("Wanda", FAILED)])        # Jarvis was not sent twice
        self.assertEqual([tuple(x) for x in self.rows()], [("sent", 1), ("sent", 2)])

    def test_a_ledger_error_is_pending_and_sends_nothing(self):
        s = Sender()
        self.con.close()      # every outbox read and write now raises
        r = notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1, s)
        self.assertEqual((r["status"], r["sent"], r["pending"]), ("failed", [], ["Jarvis", "Wanda"]))
        self.assertEqual(s.sent, [])
        self.con = notifier.open_outbox(os.path.join(self.d.name, "n.db"))      # for tearDown

    def test_no_table_beyond_the_outbox(self):
        tabs = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        notifier.escalate_ready_fix(self.con, 7, FAILED, DAY1, Sender())
        tabs2 = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual((tabs, tabs2), ({"outbox"}, {"outbox"}))


class Text(unittest.TestCase):
    def test_failed_text_has_codes_joined_and_sha8(self):
        self.assertEqual(live.escalation_text(7, ["HOLD_TEXT", "RISK_X"], SHA), FAILED)

    def test_missing_fact_gives_the_not_checked_text(self):
        self.assertEqual(live.escalation_text(7, ["CASE_TEST"], SHA), "READY FIX NOT CHECKED: ticket 7: no test name for a case. Needs the owner to supply it.")
        t = live.escalation_text(7, ["SIZE", "HOLD_TEXT", "CASES_COUNT"], SHA)
        self.assertTrue(t.startswith("READY FIX NOT CHECKED: ticket 7: no valid size; the number of test cases is not allowed."), t)
        self.assertNotIn("FAILED", t)


    def test_missing_risk_and_the_case_number_are_named(self):
        no_risk = GOOD.replace("Risk: none\n", "")
        r = Rig(no_risk)
        calls = []
        r.live.notify = lambda tk, text: (calls.append(text), {"status": "sent", "sent": [], "pending": []})[1]
        with clean_env():
            r.drive({"7": r.tk(no_risk, stamp="none")})
        self.assertEqual(calls, ["READY FIX NOT CHECKED: ticket 7: no valid risk. Needs the owner to supply it."])
        one = GOOD.replace("3. case 3 is true | test: tests/test_x.py::test_case_3", "3. case 3 is true")
        two = one.replace("5. case 5 is true | test: tests/test_x.py::test_case_5", "5. case 5 is true")
        self.assertEqual(live.escalation_text(7, ["CASE_TEST"], SHA, one), "READY FIX NOT CHECKED: ticket 7: no test name for case 3. Needs the owner to supply it.")
        self.assertEqual(live.escalation_text(7, ["CASE_TEST"], SHA, two), "READY FIX NOT CHECKED: ticket 7: no test name for case 3; no test name for case 5. Needs the owner to supply it.")
        self.assertEqual(live.escalation_text(7, ["CASE_TEST"], SHA), "READY FIX NOT CHECKED: ticket 7: no test name for a case. Needs the owner to supply it.")


class Adapter(Base):
    def ad(self):
        return live.Adapters(None, None, None, "sweep", lambda: 1)

    def test_strict_bool_pending_is_false(self):
        s, a = Sender(fail=("Wanda",)), self.ad()
        n = lambda tk, text: notifier.escalate_ready_fix(self.con, tk, text, DAY1, s)
        self.assertIs(a.escalate_note(7, ["HOLD_TEXT"], SHA, n), False)
        s.fail.clear()
        self.assertIs(a.escalate_note(7, ["HOLD_TEXT"], SHA, n), True)
        self.assertIs(a.escalate_note(7, ["HOLD_TEXT"], SHA, n), True)      # duplicate counts
        self.assertEqual(len(s.sent), 2)

    def test_raise_or_bad_answer_is_false(self):
        a = self.ad()

        def boom(tk, text):
            raise RuntimeError("x")
        self.assertIs(a.escalate_note(7, ["X"], SHA, boom), False)
        self.assertIs(a.escalate_note(7, ["X"], SHA, lambda tk, text: None), False)

    def test_live_fix_uses_notify_and_without_it_keeps_the_job(self):
        calls = []
        r = Rig(UNFIXABLE)
        r.live.notify = lambda tk, text: (calls.append(text), {"status": "sent", "sent": [], "pending": []})[1]
        with clean_env():
            rep = r.drive({"7": r.tk(UNFIXABLE, stamp="none")})
        self.assertEqual(rep["fixes"][0]["outcome"], "escalated")
        self.assertEqual(r.sent, [])
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("READY FIX NOT CHECKED: ticket 7: "), calls[0])
        r2 = Rig(UNFIXABLE)
        with clean_env():
            r2.drive({"7": r2.tk(UNFIXABLE, stamp="none")})
        self.assertEqual(len(r2.sent), 1)      # notify None: the one job to the lead as before

    def test_live_fix_pending_note_is_not_marked_escalated(self):
        r = Rig(UNFIXABLE)
        r.live.notify = lambda tk, text: {"status": "failed", "sent": ["a"], "pending": ["b"]}
        with clean_env():
            rep = r.drive({"7": r.tk(UNFIXABLE, stamp="none")})
        self.assertNotEqual(rep["fixes"][0]["outcome"], "escalated")
        self.assertNotIn("escalated_sha", r.live.state["7"])


if __name__ == "__main__":
    unittest.main()
