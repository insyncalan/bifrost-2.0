"""Row 2222: tools/notifier_tick.py, one scheduled notifier entry (dry by default). Every handle is a fake: a recording sender, tmp files, a fixed clock. No network, no live KV, no tower."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ENGINE = HERE.parent
sys.path.insert(0, str(ENGINE))
sys.path.insert(0, str(ENGINE.parent / "tools"))
from bifrost import notifier  # noqa: E402
import notifier_tick as tick  # noqa: E402

NOW = 1_800_000_000
SWEEP = ENGINE / "rules" / "sweep.json"
TRANS = ENGINE.parent / "rules" / "transitions.json"
FAILED = {"result": "fail", "reason": "entry", "failing": [{"check": "files", "why": "no Files list"}]}


class Sender:
    def __init__(self, bad=()):
        self.calls, self.bad = [], set(bad)

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        if "*" in self.bad or to in self.bad:
            raise RuntimeError("no route")
        return True

    def plain(self):
        return [c for c in self.calls if not c[2].startswith("DIGEST:") and ":ESC:" not in c[2]]

    def digests(self):
        return [c for c in self.calls if c[2].startswith("DIGEST:") and ":ESC:" not in c[2]]


class T(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def f(self, name, data):
        p = os.path.join(self.d, name)
        with open(p, "w") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))
        return p

    def run_tick(self, rows=None, checks=None, jobs=None, events=None, sender=None, live=True, now=NOW, sweep=None, extra=()):
        argv = ["--sweep", sweep or str(SWEEP), "--transitions", str(TRANS), "--outbox", os.path.join(self.d, "outbox.db")]
        for flag, name, val in (("--rows", "rows.json", rows), ("--checks", "checks.json", checks), ("--jobs", "jobs.json", jobs), ("--events", "events.json", events)):
            if val is not None:
                argv += [flag, self.f(name, val)]
        if live:
            argv += ["--send", "--requester", "notifier-test"]
        argv += list(extra)
        lines = []
        rc = tick.main(argv, out=lines.append, sender=sender, now=lambda: now)
        return rc, lines

    def test_an_entry_fail_sends_once_to_the_lead(self):
        s = Sender()
        rows, checks = {"2301": {"owner": "Stark"}, "2302": {"owner": "Parker"}}, {"2301": FAILED, "2302": {"result": "pass"}}
        rc, _ = self.run_tick(rows=rows, checks=checks, sender=s)
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in s.plain()], ["Stark"])
        self.assertIn("files", s.plain()[0][1])
        self.assertIn("2301", s.plain()[0][1])
        self.run_tick(rows=rows, checks=checks, sender=s)
        self.assertEqual(len(s.plain()), 1)

    def test_make_it_compliant_goes_to_the_kv_owner_or_is_not_checked(self):
        s = Sender()
        rc, lines = self.run_tick(rows={"2310": {"owner": "Parker"}, "2311": {}}, jobs=[{"ticket": "2310", "codes": ["L1", "L3"]}, {"ticket": "2311", "codes": ["L2"]}], sender=s)
        self.assertEqual([c[0] for c in s.plain()], ["Parker"])
        self.assertIn("make it compliant", s.plain()[0][1])
        self.assertIn("L1", s.plain()[0][1])
        self.assertIn("L3", s.plain()[0][1])
        self.assertTrue([x for x in lines if x.startswith("NOT CHECKED") and "2311" in x and "owner" in x])
        self.assertEqual(rc, 1)

    def test_t09_t40_and_build_stopped_escalate_once_each(self):
        s = Sender()
        ev = [{"ticket": "2321", "event": "BUILD_ROUND_LIMIT_HIT"}, {"ticket": "2322", "event": "QA_TIMEOUT"}, {"ticket": "2323", "event": "BUILD_STOPPED"}]
        self.run_tick(events=ev, sender=s)
        self.assertEqual(len(s.plain()), 6)
        self.assertEqual(sorted(c[0] for c in s.plain()), ["Jarvis"] * 3 + ["Wanda"] * 3)
        self.run_tick(events=ev, sender=s)
        self.assertEqual(len(s.plain()), 6)

    def test_the_daily_digest_sends_once_and_an_empty_day_sends_nothing(self):
        e = Sender()
        self.run_tick(sender=e)
        self.assertEqual(e.calls, [])
        s = Sender(bad={"Stark"})
        inputs = dict(rows={"2301": {"owner": "Stark"}}, checks={"2301": FAILED})
        self.run_tick(sender=s, **inputs)
        self.assertEqual(len(s.digests()), 1)
        self.assertEqual(s.digests()[0][0], "Jarvis")
        self.assertIn("2301", s.digests()[0][1])
        self.run_tick(sender=s, **inputs)
        self.assertEqual(len(s.digests()), 1)

    def test_a_failed_send_escalates_and_is_retried(self):
        rows, checks = {"2301": {"owner": "Stark"}}, {"2301": FAILED}
        s = Sender(bad={"Stark"})
        rc, _ = self.run_tick(rows=rows, checks=checks, sender=s)
        esc = [c for c in s.calls if ":ESC:" in c[2]]
        self.assertEqual(sorted(c[0] for c in esc), ["Jarvis", "Wanda"])
        self.assertTrue(all("send failed" in c[1] for c in esc))
        self.assertEqual(rc, 1)
        good = Sender()
        self.run_tick(rows=rows, checks=checks, sender=good)
        self.assertEqual([c[0] for c in good.plain()], ["Stark"])
        dead = Sender(bad={"*"})
        rc, lines = self.run_tick(rows={"2399": {"owner": "Stark"}}, checks={"2399": FAILED}, sender=dead)
        self.assertEqual(rc, 2)
        self.assertTrue([x for x in lines if "escalation failed" in x])

    def test_hostile_flag_input_is_cleaned_or_not_checked(self):
        s = Sender()
        calls = [
            dict(events=[{"ticket": "12\n34", "event": "QA_TIMEOUT"}]),
            dict(rows={"2320": {"owner": ["a", "b"]}}, checks={"2320": FAILED}),
            dict(rows={"2321": {"owner": "   "}}, checks={"2321": FAILED}),
            dict(rows={"2322": {"owner": "Stark"}}, checks={"2322": {"result": "fail", "failing": [{"check": "files", "why": "x" * 100000}]}}),
            dict(checks="[1, 2]", rows="[3]", events="\"text\"", jobs="{\"a\": 1}"),
        ]
        for c in calls:
            rc, lines = self.run_tick(sender=s, **c)
            self.assertIn(rc, (0, 1))
            self.assertFalse([x for x in lines if "Traceback" in x])
        self.assertEqual([c[0] for c in s.plain()], ["Stark"])
        self.assertLess(len(s.plain()[0][1]), 1000)
        self.assertNotIn("\n", s.plain()[0][1])

    def test_dry_is_default_and_a_failed_outbox_write_keeps_the_old_file(self):
        rows, checks = {"2301": {"owner": "Stark"}}, {"2301": FAILED}
        rc, lines = self.run_tick(rows=rows, checks=checks, live=False)
        self.assertEqual(len([x for x in lines if x.startswith("would send to Stark")]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.d, "outbox.db")))
        lines2 = []
        self.assertEqual(tick.main(["--send"], out=lines2.append, now=lambda: NOW), 2)
        self.assertTrue([x for x in lines2 if "REFUSED" in x])
        self.run_tick(rows=rows, checks=checks, sender=Sender())
        db = os.path.join(self.d, "outbox.db")
        with open(db, "rb") as fh:
            old = fh.read()
        os.chmod(db, 0o444)
        os.chmod(self.d, 0o555)
        self.addCleanup(os.chmod, self.d, 0o755)
        s = Sender()
        patch = mock.patch.object(notifier, "open_outbox", side_effect=sqlite3.OperationalError("attempt to write a readonly database")) if os.access(self.d, os.W_OK) else mock.patch.object(os, "getpid", os.getpid)
        with patch:
            rc, lines = self.run_tick(rows={"2302": {"owner": "Parker"}}, checks={"2302": FAILED}, sender=s)
        os.chmod(self.d, 0o755)
        self.assertEqual(rc, 2)
        self.assertEqual(s.calls, [])
        with open(db, "rb") as fh:
            self.assertEqual(fh.read(), old)

    def test_flags_come_from_the_rule_files_not_the_code(self):
        sw = json.loads(SWEEP.read_text())
        sw["rungs"].append({"stage": 2, "hour": 9, "gather": "build_progress", "act": "measure", "verify": "movement", "action": {"fail": {"event": "NEW_FLAG", "escalate": ["Jarvis"]}}})
        tmp = self.f("sweep-copy.json", sw)
        ev = [{"ticket": "2330", "event": "NEW_FLAG"}]
        s = Sender()
        self.run_tick(events=ev, sender=s, sweep=tmp)
        self.assertEqual([c[0] for c in s.plain()], ["Jarvis"])
        s2 = Sender()
        rc, lines = self.run_tick(events=ev, sender=s2)
        self.assertEqual(s2.calls, [])
        self.assertTrue([x for x in lines if x.startswith("NOT CHECKED") and "NEW_FLAG" in x])
        self.assertEqual(rc, 1)

    def test_only_a_known_row_owner_is_a_recipient(self):
        for bad in ("all", "stark\n", " stark", "Stark ", "Nobody", "Stark x", "st\u00e5rk"):
            s = Sender()
            rc, lines = self.run_tick(rows={"2340": {"owner": bad}}, checks={"2340": FAILED}, sender=s)
            self.assertEqual(s.plain(), [], repr(bad))
            self.assertTrue([x for x in lines if x.startswith("NOT CHECKED") and "2340" in x and "owner" in x], repr(bad))
            self.assertEqual(rc, 1)
        s = Sender()
        self.run_tick(rows={"2341": {"owner": "Stark"}}, checks={"2341": FAILED}, sender=s)
        self.assertEqual([c[0] for c in s.plain()], ["Stark"])

    def test_the_owner_is_matched_in_ascii_lower_case_and_sent_under_the_roster_name(self):
        for o in ("stark", "STARK", "Stark"):
            s = Sender()
            rc, lines = self.run_tick(rows={"2342": {"owner": o}}, checks={"2342": FAILED}, sender=s)
            self.assertEqual([c[0] for c in s.plain()], ["Stark"], repr(o))
            os.remove(os.path.join(self.d, "outbox.db"))

    def test_the_twelve_owner_names_are_stored_in_lower_case_and_sent_capitalised(self):
        self.assertEqual(len(tick.OWNERS), 12)
        self.assertEqual(list(tick.OWNERS), [n.lower() for n in tick.OWNERS])
        for n in tick.OWNERS:
            s = Sender()
            self.run_tick(rows={"2344": {"owner": n.upper()}}, checks={"2344": FAILED}, sender=s)
            self.assertEqual([c[0] for c in s.plain()], [n.capitalize()], n)
            os.remove(os.path.join(self.d, "outbox.db"))

    def test_text_from_the_kv_has_no_backtick_dollar_backslash_or_mention(self):
        hostile = "a`id`: @all $(id) x\\y"
        chk = {"result": "fail", "failing": [{"check": hostile, "why": hostile}]}
        s = Sender()
        self.run_tick(rows={"2345": {"owner": "Stark"}}, checks={"2345": chk}, sender=s)
        self.assertEqual(len(s.plain()), 1)
        for ch in "`$\\@":
            self.assertNotIn(ch, s.plain()[0][1], repr(ch))
        self.assertIn("aid", s.plain()[0][1])
        s = Sender()
        self.run_tick(rows={"2346": {"owner": "Stark"}}, checks={"2346": {"result": "fail", "reason": hostile}}, jobs=[{"ticket": "2346", "codes": [hostile]}], sender=s)
        self.assertTrue(s.plain())
        for c in s.plain():
            for ch in "`$\\@":
                self.assertNotIn(ch, c[1], repr(ch))

    def test_a_non_text_check_or_why_never_prints_as_None(self):
        for chk in ({"result": "fail", "failing": [{"check": 5, "why": None}]}, {"result": "fail", "failing": None, "reason": None}, {"result": "fail", "failing": [{"check": None}]}):
            s = Sender()
            rc, lines = self.run_tick(rows={"2343": {"owner": "Stark"}}, checks={"2343": chk}, sender=s)
            self.assertTrue(s.plain(), repr(chk))
            self.assertNotIn("None", " ".join(c[1] for c in s.plain()), repr(chk))
            os.remove(os.path.join(self.d, "outbox.db"))

    def test_a_sender_result_that_is_not_positive_is_a_failed_send(self):
        for res in (None, False, {"status": "error"}, 0, ""):
            class R(Sender):
                def __call__(self, to, text, key):
                    Sender.__call__(self, to, text, key)
                    return res
            s = Sender()
            s2 = R()
            rc, lines = self.run_tick(rows={"2350": {"owner": "Stark"}}, checks={"2350": FAILED}, sender=s2)
            con = sqlite3.connect(os.path.join(self.d, "outbox.db"))
            st = con.execute("SELECT status FROM outbox WHERE kind = 'NOTIFY'").fetchall()
            con.close()
            self.assertEqual(st, [("pending",)], repr(res))
            self.assertTrue([x for x in lines if "not sent" in x], repr(res))
            self.assertEqual(rc, 2)      # the escalations to Jarvis and Wanda gave the same result
            os.remove(os.path.join(self.d, "outbox.db"))
        for res in (True, "sent", {"status": "sent"}):
            class G(Sender):
                def __call__(self, to, text, key):
                    Sender.__call__(self, to, text, key)
                    return res
            self.assertEqual(self.run_tick(rows={"2351": {"owner": "Stark"}}, checks={"2351": FAILED}, sender=G())[0], 0, repr(res))
            os.remove(os.path.join(self.d, "outbox.db"))

    def test_notifier_send_treats_a_false_or_error_result_as_failed(self):
        for res, want in ((False, False), ({"status": "error"}, False), ({"ok": False}, False), (None, True), (True, True)):
            con = notifier.open_outbox(os.path.join(self.d, "n.db"))
            r = notifier.notify(con, {"ticket": "9", "reason": "r", "lead": "Stark"}, NOW, lambda to, t, k, res=res: res, deadline="d")
            con.close()
            os.remove(os.path.join(self.d, "n.db"))
            self.assertEqual(r["status"], "sent" if want else "failed", repr(res))

    def test_the_make_it_compliant_key_text_is_the_one_of_ready_fix_tick(self):
        import ready_fix_tick
        src = (Path(ready_fix_tick.__file__)).read_text()
        self.assertIn('key="%s" %% job["ticket"]' % tick.MAKE_COMPLIANT_KEY, src)


if __name__ == "__main__":
    unittest.main()
