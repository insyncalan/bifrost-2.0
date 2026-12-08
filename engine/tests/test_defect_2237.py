"""Row 2237: a saved last_id that has left the 300-event window is a NAMED gap on every feed path (dry --db, --kv --apply, --kv --apply --live-flag): NOT CHECKED, rc 2, the old cursor kept byte for byte,
nothing created, the same on every later run; the cursor moves past it ONLY by one explicit --reset-cursor REASON, which logs one line. Fakes and tmp dirs only; nothing live, no network, no real state."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import test_g11_feed_intake as base
import dume_create_fake
from test_g11_feed_intake import opened, reply
from bifrost import db, poller
import feed_events as fe

PLAN = base.PLAN
OLD, NEWEST, OLDEST = 1, 2000, 1701      # the cut list below: 10 pages of 30 events, ids 2000 down to 1701, a next page always


def cut_fetch(calls=None):
    def fetch(repo, etag, page, per=None):
        if calls is not None:
            calls.append(page)
        return {"status": 200, "items": [opened(2000 - (page - 1) * 30 - i, 50 + page) for i in range(30)], "next_page": page + 1, "etag": "new%d" % page}
    return fetch


class Paths(base.Env):
    """The two --kv --apply paths; the dry --db path is class Dry below."""
    def setUp(self):
        super().setUp()
        self.flag = os.path.join(self.d.name, "live.flag")
        self.log = os.path.join(self.d.name, "runs.log")
        with open(self.flag, "w") as f:
            f.write("live\n")
        self.store_reader = lambda t: None

    def save_state(self, obj):
        with open(self.state, "w") as f:
            f.write(json.dumps(obj))

    def raw(self):
        with open(self.state, "rb") as f:
            return f.read()

    def run_path(self, path, extra=(), fetch=None, state=None):
        if state is not None:
            self.save_state(state)
        args = ["--kv", "--apply", "--state-file", self.state, "--run-log", self.log, *extra]
        if path == "live":
            args += ["--live-flag", self.flag, "--floor", "10", "--entry-config", dume_create_fake.label_config(self.d.name)]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=fetch or cut_fetch(), send=dume_create_fake.wrap(self.send_ok, self.kvl), store_reader=self.store_reader)
        return rc, out.getvalue(), err.getvalue()

    def log_text(self):
        if not os.path.exists(self.log):
            return ""
        with open(self.log) as f:
            return f.read()

    def both(self):
        return ("apply", "live")

    def test_a_last_id_outside_the_window_is_a_named_gap_rc_2(self):
        for path in self.both():
            with self.subTest(path=path):
                rc, out, err = self.run_path(path, state={"last_id": OLD, "etag": "old"})
                self.assertEqual(rc, 2, out)
                gap = [l for l in out.splitlines() if "gap" in l and l.startswith("NOT CHECKED")]
                self.assertEqual(len(gap), 1, out)
                self.assertIn("last_id %d" % OLD, gap[0])
                self.assertIn("newest seen %d" % NEWEST, gap[0])
                self.assertEqual(err, "")

    def test_a_gap_keeps_the_old_cursor_and_creates_nothing(self):
        for path in self.both():
            with self.subTest(path=path):
                self.store.clear()
                self.kvl.guard.calls.clear()
                self.save_state({"last_id": OLD, "etag": "old"})
                before = self.raw()
                rc, out, err = self.run_path(path)
                self.assertEqual(rc, 2, out)
                self.assertEqual(self.raw(), before)
                self.assertEqual((self.store, self.kvl.guard.calls), ({}, []))
                self.assertFalse(os.path.exists(self.log))

    def test_repeated_runs_stay_not_checked_without_the_flag(self):
        for path in self.both():
            with self.subTest(path=path):
                self.save_state({"last_id": OLD, "etag": "old"})
                before = self.raw()
                outs = []
                for _ in range(3):
                    rc, out, err = self.run_path(path)
                    self.assertEqual(rc, 2, out)
                    self.assertEqual(self.raw(), before)
                    outs.append([l for l in out.splitlines() if l.startswith("NOT CHECKED") and "gap" in l])
                self.assertEqual(outs[0], outs[1])
                self.assertEqual(outs[1], outs[2])
                self.assertEqual(len(outs[0]), 1)

    def test_reset_cursor_needs_a_reason_and_logs_once(self):
        for path in self.both():
            with self.subTest(path=path):
                self.save_state({"last_id": OLD, "etag": "old"})
                before = self.raw()
                for bad in ("", "   ", "\t \n"):
                    rc, out, err = self.run_path(path, ["--reset-cursor", bad])
                    self.assertEqual(rc, 1, out)
                    self.assertIn("REFUSED", out)
                    self.assertEqual(self.raw(), before)
                self.assertEqual(self.log_text(), "")
                calls = []
                rc, out, err = self.run_path(path, ["--reset-cursor", "window lost 07-12"], fetch=cut_fetch(calls))
                self.assertEqual(rc, 2, out)      # the ids that lie between are NOT CHECKED
                st = json.loads(self.raw())
                self.assertEqual(st["last_id"], NEWEST)
                lines = self.log_text().splitlines()
                self.assertEqual(len(lines), 1, lines)
                rec = json.loads(lines[0])
                self.assertEqual((rec["old_id"], rec["new_id"], rec["reason"]), (OLD, NEWEST, "window lost 07-12"))
                self.assertIsInstance(rec["ts"], int)
                self.assertRegex(out, r"not seen.*\b%d\b.*\b%d\b" % (OLD + 1, OLDEST - 1))
                self.assertEqual((self.store, self.kvl.guard.calls), ({}, []))      # the reset creates nothing
                os.unlink(self.log)

    def test_reset_is_once_and_refused_without_a_gap(self):
        for path in self.both():
            with self.subTest(path=path):
                self.save_state({"last_id": OLD, "etag": "old"})
                self.run_path(path, ["--reset-cursor", "r1"])
                self.assertEqual(json.loads(self.raw())["last_id"], NEWEST)
                n = len(self.log_text().splitlines())
                calls = []

                def fetch(repo, etag, page, per=None):
                    calls.append(page)
                    return {"status": 200, "items": [opened(NEWEST + 5, 5)], "next_page": None, "etag": "n"}
                rc, out, err = self.run_path(path, fetch=fetch)      # the next run polls normally from the new cursor
                self.assertEqual(rc, 0, out)
                self.assertEqual(json.loads(self.raw())["last_id"], NEWEST + 5)
                self.assertEqual(len(self.log_text().splitlines()), n)
                # the flag with no gap: refused, nothing changed
                before = self.raw()
                self.store.clear()
                rc, out, err = self.run_path(path, ["--reset-cursor", "again"], fetch=fetch)
                self.assertEqual(rc, 1, out)
                self.assertIn("REFUSED", out)
                self.assertEqual(self.raw(), before)
                self.assertEqual(len(self.log_text().splitlines()), n)
                self.assertEqual(self.store, {})
                os.unlink(self.log)

    def test_a_failed_reset_write_keeps_the_old_state(self):
        for path in self.both():
            for fail in ("state", "log"):
                with self.subTest(path=path, fail=fail):
                    self.save_state({"last_id": OLD, "etag": "old"})
                    with open(self.log, "w") as f:
                        f.write('{"old":"line"}\n')
                    before_state, before_log = self.raw(), self.log_text()
                    real = os.replace

                    def bad_replace(src, dst, *a, **k):
                        if dst == (self.state if fail == "state" else self.log) and not str(src).endswith(".undo"):
                            raise OSError("disk full")
                        return real(src, dst, *a, **k)
                    with mock.patch.object(os, "replace", bad_replace):
                        rc, out, err = self.run_path(path, ["--reset-cursor", "why"])
                    self.assertEqual(rc, 2, out)
                    self.assertIn("NOT CHECKED", out)
                    self.assertIn("reset", out)
                    self.assertEqual((self.raw(), self.log_text()), (before_state, before_log))
                    rc, out, err = self.run_path(path)      # the next run is the same gap
                    self.assertEqual(rc, 2)
                    self.assertTrue([l for l in out.splitlines() if "gap" in l and l.startswith("NOT CHECKED")])
                    os.unlink(self.log)

    def test_hostile_cursor_and_reason_input_is_refused_without_a_crash(self):
        for path in self.both():
            for bad in (True, "5", -3, None):
                with self.subTest(path=path, last_id=type(bad).__name__):
                    if bad is None:
                        self.save_state({"last_id": 1})
                        with open(self.state, "w") as f:
                            f.write('{"last_id": %s}' % ("9" * 100000))
                    else:
                        self.save_state({"last_id": bad})
                    before = self.raw()
                    rc, out, err = self.run_path(path)
                    self.assertEqual(rc, 2, out)
                    self.assertNotIn("Traceback", out + err)
                    self.assertRegex(out, r"(?i)not.checked")
                    self.assertEqual(self.raw(), before)
                    self.assertEqual((self.store, self.kvl.guard.calls), ({}, []))
            with self.subTest(path=path, what="non-numeric event id"):
                self.save_state({"last_id": OLD})
                before = self.raw()
                bad_fetch = lambda r, e, p, per=None: {"status": 200, "items": [dict(opened(1, 5), id="abc")], "next_page": None, "etag": "e"}
                rc, out, err = self.run_path(path, fetch=bad_fetch)
                self.assertEqual(rc, 2, out)
                self.assertNotIn("Traceback", out + err)
                self.assertEqual(self.raw(), before)
            for reason in ("x" * 10000, "a\x00b", "a\x1b[31mb", "a\nb"):
                with self.subTest(path=path, reason=repr(reason)[:20]):
                    self.save_state({"last_id": OLD})
                    before = self.raw()
                    rc, out, err = self.run_path(path, ["--reset-cursor", reason])
                    self.assertEqual(rc, 1, out)
                    self.assertIn("REFUSED", out)
                    self.assertNotIn("Traceback", out + err)
                    self.assertEqual(self.raw(), before)
                    self.assertEqual(self.log_text(), "")


class Poller(unittest.TestCase):
    def test_only_a_cut_list_is_a_gap(self):
        got = []
        state = {"last_id": OLD, "etag": "old"}
        r = poller.poll_once(cut_fetch(), PLAN, state, got.append)
        self.assertEqual(r["status"], "gap")
        self.assertEqual((state, got), ({"last_id": OLD, "etag": "old"}, []))      # not moved, nothing handed on
        self.assertEqual((r["old_id"], r["newest_id"]), (OLD, NEWEST))
        # a list that ENDS without the last_id: all that exists was read: ok
        got, state = [], {"last_id": 5000, "etag": "old"}
        r = poller.poll_once(lambda *a, **k: {"status": 200, "items": [opened(6000, 9)], "next_page": None, "etag": "e"}, PLAN, state, got.append)
        self.assertEqual((r["status"], len(got), state["last_id"]), ("ok", 1, 6000))
        # a 200 with no items: unchanged
        state = {"last_id": 5000, "etag": "old"}
        r = poller.poll_once(lambda *a, **k: {"status": 200, "items": [], "next_page": None, "etag": "e"}, PLAN, state, got.append)
        self.assertEqual(r["status"], "unchanged")

    def test_a_bad_saved_cursor_is_not_checked(self):
        for bad in (True, False, "5", -1, 10 ** 30, 1.5):
            state = {"last_id": bad}
            r = poller.poll_once(lambda *a, **k: self.fail("polled"), PLAN, state, lambda i: self.fail("ingest"))
            self.assertEqual((r["status"], state), ("not_checked", {"last_id": bad}), bad)


class Dry(unittest.TestCase):
    """The --db path (feed.run_once): the poll state is saved there on every status; a gap must not move it."""
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.db = os.path.join(self.t.name, "l.db")
        db.migrate(db.connect(self.db)).close()
        self.state = os.path.join(self.t.name, "s.json")
        with open(self.state, "w") as f:
            f.write(json.dumps({"last_id": OLD, "etag": "old"}))

    def read_state(self):
        with open(self.state, "rb") as f:
            return f.read()

    def run_dry(self, extra=(), fetch=None):
        a = ["--repo", PLAN, "--plan-repo", PLAN, "--db", self.db, "--state-file", self.state, "--lock-file", os.path.join(self.t.name, "l.lock"), "--run-log", os.path.join(self.t.name, "runs.jsonl"), *extra]
        lines = []
        rc = fe.main(a, fetch or cut_fetch(), lines.append, lambda: 5000)
        return rc, "\n".join(lines)

    def test_a_last_id_outside_the_window_is_a_named_gap_rc_2_on_the_dry_path(self):
        before = self.read_state()
        for _ in range(3):
            rc, out = self.run_dry()
            self.assertEqual(rc, 2, out)
            self.assertEqual(len(out.splitlines()), 1, out)      # ONE line, no counters line before it
            self.assertTrue(out.startswith("NOT CHECKED: events.list gap: last_id %d is not in the last 300 events (newest seen %d)" % (OLD, NEWEST)), out)
            self.assertNotIn("feed poll=", out)
            self.assertEqual(self.read_state(), before)      # raw bytes, not only last_id and etag

    def test_reset_cursor_on_the_dry_path_moves_once_logs_once_and_hands_nothing_on(self):
        rc, out = self.run_dry(["--reset-cursor", "why"])
        self.assertEqual(rc, 2, out)
        self.assertIn("reset-cursor: last_id %d -> %d, reason: why" % (OLD, NEWEST), out)
        self.assertIn("NOT CHECKED: not seen: ids %d to %d; read but not handed on: ids %d to %d" % (OLD + 1, OLDEST - 1, OLDEST, NEWEST), out)
        st = json.loads(self.read_state())
        self.assertEqual(st["last_id"], NEWEST)
        with open(os.path.join(self.t.name, "runs.jsonl")) as f:
            lines = [json.loads(x) for x in f if x.strip()]
        resets = [x for x in lines if x.get("event") == "reset-cursor"]
        self.assertEqual(len(resets), 1)
        self.assertEqual((resets[0]["old_id"], resets[0]["new_id"], resets[0]["reason"]), (OLD, NEWEST, "why"))
        con = db.connect(self.db)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0], 0)

    def test_reset_cursor_on_the_dry_path_with_no_gap_is_refused_and_changes_nothing(self):
        with open(self.state, "w") as f:
            f.write(json.dumps({"last_id": 1990, "etag": "old"}))
        before = self.read_state()
        rc, out = self.run_dry(["--reset-cursor", "why"])
        self.assertEqual(rc, 1, out)
        self.assertIn("REFUSED", out)
        self.assertEqual(self.read_state(), before)


class Rework(base.Env):
    """Hawkeye READ CHANGES on b4924110 (points 1 to 3 on the two --kv --apply paths)."""
    def setUp(self):
        base.Env.setUp(self)
        self.flag = os.path.join(self.d.name, "live.flag")
        self.log = os.path.join(self.d.name, "runs.log")
        with open(self.flag, "w") as f:
            f.write("live\n")
        self.store_reader = lambda t: None
    both = Paths.both
    save_state = Paths.save_state
    raw = Paths.raw
    run_path = Paths.run_path
    log_text = Paths.log_text

    def test_the_reset_line_never_prints_a_backwards_range(self):
        # window = ids 1701..2000; last_id 1700 is oldest-1 (contiguous), 1699 is oldest-2, 1 is far back
        for path in ("apply", "live"):
            for last, want in ((1700, "not seen: none"), (1699, "not seen: id 1700;"), (1698, "not seen: ids 1699 to 1700;"), (1, "not seen: ids 2 to 1700;")):
                with self.subTest(path=path, last=last):
                    rc, out, err = self.run_path(path, ["--reset-cursor", "why"], state={"last_id": last, "etag": "old"})
                    self.assertEqual(rc, 2, out)
                    self.assertNotIn("1701 to 1700", out)
                    self.assertIn(want, out)
                    self.assertIn("read but not handed on: ids 1701 to 2000", out)
                    os.unlink(self.log)
            with self.subTest(path=path, last="oldest"):      # last_id = oldest: it IS in the window, no gap, the flag is refused
                rc, out, err = self.run_path(path, ["--reset-cursor", "why"], state={"last_id": OLDEST, "etag": "old"})
                self.assertEqual(rc, 1, out)
                self.assertIn("REFUSED", out)

    def test_a_reset_with_the_live_switch_unset_says_it_did_not_run_rc_2(self):
        calls = []
        for name, args, env in (("flag missing", ["--live-flag", os.path.join(self.d.name, "nope"), "--floor", "10"], {}),
                                ("flag empty", ["--live-flag", os.path.join(self.d.name, "empty"), "--floor", "10"], {}),
                                ("env unset", [], {fe.KILL_ENV: ""})):
            with self.subTest(name=name):
                open(os.path.join(self.d.name, "empty"), "w").close()
                self.save_state({"last_id": OLD, "etag": "old"})
                before = self.raw()
                with mock.patch.dict(os.environ, env):
                    out_, err_ = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out_), contextlib.redirect_stderr(err_):
                        rc = fe.main(["--kv", "--apply", "--state-file", self.state, "--run-log", self.log, "--reset-cursor", "why", *args], fetch=cut_fetch(calls), send=dume_create_fake.wrap(self.send_ok, self.kvl), store_reader=self.store_reader)
                out = out_.getvalue()
                self.assertEqual(rc, 2, out)
                self.assertRegex(out, r"^NOT CHECKED: .*reset.*did NOT run")
                self.assertEqual((self.raw(), self.log_text(), calls), (before, "", []))      # nothing polled, nothing moved, nothing logged

    def fifo_cases(self):
        yield "state.tmp", self.state + ".tmp"
        yield "log.tmp", self.log + ".tmp"

    def test_a_fifo_or_link_at_a_tmp_name_is_refused_not_waited_on(self):
        import signal
        victim = os.path.join(self.d.name, "victim")
        with open(victim, "w") as f:
            f.write("keep")
        for path in ("apply", "live"):
            for what, tmp in self.fifo_cases():
                for kind in ("fifo", "link"):
                    with self.subTest(path=path, at=what, kind=kind):
                        for t in (tmp, self.state + ".tmp", self.log + ".tmp", self.log + ".undo"):
                            if os.path.lexists(t):
                                os.unlink(t)
                        if kind == "fifo":
                            os.mkfifo(tmp)
                        else:
                            os.symlink(victim, tmp)
                        self.save_state({"last_id": OLD, "etag": "old"})
                        before = self.raw()
                        signal.signal(signal.SIGALRM, lambda *a: (_ for _ in ()).throw(AssertionError("blocked on a FIFO")))
                        signal.alarm(5)
                        try:
                            rc, out, err = self.run_path(path, ["--reset-cursor", "why"])
                        finally:
                            signal.alarm(0)
                        self.assertEqual(rc, 2, out)
                        self.assertIn("NOT CHECKED", out)
                        self.assertEqual(self.raw(), before)
                        self.assertEqual(self.log_text(), "")
                        with open(victim) as f:
                            self.assertEqual(f.read(), "keep")
                        if os.path.lexists(self.log):
                            os.unlink(self.log)

    def test_a_crash_between_the_two_writes_never_leaves_a_log_line_for_a_cursor_that_did_not_move(self):
        for path in ("apply", "live"):
            for crash_at in (1, 2, 3):      # the 1st, 2nd, 3rd os.replace of the reset
                with self.subTest(path=path, crash_at=crash_at):
                    self.save_state({"last_id": OLD, "etag": "old"})
                    with open(self.log, "w") as f:
                        f.write('{"old":"line"}\n')
                    real, n = os.replace, {"n": 0}

                    def dying_replace(src, dst, *a, **k):
                        n["n"] += 1
                        if n["n"] == crash_at:
                            raise KeyboardInterrupt("killed")
                        return real(src, dst, *a, **k)
                    try:
                        with mock.patch.object(os, "replace", dying_replace):
                            self.run_path(path, ["--reset-cursor", "why"])
                    except KeyboardInterrupt:
                        pass
                    moved = json.loads(self.raw())["last_id"] == NEWEST
                    claims = any('"reset-cursor"' in l for l in self.log_text().splitlines())
                    self.assertFalse(claims and not moved, "log line for a reset that did not move the cursor")
                    os.unlink(self.log)

    def test_a_failed_log_replace_after_the_state_moved_puts_the_state_back(self):
        self.save_state({"last_id": OLD, "etag": "old"})
        before = self.raw()
        real = os.replace

        def bad(src, dst, *a, **k):
            if dst == self.log:
                raise OSError("disk full")
            return real(src, dst, *a, **k)
        with mock.patch.object(os, "replace", bad):
            rc, out, err = self.run_path("apply", ["--reset-cursor", "why"])
        self.assertEqual(rc, 2, out)
        self.assertEqual((self.raw(), self.log_text()), (before, ""))


class DryRo(unittest.TestCase):
    """Point 4: a --db run does not migrate; the gap run changes neither the bytes nor the mtime of the ledger."""
    setUp = Dry.setUp
    read_state = Dry.read_state
    run_dry = Dry.run_dry

    def test_a_dry_run_on_an_unmigrated_ledger_does_not_migrate_and_says_not_checked(self):
        bare = os.path.join(self.t.name, "bare.db")
        import sqlite3
        c = sqlite3.connect(bare)
        c.execute("CREATE TABLE x (a)")
        c.commit()
        c.close()
        os.utime(bare, ns=(10 ** 18, 10 ** 18))
        with open(bare, "rb") as f:
            before = f.read()
        self.db = bare
        with mock.patch.object(db, "migrate", side_effect=AssertionError("migrate on a dry run")):
            rc, out = self.run_dry()
        self.assertEqual(rc, 2, out)
        self.assertTrue(out.startswith("NOT CHECKED"), out)
        self.assertIn("migrat", out)
        with open(bare, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.stat(bare).st_mtime_ns, 10 ** 18)

    def test_a_gap_run_on_a_migrated_ledger_leaves_bytes_and_mtime(self):
        os.utime(self.db, ns=(10 ** 18, 10 ** 18))
        with open(self.db, "rb") as f:
            before = f.read()
        with mock.patch.object(db, "migrate", side_effect=AssertionError("migrate on a dry run")):
            rc, out = self.run_dry()
        self.assertEqual(rc, 2, out)
        with open(self.db, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(os.stat(self.db).st_mtime_ns, 10 ** 18)

    def test_a_missing_ledger_is_not_checked_and_is_not_made(self):
        self.db = os.path.join(self.t.name, "none.db")
        rc, out = self.run_dry()
        self.assertEqual(rc, 2, out)
        self.assertIn("not_checked", out)
        self.assertFalse(os.path.exists(self.db))


class PollerFull(unittest.TestCase):
    """Point 5: a FULL window (300 events) with no next page and a saved last_id older than every id seen is a gap too."""
    def full(self, n=300, top=2000):
        items = [opened(top - i, 50) for i in range(n)]
        return lambda repo, etag, page, per=None: {"status": 200, "items": items[(page - 1) * 30:page * 30], "next_page": page + 1 if page * 30 < n else None, "etag": "e"}

    def test_a_300_list_with_no_next_page_that_does_not_reach_last_id_is_a_gap(self):
        got, state = [], {"last_id": 5, "etag": "old"}
        r = poller.poll_once(self.full(), PLAN, state, got.append)
        self.assertEqual((r["status"], got, state), ("gap", [], {"last_id": 5, "etag": "old"}))
        self.assertEqual((r["old_id"], r["newest_id"], r["oldest_id"]), (5, 2000, 1701))

    def test_shorter_lists_and_reached_ids_stay_ok(self):
        for n, last in ((299, 5), (1, 5), (300, 1701), (300, 1850)):
            with self.subTest(n=n, last=last):
                got, state = [], {"last_id": last, "etag": "old"}
                r = poller.poll_once(self.full(n), PLAN, state, got.append)
                self.assertEqual(r["status"], "ok")

    def test_the_full_window_gap_is_named_on_the_kv_apply_path_rc_2(self):
        for path in ("apply", "live"):
            with self.subTest(path=path):
                r = Rework("test_the_reset_line_never_prints_a_backwards_range")
                r.setUp()
                self.addCleanup(r.doCleanups)
                items = [opened(2000 - i, 50 + i) for i in range(300)]
                fetch = lambda repo, etag, page, per=None: {"status": 200, "items": items[(page - 1) * 30:page * 30], "next_page": page + 1 if page * 30 < 300 else None, "etag": "e"}
                rc, out, err = r.run_path(path, fetch=fetch, state={"last_id": 5, "etag": "old"})
                self.assertEqual(rc, 2, out)
                self.assertTrue([l for l in out.splitlines() if l.startswith("NOT CHECKED: events.list gap: last_id 5 ")], out)
                self.assertEqual(json.loads(r.raw()), {"last_id": 5, "etag": "old"})
                self.assertEqual((r.store, r.kvl.guard.calls), ({}, []))


if __name__ == "__main__":
    unittest.main()