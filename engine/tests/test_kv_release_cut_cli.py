"""release_tick --kv --cut FILE: the release cut tick (release_cut_tick.tick -> release_driver.drive_release) on KV rows, SHADOW only. Nothing is opened for real, nothing is written."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import release_tick as rt  # noqa: E402

SHA, SHA2, TAG = "a" * 40, "b" * 40, "v2.0.1"
CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False, "skipped": False, "actor": "bot", "when": "2026-12-01T00:00:00+04:00"}


def row(stage=5, sha=SHA, **kw):
    r = {"stage": stage, "stage_numbering": 2, **kw}
    if sha is not None:
        r["gh_state"] = {"merge_sha": sha}
    return r


class Git:
    def __init__(self, code=0, exc=None):
        self.code, self.exc, self.calls = code, exc, []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        if self.exc:
            raise self.exc
        return type("R", (), {"returncode": self.code})()


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed, self.closed = rows, failed or {}, False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


def boom(*a, **k):
    raise AssertionError("opened")


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.state = os.path.join(self.d.name, "s.json")

    def cut(self, **kw):
        path = os.path.join(self.d.name, "cut.json")
        with open(path, "w") as f:
            json.dump({**CUT, **kw}, f)
        return path

    def run_main(self, args, git=None):
        out, err = [], io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = rt.main(args, out=out.append, git=git or Git())
        return rc, out, err.getvalue()

    def opened(self, stub):
        return mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub)

    def would(self, out, what):
        return [x for x in out if x.startswith("WOULD %s" % what)]

    def test_no_cut_file_is_not_checked_and_nothing_is_evaluated(self):
        git = Git()
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv"], git)
        self.assertEqual(rc, 2)
        self.assertTrue(any(x.startswith("NOT CHECKED: ") and "--cut" in x for x in out), out)
        self.assertEqual([x for x in out if x.startswith("WOULD")], [])
        self.assertEqual(git.calls, [])
        with mock.patch.object(kv_ledger, "open_live", boom):      # an unreadable cut file is the same
            rc, out, err = self.run_main(["--kv", "--cut", os.path.join(self.d.name, "none.json")], git)
        self.assertEqual(rc, 2)
        self.assertEqual([x for x in out if x.startswith("WOULD")], [])

    def test_a_shut_gate_gives_only_the_alert_and_not_checked(self):
        for ubuntu in ("fail", None, ""):
            git = Git()
            with self.opened(Stub({"1": row(5), "2": row(5, sha=SHA2)})):
                rc, out, err = self.run_main(["--kv", "--cut", self.cut(ubuntu=ubuntu)], git)
            self.assertEqual(self.would(out, "alert") and len(self.would(out, "alert")), 1, out)
            for what in ("event", "request", "publish", "filing"):
                self.assertEqual(self.would(out, what), [], (ubuntu, out))
            self.assertIn("not_checked: 1 the Ubuntu gate did not pass: no event, no board move, no close", out)
            self.assertIn("events=0 requests=0 publish=none", out[-1])
            self.assertEqual(git.calls, [])
        git = Git(exc=RuntimeError("x"))      # ubuntu pass but the in-tag check was not gathered
        with self.opened(Stub({"1": row(5)})):
            rc, out, err = self.run_main(["--kv", "--cut", self.cut()], git)
        self.assertEqual(rc, 2)
        for what in ("event", "request", "publish"):
            self.assertEqual(self.would(out, what), [], out)
        self.assertIn("not_checked: 1 the in-tag check was not gathered", out)

    def test_all_green_lists_what_would_be_done_and_writes_nothing(self):
        stub = Stub({"1": row(5), "2": row(5, sha=SHA2), "3": row(3)})
        with self.opened(stub), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--cut", self.cut(), "--state", self.state])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(len(self.would(out, "event")), 2)
        self.assertEqual(len(self.would(out, "request")), 6)
        self.assertEqual(sum("board" in x and "Released" in x for x in self.would(out, "request")), 2)
        self.assertEqual(sum("issue_close" in x for x in self.would(out, "request")), 2)
        self.assertEqual(self.would(out, "publish"), ["WOULD publish: %s" % TAG])
        self.assertEqual(self.would(out, "filing"), [])
        self.assertEqual(self.would(out, "alert"), [])
        self.assertIn("writes=0", out[-1])
        self.assertTrue(stub.closed)
        self.assertFalse(os.path.exists(self.state))

    def test_apply_and_db_are_refused_with_kv(self):
        with mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--apply", "--cut", self.cut()])
            self.assertEqual((rc, out, err.strip()), (2, [], "NOT CHECKED: --kv --apply needs --cut, --state and --send FILE, nothing opened"))      # CHANGED (row 1890 piece B): the text; --apply without --state and --send is still refused
            self.assertFalse(os.path.exists(self.state))
            rc, out, err = self.run_main(["--kv", "--db", "x.db", "--cut", self.cut()])
            self.assertEqual((rc, out, err.strip()), (2, [], kv_ledger.REFUSAL))

    def test_a_failed_read_and_a_row_without_merge_sha_are_not_checked(self):
        stub = Stub({"1": row(5), "2": {"stage": 9, "stage_numbering": 2}, "4": row(5, sha=None)}, {"3": "X"})
        with self.opened(stub):
            rc, out, err = self.run_main(["--kv", "--cut", self.cut()])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)
        self.assertTrue(any("ticket 2: KV stage 9" in x for x in out), out)
        self.assertIn("NOT CHECKED: ticket 4: no merge sha", out)
        released = " ".join(self.would(out, "event") + self.would(out, "request"))
        self.assertNotIn(" 4 ", released + " ")
        self.assertNotIn(" 2 ", released + " ")
        self.assertNotIn(" 3 ", released + " ")

    def no_publish(self, rows, git=None, **kw):
        git = git or Git()
        with self.opened(Stub(rows)), mock.patch.object(sqlite3, "connect", boom):
            rc, out, err = self.run_main(["--kv", "--cut", self.cut(**kw), "--state", self.state], git)
        self.assertEqual(self.would(out, "publish"), [], out)
        self.assertFalse(any(x.startswith("WOULD publish") for x in out), out)
        self.assertTrue(any("no publish asked" in x for x in out), out)
        self.assertIn("publish=none", out[-1])
        self.assertIn("writes=0", out[-1])
        return rc, out

    def test_no_stage_5_row_prints_no_would_publish(self):
        for rows in ({}, {"1": row(3), "2": row(3, sha=SHA2)}):
            rc, out = self.no_publish(rows)
            self.assertEqual(self.would(out, "event") + self.would(out, "request"), [], out)
            self.assertIn(rc, (1, 2))

    def test_every_row_without_a_merge_sha_prints_no_would_publish(self):
        rc, out = self.no_publish({"1": row(5, sha=None), "2": row(5, sha=None)})
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 1: no merge sha", out)
        self.assertIn("NOT CHECKED: ticket 2: no merge sha", out)

    def test_every_ticket_not_in_the_tag_prints_no_would_publish(self):
        git = Git(code=1)
        rc, out = self.no_publish({"1": row(5), "2": row(5, sha=SHA2)}, git)
        self.assertTrue(git.calls)
        self.assertTrue(all("RELEASE_CHECK_FAILED" in x for x in self.would(out, "event")), out)
        self.assertEqual(rc, 2 if any(x.startswith("NOT CHECKED") for x in out) else 1)


if __name__ == "__main__":
    unittest.main()
