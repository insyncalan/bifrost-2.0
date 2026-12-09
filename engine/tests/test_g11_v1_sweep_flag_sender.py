"""G11 V1 row NEW-N11b: tools/sweep_tick.py sends the flag messages of sweep_flags through notifier.notify: dry by default, live only with --send-outbox FILE and --requester ID, the kill switch covers it, ALLOWED stays empty and the KV is never written.
The sender is a fake or the patched ready_fix_tick.wo_sender; no real send, no GitHub, no KV."""
import asyncio
import json
import os
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import ready_fix_tick  # noqa: E402
import sweep_tick  # noqa: E402
from bifrost import controls, notifier, sweep_flags  # noqa: E402

NOW = 1000000
H = 3600
DAY = 86400
TODAY = "1970-01-12"
REASON5 = "sweep flag BUILD_STOPPED: Build hour 5, no movement, the ticket is red"
SUMMARY = "sweep tick visits="


class Guard:
    def __init__(self):
        self.calls = []

    async def write(self, bucket, key, new, **kw):
        self.calls.append((key, new, kw))
        return 2


class Stub:
    def __init__(self, rows):
        self.r, self.guard, self.b, self.by, self.log_path = rows, Guard(), object(), "sweep-tick", None

    def rows(self):
        return self.r

    def failed_lines(self):
        return []

    def get(self, t):
        return (self.r[t], 1) if t in self.r else None

    def _run(self, coro):
        return asyncio.run(coro)

    def close(self):
        pass


class Fake:
    """A sender that records (to, text, key); fail=True raises."""
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        if self.fail:
            raise RuntimeError("down")


def row(stage, **kw):
    return {"stage": stage, "stage_numbering": 2, "entered": 1, "title": "t", **kw}


def read(name, ticket):
    return {"x": 1}


def red(name, ticket, data):
    return False


def green(name, ticket, data):
    return True


# ticket 7 is at Build hour 5: the BUILD_STOPPED rung fails and goes to Jarvis and Wanda
ROWS5 = {"7": row(2, owner="Hawkeye")}
EV5 = {"7": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - 5 * H, "entered": NOW - 5 * H, "written": NOW - 5 * H}]}


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.sd = self.td.name
        open(os.path.join(self.sd, "closed-by-hand.jsonl"), "w").close()      # the feed's list (row 2166): a missing one is NOT CHECKED
        self.addCleanup(self.td.cleanup)
        self.box = os.path.join(self.sd, "flags.sqlite")
        self.lines = []
        self.fake = Fake()
        p = mock.patch.object(ready_fix_tick, "wo_sender", side_effect=self._wo_sender)
        self.wo = p.start()
        self.addCleanup(p.stop)

    def _wo_sender(self, requester, runner=None):
        self.requesters = getattr(self, "requesters", []) + [requester]
        return self.fake

    def go(self, rows, *args, kv=None, **kw):
        self.kv = kv or Stub(rows)
        kw.setdefault("now", NOW)
        kw.setdefault("env", {})
        self.lines.clear()
        return sweep_tick.main(["--state-dir", self.sd, *args], opener=lambda by: self.kv, out=self.lines.append, **kw)

    def live(self, rows=None, *extra, **kw):
        kw.setdefault("gather", read)
        kw.setdefault("verify", red)
        kw.setdefault("events", EV5)
        return self.go(ROWS5 if rows is None else rows, "--send-outbox", self.box, "--requester", "req1", *extra, **kw)

    def outbox(self):
        con = sqlite3.connect(self.box)
        try:
            return con.execute("SELECT idem_key, status, kind FROM outbox ORDER BY id").fetchall()
        finally:
            con.close()

    def flag_lines(self):
        return [ln for ln in self.lines if ln.startswith("sweep flag")]


