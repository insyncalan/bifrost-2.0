"""Row 2165 (Bifrost 2.0 defect): tools/pickup_tick_run.py lost a failed builder order for good and could leave a partial or NaN line in pickup-tick-runs.jsonl.
Now: a failed order is kept in DIR/pickup-tick-pending-orders.json and re-sent at the next live tick; the log line is written whole (a short write is cut back, a file with a fragment or a NaN is refused as NOT CHECKED);
a sender answer that is not exactly True (or a dict with ok exactly True) is not sent: None, 1, text, NaN, {} included (tower_sender returns True); SystemExit and KeyboardInterrupt propagate and keep the unsent orders pending.
Stub senders and tmp dirs only; no network, no KV, no live tower."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "engine"))

NOW = datetime.datetime(2026, 12, 7, 10, 0, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
HEAD = "ab" * 20
PENDING = "pickup-tick-pending-orders.json"
LOG = "pickup-tick-runs.jsonl"


def tool():
    import pickup_tick_run
    return pickup_tick_run


def moved_row(t, frm=1):
    return {"ticket": t, "action": "pick", "branch": "row-%s" % t, "moved": {"from": frm, "to": 2, "applied": True, "rev": 7}}


class Sender:
    def __init__(self, fail_for=(), ret=True, exc=None):
        self.sent, self.fail_for, self.ret, self.exc = [], set(fail_for), ret, exc

    def __call__(self, to, text, key):
        if to in self.fail_for:
            raise RuntimeError("send returned 1")
        if self.exc is not None:
            raise self.exc
        self.sent.append((to, key))
        return self.ret


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.queue = self.write("queue.json", ["1", "2", "3"])
        self.claims = self.write("claims.json", {"1": ["Ann"], "2": ["Bob"], "3": ["Cy"]})
        self.repos = self.write("repos.json", {"1": "code", "2": "code", "3": "code"})      # row 2169 (main): no default repo, a title is needed, row 2162: --builders names the known leads
        self.heads = self.write("heads.json", {"code": HEAD})
        self.titles = self.write("titles.json", {"1": "Row one", "2": "Row two", "3": "Row three"})
        self.builders = self.write("builders.json", ["Ann", "Bob", "Cy"])
        self.out = []

    def write(self, name, value):
        p = os.path.join(self._t.name, name)
        with open(p, "w") as f:
            f.write(value if isinstance(value, str) else json.dumps(value))
        return p

    def seed_clean(self):
        with open(os.path.join(self.state, LOG), "w") as f:
            for _ in range(3):
                f.write(json.dumps({"ts": "2026-12-07 09:00", "mode": "dry", "rc": 0, "clean": True}) + "\n")

    def tick(self, rows, notify, apply=True):
        have = {r.get("ticket") for r in rows if isinstance(r, dict)}      # row 2201 (main): fewer rows than the queue is NOT CHECKED, so each queue ticket without a row gets a decided skip row
        rows = list(rows) + [{"ticket": t, "action": "skip", "skipped": "not picked: no free slot (limit 8)"} for t in ("1", "2", "3") if t not in have]
        doc = json.dumps({"head": HEAD, "rows": rows})
        a = ["--state-dir", self.state, "--checkout", "/x/co", "--queue", self.queue, "--quote", "pickup, as relayed", "--claims", self.claims,
             "--repos", self.repos, "--heads", self.heads, "--titles", self.titles, "--builders", self.builders]
        if apply:
            a.append("--apply")
        return tool().main(a, run=lambda argv, timeout, env: (0, doc), now=NOW, out=self.out.append, notify=notify)

    def pending(self):
        p = os.path.join(self.state, PENDING)
        if not os.path.exists(p):
            return {}
        with open(p) as f:
            return json.load(f)

    def log_lines(self):
        with open(os.path.join(self.state, LOG), "rb") as f:
            return f.read().split(b"\n")


class Resend(Base):
    def test_a_failed_order_is_resent_at_the_next_tick(self):      # AP1: 3 rows, 1 failed, second tick sends 1 order
        rows = [moved_row("1"), moved_row("2"), moved_row("3")]
        s1 = Sender(fail_for=["Bob"])
        self.tick(rows, s1)
        self.assertEqual([k for _, k in s1.sent], ["builder-order:1:row-1", "builder-order:3:row-3"])
        self.assertEqual(sorted(self.pending()), ["2"])
        self.assertTrue(any("NOT CHECKED: builder order not sent for row 2" in x for x in self.out))
        self.out.clear()
        s2 = Sender()
        self.tick([{"ticket": "1", "action": "skip"}, {"ticket": "2", "action": "pick", "moved": {"from": 2, "to": 2, "applied": True, "rev": 7, "noop": True}}], s2)
        self.assertEqual(s2.sent, [("Bob", "builder-order:2:row-2")])
        self.assertEqual(self.pending(), {})
        self.out.clear()
        s3 = Sender()
        self.tick([], s3)
        self.assertEqual(s3.sent, [])      # sent once it succeeded: not again

    def test_a_row_that_left_stage_2_is_dropped_and_a_dry_tick_sends_nothing(self):
        self.tick([moved_row("2")], Sender(fail_for=["Bob"]))
        self.assertEqual(sorted(self.pending()), ["2"])
        s = Sender()
        self.tick([], s, apply=False)
        self.assertEqual(s.sent, [])
        self.assertEqual(sorted(self.pending()), ["2"])      # a dry tick does not touch it
        r = moved_row("2", frm=2)
        r["moved"]["to"] = 3
        self.tick([r], s)      # the row moved on from stage 2
        self.assertEqual(s.sent, [])
        self.assertEqual(self.pending(), {})


class LogWhole(Base):
    def test_the_log_line_is_written_whole(self):      # AP2: 1 short write, 0 unparsable lines, 1 NaN refused
        real = os.write
        calls = []

        def short(fd, data):
            calls.append(len(data))
            return real(fd, data[:10]) if len(calls) == 1 else real(fd, data)
        with unittest.mock.patch("pickup_tick_run.os.write", short):
            rc1 = self.tick([], None, apply=False)
        self.assertEqual(rc1, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log") for x in self.out))
        rc2 = self.tick([], None, apply=False)
        self.assertEqual(rc2, 0)
        lines = [x for x in self.log_lines() if x]
        self.assertEqual(len(lines), 1)
        for ln in lines:
            json.loads(ln.decode())      # no unparsable line
        # a file that does not end with a newline is refused with NOT CHECKED
        with open(os.path.join(self.state, LOG), "ab") as f:
            f.write(b'{"ts": "x"')
        self.out.clear()
        self.assertEqual(self.tick([], None, apply=False), 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: run log") for x in self.out))
        # NaN is refused, the file is unchanged
        with open(os.path.join(self.state, LOG), "rb") as f:
            before = f.read()
        os.remove(os.path.join(self.state, LOG))
        a = type("A", (), {"state_dir": self.state})()
        self.assertFalse(tool().log_line(a, {"ts": "x", "rc": float("nan")}))
        p = os.path.join(self.state, LOG)
        if os.path.exists(p):
            with open(p, "rb") as f:
                self.assertNotIn(b"NaN", f.read())
        self.assertTrue(before)


class SenderReturn(Base):
    def test_a_falsy_or_error_sender_return_is_not_sent(self):      # AP3: 2 returns (False, ERROR), 2 not sent
        for ret in (False, "ERROR: failed"):
            with self.subTest(ret=ret):
                self.out.clear()
                for f in os.listdir(self.state):
                    os.remove(os.path.join(self.state, f))
                s = Sender(ret=ret)
                self.tick([moved_row("1")], s)
                self.assertFalse(any(x.startswith("SENT") for x in self.out), self.out)
                self.assertTrue(any("NOT CHECKED: builder order not sent for row 1" in x for x in self.out), self.out)
                self.assertEqual(sorted(self.pending()), ["1"])

    def test_none_is_not_sent(self):      # row 2165 fifth read: a None answer is NOT sent (strict sent_ok); tower_sender returns True
        self.tick([moved_row("1")], Sender(ret=None))
        self.assertFalse(any(x.startswith("SENT") for x in self.out))
        self.assertEqual(sorted(self.pending()), ["1"])


class Interrupts(Base):
    def test_interrupts_propagate_as_documented(self):      # AP4: 2 exceptions, the run stops
        for exc in (SystemExit(3), KeyboardInterrupt()):
            with self.subTest(exc=type(exc).__name__):
                for f in os.listdir(self.state):
                    os.remove(os.path.join(self.state, f))
                s = Sender(exc=exc)
                with self.assertRaises(type(exc)):
                    self.tick([moved_row("1"), moved_row("2")], s)
                self.assertEqual(s.sent, [])      # the run stopped: row 2 was not tried
                self.assertEqual(sorted(self.pending()), ["1", "2"])      # nothing is lost: both stay for the next tick
        self.assertNotIn("never raises", tool().signal_builders.__doc__)


class SecondRead(Base):
    def put_pending(self, text):
        with open(os.path.join(self.state, PENDING), "w") as f:
            f.write(text if isinstance(text, str) else json.dumps(text))

    def good(self, owner="Bob", t="2"):
        return {"owner": owner, "msg": "m", "key": "builder-order:%s:row-%s" % (t, t)}

    def test_a_corrupt_pending_file_does_not_lose_a_new_order(self):      # finding 1
        self.put_pending("{bad")
        s = Sender()
        self.tick([moved_row("1")], s)
        self.assertEqual(s.sent, [("Ann", "builder-order:1:row-1")])
        self.assertEqual(len([x for x in self.out if "NOT CHECKED" in x]), 1)
        self.assertTrue(os.path.exists(os.path.join(self.state, PENDING + ".corrupt")))
        self.out.clear()
        self.tick([], Sender())
        self.assertFalse([x for x in self.out if "NOT CHECKED" in x and "pending" in x])      # said once, healed

    def test_a_malformed_pending_entry_is_reported(self):      # finding 2
        self.put_pending({"9": {"owner": "Cy", "msg": "m"}, "2": self.good()})
        s = Sender()
        self.tick([], s)
        self.assertEqual(s.sent, [("Bob", "builder-order:2:row-2")])
        self.assertTrue(any("NOT CHECKED" in x and "9" in x for x in self.out))

    def test_a_failed_final_write_is_said(self):      # finding 3
        t = tool()
        real = t.write_pending
        n = []

        def w(a, pend):
            n.append(1)
            return False if len(n) == 2 else real(a, pend)
        with unittest.mock.patch("pickup_tick_run.write_pending", w):
            self.tick([moved_row("1")], Sender())
        self.assertTrue(any("NOT CHECKED: pending builder orders not written" in x and "again" in x for x in self.out))

    def test_a_pending_order_with_a_bad_owner_is_not_sent(self):      # finding 4
        self.put_pending({"9": self.good("cap\nX", "9"), "8": self.good(" cap", "8")})
        s = Sender()
        self.tick([], s)
        self.assertEqual(s.sent, [])
        self.assertEqual(len([x for x in self.out if "NOT CHECKED: builder order not sent" in x]), 2)


class ThirdRead(Base):
    def test_a_failure_dict_is_not_sent(self):      # 2 returns ({"error"}, {"ok": False}), 2 not sent
        for ret in ({"error": "x"}, {"ok": False}):
            with self.subTest(ret=ret):
                self.out.clear()
                for f in os.listdir(self.state):
                    os.remove(os.path.join(self.state, f))
                self.tick([moved_row("1")], Sender(ret=ret))
                self.assertFalse(any(x.startswith("SENT") for x in self.out), self.out)
                self.assertEqual(sorted(self.pending()), ["1"])

    def test_an_ok_dict_is_sent(self):      # 1 return {"ok": True}
        self.tick([moved_row("1")], Sender(ret={"ok": True}))
        self.assertTrue(any(x.startswith("SENT builder order for row 1") for x in self.out), self.out)

    def test_a_pending_path_that_is_a_folder_or_link_does_not_lose_a_new_order(self):      # 2 kinds, 2 orders sent
        for kind in ("dir", "link"):
            with self.subTest(kind=kind):
                self.out.clear()
                p = os.path.join(self.state, PENDING)
                if os.path.lexists(p):
                    if os.path.isdir(p) and not os.path.islink(p):
                        os.rmdir(p)
                    else:
                        os.remove(p)
                if kind == "dir":
                    os.mkdir(p)
                else:
                    os.symlink(self.claims, p)
                s = Sender()
                self.tick([moved_row("1")], s)
                self.assertEqual(s.sent, [("Ann", "builder-order:1:row-1")], self.out)
                self.assertTrue(any("NOT CHECKED" in x for x in self.out), self.out)


class FourthRead(Base):
    def put_pending(self, d):
        with open(os.path.join(self.state, PENDING), "w") as f:
            json.dump(d, f)

    def test_a_failed_live_send_ends_the_tick_with_exit_2(self):      # item 2: 1 failed send, rc 2, the run line says exit=2
        rc = self.tick([moved_row("1")], Sender(fail_for=["Ann"]))
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("pickup-tick-run ") and x.endswith("exit=2") for x in self.out), self.out)

    def test_a_sent_order_keeps_exit_0_and_a_dry_tick_too(self):
        self.assertEqual(self.tick([moved_row("1")], Sender()), 0)
        self.assertEqual(self.tick([moved_row("1")], Sender(), apply=False), 0)

    def test_a_pending_fifo_does_not_hang_or_lose_a_new_order(self):      # item 3: 1 FIFO, 1 order sent
        p = os.path.join(self.state, PENDING)
        os.mkfifo(p)
        s = Sender()
        self.tick([moved_row("1")], s)
        self.assertEqual(s.sent, [("Ann", "builder-order:1:row-1")], self.out)
        self.assertTrue(any("NOT CHECKED" in x for x in self.out), self.out)

    def test_a_crash_after_a_send_sends_again_at_least_once(self):      # item 4: the documented LIMIT, 2 sends of the same key
        t = tool()
        real = t.write_pending
        n = []

        def w(a, pend):      # the process dies after the send: the final write never happens
            n.append(1)
            return False if len(n) == 2 else real(a, pend)
        s = Sender()
        with unittest.mock.patch("pickup_tick_run.write_pending", w):
            self.tick([moved_row("1")], s)
        self.tick([], s)
        self.assertEqual(s.sent, [("Ann", "builder-order:1:row-1")] * 2)      # at-least-once, not exactly-once
        self.assertIn("at-least-once", t.signal_builders.__doc__)

    def test_both_writes_failing_is_exit_2_and_names_the_lost_order(self):      # item 5a: 1 lost order named
        with unittest.mock.patch("pickup_tick_run.write_pending", lambda a, pend: False):
            rc = self.tick([moved_row("1")], Sender(fail_for=["Ann"]))
        self.assertEqual(rc, 2)
        self.assertTrue(any("LOST" in x and "1 to Ann" in x for x in self.out), self.out)

    def test_both_writes_failing_but_the_order_sent_is_not_lost(self):
        with unittest.mock.patch("pickup_tick_run.write_pending", lambda a, pend: False):
            self.tick([moved_row("1")], Sender())
        self.assertFalse(any("LOST" in x for x in self.out), self.out)

    def test_a_stale_pending_entry_is_dropped_after_24_h(self):      # item 5b: bound 24 h, 1 dropped, 1 kept
        old = (NOW - datetime.timedelta(hours=25)).isoformat()
        new = (NOW - datetime.timedelta(hours=23)).isoformat()
        e = lambda o, t, at: {"owner": o, "msg": "m", "key": "builder-order:%s:row-%s" % (t, t), "at": at}
        self.put_pending({"2": e("Bob", "2", old), "3": e("Cy", "3", new)})
        s = Sender(fail_for=["Cy"])
        rc = self.tick([], s)
        self.assertEqual([x[0] for x in s.sent], ["jarvis"])      # Bob dropped unsent (one drop notice to jarvis), Cy tried and failed
        self.assertTrue(any("dropped unsent, older than 24 h" in x and "row 2" in x for x in self.out), self.out)
        self.assertEqual(rc, 2)
        self.assertEqual(sorted(self.pending()), ["3"])

    def test_a_pending_entry_without_a_stamp_is_stamped_not_dropped(self):
        self.put_pending({"2": {"owner": "Bob", "msg": "m", "key": "builder-order:2:row-2"}})
        self.tick([], Sender(fail_for=["Bob"]))
        self.assertIn("at", self.pending()["2"])

    def test_a_future_stamp_is_dropped_with_one_notice_to_jarvis(self):      # Hawkeye (2fc109c8): a 1 h future stamp and 9999-12-31 are never dropped silently
        future = {"2": (NOW + datetime.timedelta(hours=1)).isoformat(), "3": "9999-12-31T00:00:00+00:00"}
        e = lambda o, t, at: {"owner": o, "msg": "m", "key": "builder-order:%s:row-%s" % (t, t), "at": at}
        self.put_pending({"2": e("Bob", "2", future["2"]), "3": e("Cy", "3", future["3"])})
        s = Sender()
        rc = self.tick([], s)
        self.assertEqual(sorted(x[0] for x in s.sent), ["jarvis", "jarvis"])      # one notice per dropped order, no send to Bob or Cy
        self.assertEqual(rc, 2)
        self.assertEqual(self.pending(), {})
        s2 = Sender()
        self.tick([], s2)
        self.assertEqual(s2.sent, [])      # the entries are gone: one notice per ticket, not per run


class FifthRead(Base):
    def test_strict_sent_ok(self):
        nan = float("nan")
        for ret in (None, 1, " ", "ok", "True", [], {}, {"ok": True, "error": "x"}, {"ok": 1}, {"ok": 0}, {"ok": "false"}, {"ok": True, "error": nan}, {"error": ""}, nan):
            with self.subTest(ret=repr(ret)):
                self.assertFalse(tool().sent_ok(ret))
        for ret in (True, {"ok": True}, {"ok": True, "error": ""}, {"ok": True, "error": None}):
            with self.subTest(ret=repr(ret)):
                self.assertTrue(tool().sent_ok(ret))

    def test_a_failure_answer_keeps_the_order_and_rc_2(self):
        for ret in (None, 1, "ok", {"ok": "false"}):
            with self.subTest(ret=repr(ret)):
                for f in os.listdir(self.state):
                    os.remove(os.path.join(self.state, f))
                self.out.clear()
                rc = self.tick([moved_row("1")], Sender(ret=ret))
                self.assertEqual(rc, 2)
                self.assertEqual(sorted(self.pending()), ["1"])

    def test_the_real_sender_returns_true_on_success(self):
        import builder_order
        with unittest.mock.patch.object(builder_order.subprocess, "run", return_value=unittest.mock.Mock(returncode=0)), unittest.mock.patch.object(builder_order.os.path, "exists", return_value=True):
            self.assertIs(builder_order.tower_sender("Ann", "t", "k"), True)
        with unittest.mock.patch.object(builder_order.subprocess, "run", return_value=unittest.mock.Mock(returncode=1)), unittest.mock.patch.object(builder_order.os.path, "exists", return_value=True):
            with self.assertRaises(RuntimeError):
                builder_order.tower_sender("Ann", "t", "k")

    def put(self, at):
        with open(os.path.join(self.state, PENDING), "w") as f:
            json.dump({"2": {"owner": "Bob", "msg": "m", "key": "builder-order:2:row-2", "at": at}}, f)

    def test_a_future_stamp_is_dropped_not_sent(self):
        for at in ("9999-12-31T00:00:00+00:00", (NOW + datetime.timedelta(hours=1)).isoformat()):
            with self.subTest(at=at):
                self.out.clear()
                self.put(at)
                s = Sender()
                rc = self.tick([], s)
                self.assertEqual([x[0] for x in s.sent], ["jarvis"])      # not sent to the owner; ONE drop notice to jarvis (Hawkeye: never dropped silently)
                self.assertTrue(any("stamp is in the future" in x and "row 2" in x for x in self.out), self.out)
                self.assertEqual(rc, 2)
                self.assertNotIn("2", self.pending())

    def test_a_stamp_within_the_skew_is_kept(self):
        self.put((NOW + datetime.timedelta(minutes=4)).isoformat())
        s = Sender()
        self.tick([], s)
        self.assertEqual([x[0] for x in s.sent], ["Bob"])

    def test_an_order_dropped_as_too_old_is_told_once_to_jarvis(self):
        self.put((NOW - datetime.timedelta(hours=25)).isoformat())
        s = Sender()
        rc = self.tick([], s)
        self.assertEqual(rc, 2)
        self.assertEqual([x[0] for x in s.sent], ["jarvis"])
        self.assertIn("builder-order-dropped:2:", s.sent[0][1])
        s2 = Sender()      # the next tick: the entry is gone, nothing is sent again
        self.tick([], s2)
        self.assertEqual(s2.sent, [])

    def test_a_failed_drop_notice_is_said(self):
        self.put((NOW - datetime.timedelta(hours=25)).isoformat())
        self.tick([], Sender(fail_for=["jarvis"]))
        self.assertTrue(any("drop notice for row 2 not sent" in x for x in self.out), self.out)


if __name__ == "__main__":
    unittest.main()
