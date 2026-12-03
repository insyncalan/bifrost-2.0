"""G11 row NEW-N12: drift_hourly --kv exit-0 path (flag), --print-cron, safe --board-json read, install doc. Nothing is opened for real, nothing is written outside the temp dir."""
import contextlib
import datetime
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
from bifrost import heartbeat, kv_ledger  # noqa: E402
import drift_hourly as dh  # noqa: E402
import exit_tick  # noqa: E402
import shadow_daily  # noqa: E402

FLAG = "--stale-declared-not-read"
DECLARED = "stale not read (declared by --stale-declared-not-read): BOARD_SET and BOARD_ALERT orders are not in the KV"
STAMP = datetime.datetime.fromtimestamp(100, dh.DUBAI).strftime("%Y-%m-%d %H:%M")
DOC = os.path.join(ROOT, "docs", "drift-install.md")


def boom(*a, **k):
    raise AssertionError("opened")


class Stub:
    def __init__(self, rows, failed=None):
        self._rows, self.failed = rows, failed or {}
        self.closed = False

    def rows(self):
        return self._rows

    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)

    def close(self):
        self.closed = True


CLEAN_ROWS = {"1": {"stage": 1, "stage_numbering": 2}}
CLEAN_BOARD = {"1": {"status": "1 Ready for Build", "release": None}}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def run_main(self, args, rows=None, failed=None, board=CLEAN_BOARD, clock=lambda: 100):
        out, err = io.StringIO(), io.StringIO()
        stub = Stub(CLEAN_ROWS if rows is None else rows, failed)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub):
            rc = dh.main(args, clock=clock, read_board=lambda t: board)
        self.stub = stub
        return rc, out.getvalue(), err.getvalue()