class Dry(Base):
    def test_dry_run_prints_would_send_lines_and_calls_no_sender(self):
        with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")), mock.patch.object(notifier, "notify", side_effect=AssertionError("notify")):
            rc = self.go(ROWS5, gather=read, verify=red, events=EV5)
        self.assertEqual(rc, 0)
        text = REASON5 + " 7 before the next sweep"
        self.assertEqual(self.flag_lines(), ["sweep flag would send to Jarvis: " + text, "sweep flag would send to Wanda: " + text, "sweep flags messages=2 sent=0 shadow=True"])
        self.assertEqual(self.lines[-1], "sweep tick visits=1 waiting=0 pass=0 fail=1 not_checked=0 would_write=3 shadow=True")
        self.assertEqual(self.lines.index("sweep flags messages=2 sent=0 shadow=True"), len(self.lines) - 2)
        self.wo.assert_not_called()
        self.assertFalse(os.path.exists(self.box))
        rc = self.go(ROWS5, gather=read, verify=green, events=EV5)      # no fail: neither line
        self.assertEqual((rc, self.flag_lines()), (0, []))
        self.assertEqual(self.lines[-1], "sweep tick visits=1 waiting=0 pass=1 fail=0 not_checked=0 would_write=2 shadow=True")

    def test_gather_data_is_recorded_and_a_raising_gather_still_skips_one_ticket(self):
        seen = []
        data = {"flags": [{"flag": "a", "why": "no owner"}], "not_checked": []}

        def gather(name, t):
            if t == "2":
                return None
            if t == "3":
                raise RuntimeError("boom")
            return data

        def messages(rep, rows, d):
            seen.append(dict(d))
            return [], []
        rows = {"1": row(0, entered=NOW - 2 * H), "2": row(0, entered=NOW - 2 * H), "3": row(0, entered=NOW - 2 * H)}
        with mock.patch.object(sweep_flags, "messages", side_effect=messages):
            rc = self.go(rows, gather=gather, verify=red)
        self.assertEqual(seen, [{"1": data}])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 3: gather raised RuntimeError", self.lines)
        self.assertTrue(any(ln.startswith("sweep 1 stage 0 hour 2 rung intake_check fail") for ln in self.lines))
        self.assertTrue(self.lines[-1].startswith(SUMMARY + "3 "))
        # the recorded data reaches the intake message
        rows = {"1": row(0, entered=NOW - 2 * H, owner="Hawkeye")}
        self.go(rows, gather=lambda n, t: data, verify=red)
        want = "sweep flag intake (a) at stage 0: no owner 1 before the next sweep"
        self.assertEqual(self.flag_lines()[0], "sweep flag would send to Hawkeye: " + want)


class Live(Base):
    def test_live_needs_both_flags_and_each_message_is_one_notify(self):
        for args, line in ((("--send-outbox", self.box), "NOT CHECKED: --send-outbox needs --requester"), (("--requester", "req1"), "NOT CHECKED: --requester needs --send-outbox")):
            with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")):
                rc = self.go(ROWS5, *args, gather=read, verify=red, events=EV5)
            self.assertEqual((rc, self.lines), (2, [line]))
        self.assertFalse(os.path.exists(self.box))
        self.wo.assert_not_called()
        calls = []
        real = notifier.notify

        def spy(con, flag, now, sender, deadline=None, key=None):
            calls.append((flag, now, sender, deadline, key))
            return real(con, flag, now, sender, deadline=deadline, key=key)
        with mock.patch.object(notifier, "notify", side_effect=spy):
            rc = self.live()
        self.assertEqual(rc, 0)
        self.assertEqual(self.requesters, ["req1"])
        self.assertEqual([(c[0], c[1], c[3], c[4]) for c in calls], [({"ticket": "7", "reason": REASON5, "lead": to}, NOW, "before the next sweep", "sweep-build-stopped") for to in ("Jarvis", "Wanda")])
        self.assertTrue(all(callable(c[2]) for c in calls))
        self.assertEqual([c[:2] for c in self.fake.calls], [("Jarvis", REASON5 + " 7 before the next sweep"), ("Wanda", REASON5 + " 7 before the next sweep")])
        self.assertEqual(self.outbox(), [("NOTIFY:7:%s:sweep-build-stopped:%s" % (to, TODAY), "sent", "NOTIFY") for to in ("Jarvis", "Wanda")])
        self.assertEqual(self.flag_lines(), ["sweep flags messages=2 sent=2 duplicate=0 failed=0 no_lead=0 invalid=0 shadow=False"])
        self.assertEqual(self.lines[-1], "sweep tick visits=1 waiting=0 pass=0 fail=1 not_checked=0 would_write=3 kv_shadow=True outbox_sent=2")

    def test_kill_switch_stops_the_send_even_without_apply(self):
        for mode in ("file", "env"):
            self.fake.calls.clear()
            kw = {"env": {"BIFROST_SWEEP_OFF": "1"}} if mode == "env" else {}
            if mode == "file":
                Path(self.sd, "sweep-tick.off").write_text("")
            with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")), mock.patch.object(notifier, "notify", side_effect=AssertionError("notify")):
                rc = self.live(**kw)
            self.assertEqual(rc, 0)
            self.assertIn("sweep tick: kill switch set, flags not sent", self.lines)
            would = [ln for ln in self.lines if ln.startswith("sweep flag would send to ")]
            self.assertEqual(len(would), 2)
            self.assertLess(self.lines.index("sweep tick: kill switch set, flags not sent"), self.lines.index(would[0]))
            self.assertEqual(self.fake.calls, [])
            self.assertFalse(os.path.exists(self.box))

    def test_send_writes_nothing_to_the_kv_and_allowed_stays_empty(self):
        self.assertEqual(sweep_tick.ALLOWED, frozenset())
        with mock.patch.object(sweep_tick, "read_json", side_effect=AssertionError("state read")):
            rc = self.live()
        self.assertEqual((rc, self.kv.guard.calls), (0, []))
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(os.listdir(self.sd).count("sweep-state.json"), 0)
        # --apply alone does only its own part: no outbox, no sender
        st = os.path.join(self.sd, "state.json")
        self.fake.calls.clear()
        os.remove(self.box)
        self.go(ROWS5, "--apply", "--state", st, gather=read, verify=red, events=EV5)
        self.assertEqual((self.kv.guard.calls, self.fake.calls, os.path.exists(self.box)), ([], [], False))
        # the same with an explicit --allowed (ALLOWED of the file stays empty): live, and still no outbox and no sender
        self.go(ROWS5, "--apply", "--state", st, "--allowed", "act:baseline", gather=read, verify=red, events=EV5)
        self.assertEqual((self.fake.calls, os.path.exists(self.box)), ([], False))
        # both together: the outbox part still writes nothing to the KV
        self.go(ROWS5, "--apply", "--state", st, "--allowed", "act:baseline", "--send-outbox", self.box, "--requester", "req1", gather=read, verify=red, events=EV5)
        self.assertEqual(self.kv.guard.calls, [])
        self.assertEqual(len(self.fake.calls), 2)


class Dedupe(Base):
    def test_same_day_repeat_and_once_flags_send_nothing_new(self):
        self.live()
        self.assertEqual(len(self.fake.calls), 2)
        self.live()
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(self.flag_lines(), ["sweep flags messages=2 sent=0 duplicate=2 failed=0 no_lead=0 invalid=0 shadow=False"])
        # once: Merged hour 3 gives a message with once true, sent once ever
        rows = {"9": row(5, owner="Hawkeye")}
        ev = {"9": [{"event": "MERGED", "ts": NOW - 3 * H, "entered": NOW - 3 * H, "written": NOW - 3 * H}]}
        self.fake.calls.clear()
        os.remove(self.box)
        self.live(rows, events=ev)
        first = len(self.fake.calls)
        self.assertEqual(first, 2)
        self.live(rows, events=ev, now=NOW + DAY)
        self.assertEqual(len(self.fake.calls), first)
        self.assertIn("sweep flags messages=2 sent=0 duplicate=2 failed=0 no_lead=0 invalid=0 shadow=False", self.lines)
        # a once message whose earlier row is only pending is tried again
        os.remove(self.box)
        self.fake.calls.clear()
        self.fake.fail = True
        self.live(rows, events=ev)
        self.fake.fail = False
        self.fake.calls.clear()
        self.live(rows, events=ev, now=NOW + DAY)
        self.assertEqual([c[0] for c in self.fake.calls], ["Jarvis", "Wanda"])
        self.assertIn("sweep flags messages=2 sent=2 duplicate=0 failed=0 no_lead=0 invalid=0 shadow=False", self.lines)