class Exit(Base):
    def test_clean_kv_run_with_the_flag_exits_0(self):
        rc, out, err = self.run_main(["--kv", FLAG])
        self.assertEqual(rc, 0)
        self.assertTrue(self.stub.closed)
        lines = out.splitlines()
        self.assertEqual(lines[0], "drift_hourly %s kv board=checked diffs=0 stale=declared_not_read alerts=0 not_checked=0 read-only" % STAMP)
        self.assertEqual(lines[1:], [DECLARED])
        self.assertNotIn("stale=not_checked", out)

    def test_clean_kv_run_without_the_flag_still_exits_2(self):
        rc, out, err = self.run_main(["--kv"])
        self.assertEqual(rc, 2)
        self.assertIn(" stale=not_checked ", out.splitlines()[0])
        self.assertIn(dh.NC_OUTBOX, out)
        self.assertNotIn("declared", out)

    def test_flag_never_hides_an_alert_or_another_not_checked(self):
        # an alert alone: exit 1, the alert line is printed, the stale line is the declared one
        rc, out, _ = self.run_main(["--kv", FLAG], board={"1": {"status": "0 Backlog", "release": None}})
        self.assertEqual(rc, 1)
        self.assertIn("ALERT to=Wanda board differs from ledger: ticket 1 Status", out)
        self.assertIn(" stale=declared_not_read alerts=1 not_checked=0 ", out.splitlines()[0])
        # each of these is exit 2, with its own NOT CHECKED line, even with a second thing clean
        cases = [
            ("failed key", dict(failed={"3": "X"}), "NOT CHECKED: read of ticket 3 failed: X"),
            ("stage 9", dict(rows={"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 9, "stage_numbering": 2}}), "ticket 2: KV stage 9"),
            ("no status", dict(board={"1": {"status": "1 Ready for Build", "release": None}, "2": {"release": None}}), "NOT CHECKED: ticket 2: the board entry has no status text"),
            ("no release", dict(rows={"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2}}, board={"1": {"status": "1 Ready for Build", "release": None}, "2": {"status": "6 Released", "release": "1.2"}}), "NOT CHECKED: ticket 2: no readable release in its KV row"),
            ("board not read", dict(board=None), "the board could not be read"),
        ]
        for name, kw, line in cases:
            with self.subTest(name):
                rc, out, _ = self.run_main(["--kv", FLAG], **kw)
                self.assertEqual(rc, 2)
                self.assertIn(line, out)
                self.assertNotIn(DECLARED, out)
        # an alert together with a ticket with no readable release: 2 wins
        rc, out, _ = self.run_main(["--kv", FLAG], rows={"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 6, "stage_numbering": 2}}, board={"1": {"status": "0 Backlog", "release": None}, "2": {"status": "6 Released", "release": "1.2"}})
        self.assertEqual(rc, 2)
        self.assertIn("ALERT", out)
        # an alert together with another NOT CHECKED: 2 wins
        rc, out, _ = self.run_main(["--kv", FLAG], failed={"3": "X"}, board={"1": {"status": "0 Backlog", "release": None}})
        self.assertEqual(rc, 2)
        self.assertIn("ALERT", out)
        self.assertIn("NOT CHECKED: read of ticket 3 failed: X", out)

    def test_flag_without_kv_is_refused(self):
        for args in (["--db", "x.db", FLAG], [FLAG]):
            with self.subTest(args):
                out, err = io.StringIO(), io.StringIO()
                import sqlite3
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "open_live", boom), mock.patch.object(sqlite3, "connect", boom), mock.patch.object(shadow_daily, "read_board_live", boom):
                    rc = dh.main(args, clock=lambda: 100)
                self.assertEqual((rc, out.getvalue().splitlines(), err.getvalue()), (2, ["REFUSED: --stale-declared-not-read needs --kv"], ""))

    def test_docstring_names_the_flag_and_old_pins_stay(self):
        doc = dh.__doc__
        self.assertIn(FLAG, doc)
        self.assertNotIn("exit 2, never 0", doc)
        names = ["test_kv_drift_hourly.Cli.test_a_clean_board_is_exit_2_because_the_outbox_is_not_checked", "test_g11_v1_jobs_c2.Jobs.test_drift_hourly_is_3600"]
        suite = unittest.defaultTestLoader.loadTestsFromNames(names)
        self.assertEqual(suite.countTestCases(), 2)
        res = unittest.TestResult()
        suite.run(res)
        self.assertEqual((res.errors, res.failures), ([], []))
        self.assertEqual(res.testsRun, 2)
        with open(os.path.join(HERE, "test_kv_drift_hourly.py")) as f:
            self.assertIn("stale=not_checked", f.read())


class Beat(Base):
    def beats(self, args):
        path = os.path.join(self.d.name, "beats%d.jsonl" % len(args))
        out = io.StringIO()
        stub = Stub(CLEAN_ROWS)
        with contextlib.redirect_stdout(out), mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub):
            heartbeat.run("drift_hourly", lambda: dh.main(args, clock=lambda: 100, read_board=lambda t: CLEAN_BOARD), path, clock=lambda: 5)
        with open(path) as f:
            return [json.loads(x) for x in f]

    def test_clean_flagged_run_is_an_ok_beat(self):
        self.assertEqual(self.beats(["--kv", FLAG]), [{"job": "drift_hourly", "ts": 5, "result": "ok"}])
        self.assertEqual(self.beats(["--kv"]), [{"job": "drift_hourly", "ts": 5, "result": "fail"}])


def cron_args(d, extra=()):
    return ["--print-cron", "--state-dir", os.path.join(d, "st"), "--heartbeats", os.path.join(d, "st", "beats.jsonl")] + list(extra)


class Cron(Base):
    def printed(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "open_live", boom):
            rc = dh.main(args, clock=lambda: 100)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def test_print_cron_line_and_writes_nothing(self):
        d = self.d.name
        before = sorted(os.listdir(d))
        rc, lines, err = self.printed(cron_args(d, ["--python", "/usr/bin/python3", "--checkout", "/opt/b", "--logs-dir", "/var/log/b"]))
        self.assertEqual(rc, 0)
        self.assertEqual(err, "")
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], "# once, by hand, before installing the line below: mkdir -p /var/log/b")
        self.assertEqual(lines[1], "25 * * * * BIFROST_HEARTBEATS=%s/st/beats.jsonl flock -n %s/st/drift-hourly.cron.lock timeout -k 10 120 /usr/bin/python3 /opt/b/tools/drift_hourly.py --kv --stale-declared-not-read >> /var/log/b/drift-hourly.out 2>&1" % (d, d))
        self.assertEqual(sorted(os.listdir(d)), before)
        for args in (["--print-cron", "--heartbeats", "/x"], ["--print-cron", "--state-dir", "/x"], ["--print-cron"]):
            rc, lines, err = self.printed(args)
            self.assertEqual((rc, lines), (2, ["REFUSED: --print-cron needs --state-dir and --heartbeats"]))

    def test_line_is_read_only_and_quotes_paths(self):
        d = self.d.name
        rc, lines, _ = self.printed(cron_args(d, ["--python", "/my py/python3", "--checkout", "/o'pt/b b", "--logs-dir", "/l o\"g"]))
        line = lines[1]
        for bad in ("--db", "--board-json", "--apply", "--send", "--live"):
            self.assertNotIn(bad, line)
        words = shlex.split(line.split(" ", 5)[5])      # after the 5 time fields
        self.assertEqual(words[0], "BIFROST_HEARTBEATS=%s/st/beats.jsonl" % d)
        self.assertEqual(words[1:3], ["flock", "-n"])
        self.assertEqual(words[4:8], ["timeout", "-k", "10", "120"])
        self.assertEqual(words[8:], ["/my py/python3", "/o'pt/b b/tools/drift_hourly.py", "--kv", FLAG, ">>", "/l o\"g/drift-hourly.out", "2>&1"])
        self.assertEqual(shlex.split(lines[0][2:].split("mkdir -p ")[1]), ["/l o\"g"])


class Hostile(Base):
    def board_run(self, path):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), mock.patch.object(kv_ledger, "open_live", boom):
            rc = dh.main(["--kv", FLAG, "--board-json", path], clock=lambda: 100)
        return rc, out.getvalue(), err.getvalue()

    def test_unsafe_board_files_are_not_checked_exit_2(self):
        d = self.d.name
        good = os.path.join(d, "good.json")
        with open(good, "w") as f:
            f.write("[]")
        paths = {}
        paths["fifo"] = os.path.join(d, "fifo")
        os.mkfifo(paths["fifo"])
        paths["dir"] = os.path.join(d, "adir")
        os.mkdir(paths["dir"])
        paths["symlink"] = os.path.join(d, "link")
        os.symlink(good, paths["symlink"])
        paths["70mb"] = os.path.join(d, "big.json")
        with open(paths["70mb"], "wb") as f:
            f.truncate(70 * 1024 * 1024)
        for name, data in (("utf8", b"[\xff]"), ("nan", b"[NaN]"), ("nan_bare", b"NaN"), ("deep", b"[" * 100000), ("missing", None)):
            paths[name] = os.path.join(d, name + ".json")
            if data is not None:
                with open(paths[name], "wb") as f:
                    f.write(data)
        for name, p in paths.items():
            with self.subTest(name):
                rc, out, err = self.board_run(p)
                self.assertEqual(rc, 2)
                self.assertEqual(out, "drift_hourly %s not_checked (the board could not be read)\n" % STAMP)
                self.assertNotIn("Traceback", err)
        for exc in (KeyboardInterrupt, SystemExit):
            with self.subTest(exc.__name__), mock.patch.object(exit_tick, "_load", side_effect=exc), self.assertRaises(exc):
                self.board_run(good)

    def test_good_board_file_reads_as_before(self):
        p = os.path.join(self.d.name, "b.json")
        items = [{"type": "Issue", "status": "1 Ready for Build", "release": None, "content": {"repository": "insyncalan/clark-plan", "number": 1}}]
        with open(p, "w") as f:
            json.dump(items, f)
        want = shadow_daily.board_from_items(shadow_daily.load_json(p))
        self.assertEqual(want, CLEAN_BOARD)
        seen = []
        real = shadow_daily.board_from_items

        def spy(x):
            seen.append(x)
            return real(x)
        out = io.StringIO()
        stub = Stub(CLEAN_ROWS)
        with contextlib.redirect_stdout(out), mock.patch.object(shadow_daily, "board_from_items", spy), mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: stub):
            rc = dh.main(["--kv", FLAG, "--board-json", p], clock=lambda: 100)
        self.assertEqual(rc, 0)
        self.assertEqual(seen, [items])
        self.assertIn("board=checked diffs=0", out.getvalue())


def doc_text():
    with open(DOC, encoding="utf-8") as f:
        return f.read()


class Doc(unittest.TestCase):
    def test_install_doc_has_the_hourly_and_the_daily_sections(self):
        t = doc_text()
        for w in ("drift_hourly", "drift_daily", "Exit 0", "Exit 1", "Exit 2", FLAG, "--print-cron", "BIFROST_HEARTBEATS", "never `--apply`", "NOT CHECKED", "--closed-log", "--old-merged", "flock -n", "timeout -k 10"):
            self.assertIn(w, t, w)
        self.assertRegex(t, r"(?m)^## .*[Hh]ourly")
        self.assertRegex(t, r"(?m)^## .*[Dd]aily")
        daily = [x for x in t.splitlines() if "drift_daily.py" in x and "flock" in x]
        self.assertEqual(len(daily), 1)
        self.assertNotIn("--apply", daily[0])
        for need in ("--kv", "--closed-log", "--old-merged"):
            self.assertIn(need, daily[0])
        hourly = [x for x in t.splitlines() if "drift_hourly.py" in x and "flock" in x]
        self.assertEqual(len(hourly), 1)
        for bad in ("--db", "--board-json", "--apply"):
            self.assertNotIn(bad, hourly[0])

    def test_doc_cron_line_equals_the_printed_line(self):
        t = doc_text().splitlines()
        cmds = [x.strip() for x in t if "drift_hourly.py --print-cron" in x]
        self.assertEqual(len(cmds), 1)
        argv = shlex.split(cmds[0])
        args = argv[argv.index("--print-cron"):]
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(kv_ledger, "open_live", boom):
            rc = dh.main(args, clock=lambda: 100)
        self.assertEqual(rc, 0)
        printed = out.getvalue().splitlines()
        self.assertEqual(len(printed), 2)
        lines = [x.strip() for x in t]
        self.assertIn(printed[1], lines)
        self.assertIn(printed[0], lines)


if __name__ == "__main__":
    unittest.main()