class Failed(Base):
    def test_failed_send_is_listed_retried_the_same_day_and_old_ones_are_listed(self):
        self.fake.fail = True
        rc = self.live()
        self.assertEqual(rc, 2)
        self.assertIn("sweep flags messages=2 sent=0 duplicate=0 failed=2 no_lead=0 invalid=0 shadow=False", self.lines)
        self.assertIn("NOT CHECKED: ticket 7: flag sweep-build-stopped not sent to Jarvis", self.lines)
        self.assertIn("NOT CHECKED: ticket 7: flag sweep-build-stopped not sent to Wanda", self.lines)
        self.assertEqual({s for _, s, k in self.outbox() if k == "NOTIFY"}, {"pending"})
        # a pending note that is not a sweep note is never resent by this tool
        con = notifier.open_outbox(self.box)
        notifier.notify(con, {"ticket": "5", "reason": "make it compliant", "lead": "Hawkeye"}, NOW, self.fake, deadline="d", key="make-it-compliant-5")
        con.close()
        self.fake.fail = False
        self.fake.calls.clear()
        rc = self.live(verify=green)      # the next run of the same day: nothing fails now, the pending sweep rows go out
        self.assertEqual(sorted(c[0] for c in self.fake.calls), ["Jarvis", "Wanda"])
        self.assertEqual(rc, 0)
        self.assertIn("sweep flags messages=2 sent=2 duplicate=0 failed=0 no_lead=0 invalid=0 shadow=False", self.lines)
        pend = [k for k, s, kind in self.outbox() if s == "pending" and kind == "NOTIFY"]
        self.assertEqual(len(pend), 1)
        self.assertIn("make-it-compliant-5", pend[0])
        # earlier day: listed, not resent
        self.fake.calls.clear()
        rc = self.live(verify=green, now=NOW + DAY)
        self.assertEqual((self.fake.calls, rc), ([], 0))
        self.assertNotIn("NOT CHECKED: 1 sweep notes of an earlier day are still pending", self.lines)      # the compliant note is not a sweep note
        self.fake.fail = True
        self.live(now=NOW + DAY, events={"7": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW + DAY - 5 * H, "entered": NOW + DAY - 5 * H, "written": NOW + DAY - 5 * H}]})
        self.fake.fail = False
        self.fake.calls.clear()
        self.live(verify=green, now=NOW + 2 * DAY)
        self.assertEqual(self.fake.calls, [])
        self.assertIn("NOT CHECKED: 2 sweep notes of an earlier day are still pending", self.lines)
        self.assertEqual(self.lines[-1][:len(SUMMARY)], SUMMARY)

    def test_no_recipient_and_invalid_are_listed_not_dropped(self):
        rows = {"8": row(2)}      # Build hour 1, no owner
        ev = {"8": [{"event": "BUILD_ENTRY_CHECKED", "ts": NOW - H, "entered": NOW - H, "written": NOW - H}]}
        rc = self.live(rows, events=ev)
        self.assertEqual(rc, 2)
        self.assertIn("sweep flags messages=1 sent=0 duplicate=0 failed=0 no_lead=1 invalid=0 shadow=False", self.lines)
        self.assertIn("NOT CHECKED: ticket 8: flag sweep-branch has no recipient", self.lines)
        self.assertEqual(self.fake.calls, [])
        rc = self.go(rows, gather=read, verify=red, events=ev)      # dry: listed too
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 8: flag sweep-branch has no recipient", self.lines)
        self.assertEqual([ln for ln in self.lines if "would send to" in ln], [])
        bad = [{"flag": "x", "ticket": "8", "to": "Hawkeye", "reason": " ", "deadline": "before the next sweep", "key": "sweep-x", "once": False}]
        with mock.patch.object(sweep_flags, "messages", return_value=(bad, [])):
            rc = self.live(rows, events=ev)
        self.assertEqual(rc, 2)
        self.assertIn("sweep flags messages=1 sent=0 duplicate=0 failed=0 no_lead=0 invalid=1 shadow=False", self.lines)
        self.assertIn("NOT CHECKED: ticket 8: flag sweep-x is invalid (a blank reason or deadline)", self.lines)
        self.assertTrue(all(c[0] for c in self.fake.calls))


class Controls(Base):
    def test_held_ticket_and_paused_sweep_send_nothing(self):
        ctl = os.path.join(self.sd, "ctl")
        os.makedirs(ctl)
        Path(ctl, controls.LIVE).write_text("")
        self.fake.fail = True
        self.live()      # a pending note exists for ticket 7
        self.fake.fail = False
        self.fake.calls.clear()
        rows = {"7": row(2, owner="Hawkeye", hold="Jarvis")}
        rc = self.live(rows, "--controls", ctl)
        self.assertEqual((rc, self.fake.calls), (0, []))
        self.assertIn("sweep held: 7", self.lines)
        self.assertEqual(self.flag_lines(), [])
        self.assertEqual({s for _, s, k in self.outbox() if k == "NOTIFY"}, {"pending"})
        Path(ctl, "sweep.pause").write_text(json.dumps({"by": "Wanda", "reason": "test"}))
        with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")):
            rc = self.live(ROWS5, "--controls", ctl)
        self.assertEqual((rc, self.lines), (0, ["sweep paused by Wanda: test"]))
        self.assertEqual(self.fake.calls, [])


class Hostile(Base):
    def one_line(self, path, why=None):
        self.fake.calls.clear()
        res = []
        t = threading.Thread(target=lambda: res.append(self.go(ROWS5, "--send-outbox", path, "--requester", "req1", gather=read, verify=red, events=EV5)), daemon=True)
        t.start()
        t.join(30)
        self.assertFalse(t.is_alive(), "blocked on %s" % path)
        self.assertEqual(res, [2], path)
        mine = [ln for ln in self.lines if ln.startswith("NOT CHECKED: --send-outbox")]
        self.assertEqual(len(mine), 1, (path, self.lines))
        if why:
            self.assertIn(why, mine[0])
        self.assertEqual(self.fake.calls, [])
        self.assertFalse(any("Traceback" in ln for ln in self.lines))

    def test_bad_outbox_paths_and_requester_are_one_line_never_a_traceback(self):
        d = os.path.join(self.sd, "adir")
        os.makedirs(d)
        self.one_line(d, "folder")
        fifo = os.path.join(self.sd, "fifo")
        os.mkfifo(fifo)
        self.one_line(fifo)
        good = os.path.join(self.sd, "good.sqlite")
        notifier.open_outbox(good).close()
        link = os.path.join(self.sd, "link")
        os.symlink(good, link)
        self.one_line(link, "symlink")
        junk = os.path.join(self.sd, "junk")
        Path(junk).write_text("this is not a database " * 50)
        self.one_line(junk)
        self.one_line(os.path.join(self.sd, "nope", "x.sqlite"))
        if os.geteuid() != 0:
            ro = os.path.join(self.sd, "ro")
            os.makedirs(ro)
            os.chmod(ro, 0o500)
            self.addCleanup(os.chmod, ro, 0o700)
            self.one_line(os.path.join(ro, "x.sqlite"))
        locker = sqlite3.connect(good, isolation_level=None)
        locker.execute("BEGIN EXCLUSIVE")
        try:
            self.one_line(good)
        finally:
            locker.execute("ROLLBACK")
            locker.close()
        for bad in ("a\nb", "a\x07b", "x" * 65, ""):
            with mock.patch.object(notifier, "open_outbox", side_effect=AssertionError("opened")):
                rc = self.go(ROWS5, "--send-outbox", self.box, "--requester", bad, gather=read, verify=red, events=EV5)
            self.assertEqual(rc, 1, repr(bad))
            self.assertEqual(len(self.lines), 1)
            self.assertTrue(self.lines[0].startswith("REFUSED: --requester "), self.lines)
        for exc in (KeyboardInterrupt, SystemExit):
            with mock.patch.object(notifier, "notify", side_effect=exc):
                with self.assertRaises(exc):
                    self.live()
        mixed = [{"flag": "x", "ticket": "7", "to": " ", "reason": "r", "deadline": "d", "key": "sweep-x", "once": False}]
        self.fake.calls.clear()
        with mock.patch.object(sweep_flags, "messages", return_value=(mixed, [])):
            self.live()
        self.assertTrue(all(c[0].strip() for c in self.fake.calls))


class Cron(Base):
    def test_print_cron_never_carries_a_send_flag_and_no_notifier_db_literal(self):
        rc = self.go(None, "--print-cron", "--send-outbox", self.box, "--requester", "r")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.lines), 2)
        for ln in self.lines:
            for w in ("--send-outbox", "--requester", "--apply", "--state "):
                self.assertNotIn(w, ln)
        for f in ("tools/sweep_tick.py", "engine/bifrost/sweep_flags.py", "docs/sweep-tick-install.md"):
            self.assertNotIn("notifier.db", (ROOT / f).read_text(), f)
        doc = sweep_tick.__doc__
        self.assertIn("--send-outbox FILE --requester ID", doc)
        self.assertIn("never printed", (ROOT / "docs" / "sweep-tick-install.md").read_text())


class Doc(unittest.TestCase):
    def test_flag_section_exists_and_the_pinned_phrase_stays_once(self):
        doc = (ROOT / "docs" / "sweep-tick-install.md").read_text()
        self.assertEqual(doc.count("a person rules the switch to live"), 1)
        m = re.search(r"^## Flag messages\n(.*?)(?=^## |\Z)", doc, re.S | re.M)
        self.assertIsNotNone(m)
        sec = m.group(1)
        for word in ("escalate", "sweep.json", "owner", "sweep flag would send to", "--send-outbox FILE --requester ID", "sweep-tick.off", "BIFROST_SWEEP_OFF", "3 dry runs", "NOT CHECKED", "intake and branch", "sweep flags messages="):
            self.assertIn(word, sec)
        self.assertTrue(doc.index("## Flag messages") > doc.index("## NOT CHECKED"))      # appended after the existing sections


if __name__ == "__main__":
    unittest.main()
