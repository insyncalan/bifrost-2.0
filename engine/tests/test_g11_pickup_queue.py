"""Plan row 1962 (G11): tools/pickup_queue.py, the read-only producer of the pickup queue file.
The KV reader and the clock are injected fakes: no live KV, no Dum-E, no wo.py, no crontab, no real clock. No test is skipped."""
import contextlib
import datetime
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import pickup_queue  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 2, 20, 0, tzinfo=DUBAI)
ROWS = {"30": {"stage": 1, "stage_numbering": 2}, "10": {"stage": 1, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}}      # 3 rows: 2 ready, 1 not


def slurp(path, mode="rb"):
    with open(path, mode) as f:
        return f.read()


def spit(path, data):
    with open(path, "wb") as f:
        f.write(data)


def reader_of(rows, notes=()):
    return lambda: (rows, list(notes))


def raising(exc):
    def r():
        raise exc
    return r


@contextlib.contextmanager
def guard(seconds=5):
    """a FIFO that would block ends the test with a failure instead of hanging the run"""
    def boom(*_):
        raise AssertionError("hung for %d s" % seconds)
    old = signal.signal(signal.SIGALRM, boom)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.target = os.path.join(self.dir, "queue.json")
        self.lines = []

    def run_main(self, argv, reader=None, now=NOW):
        with guard():
            rc = pickup_queue.main(argv, reader=reader or reader_of(ROWS), now=now, out=self.lines.append)
        return rc

    def text(self):
        return "\n".join(self.lines)

    def files(self):
        return sorted(os.listdir(self.dir))

    def old_file(self, data=b'["999"]'):
        spit(self.target, data)
        return data

    def assert_not_checked(self, rc):
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", self.text())


class Queue(Base):
    def test_only_ready_rows_are_listed_in_queue_order(self):
        rc = self.run_main(["--write", self.target])
        self.assertEqual(rc, 0, self.text())
        with open(self.target) as f:
            self.assertEqual(json.load(f), ["10", "30"])
        self.assertEqual(self.files(), ["queue.json"])

    def test_dry_writes_nothing(self):
        rc = self.run_main([])
        self.assertEqual(rc, 0, self.text())
        self.assertEqual(self.files(), [])
        self.assertIn('["10", "30"]', self.text())
        self.assertIn("mode=dry", self.text())

    def test_the_kv_is_only_read(self):
        calls = []

        class FakeKV:
            def rows(self):
                calls.append("rows")
                return dict(ROWS)

            def failed_lines(self):
                calls.append("failed_lines")
                return []

            def close(self):
                calls.append("close")

            def __getattr__(self, name):
                raise AssertionError("the KV was touched through %s" % name)

        def no_call(*a, **k):
            raise AssertionError("a process was started")
        with mock.patch.object(pickup_queue.kv_ledger, "open_live", return_value=FakeKV()) as op, \
                mock.patch.object(subprocess, "run", no_call), mock.patch.object(subprocess, "Popen", no_call), mock.patch.object(os, "system", no_call):
            with guard():
                rc = pickup_queue.main([], now=NOW, out=self.lines.append)      # the real reader, over the fake KV
        self.assertEqual(rc, 0, self.text())
        self.assertEqual(op.call_args[1]["by"], "pickup-queue")
        self.assertEqual(calls, ["rows", "failed_lines", "close"])
        src = slurp(os.path.join(ROOT, "tools", "pickup_queue.py"), "r")
        for word in (".move(", ".put(", ".update(", ".create(", ".delete(", "guard.write", "import subprocess", "dume_client"):
            self.assertNotIn(word, src, word)

    def test_an_unread_kv_or_no_ready_row_is_not_checked_and_the_old_file_stays(self):
        old = self.old_file()
        rc = self.run_main(["--write", self.target], reader=raising(OSError("down")))
        self.assert_not_checked(rc)
        self.assertEqual(slurp(self.target), old)
        self.lines.clear()
        rc = self.run_main(["--write", self.target], reader=reader_of({"20": {"stage": 2, "stage_numbering": 2}, "5": {"stage": 5, "stage_numbering": 2}}))
        self.assert_not_checked(rc)
        self.assertIn("no ready row", self.text())
        self.assertEqual(slurp(self.target), b"[]\n")      # row 2173: after a successful read with no Ready row the old list is replaced by []
        self.assertEqual(self.files(), ["queue.json"])

    def test_the_write_is_atomic_and_a_bad_target_is_refused(self):
        order, real_open, real_fsync, real_replace = [], os.open, os.fsync, os.replace
        flags = {}

        def op(path, fl, *a, **k):
            if str(path).startswith(self.dir) and fl & os.O_CREAT:
                flags[path] = fl
            return real_open(path, fl, *a, **k)

        def fs(fd):
            order.append("fsync")
            return real_fsync(fd)

        def rep(a, b):
            order.append("replace")
            self.assertTrue(os.path.exists(a))      # the temp file is there until the rename
            return real_replace(a, b)
        with mock.patch.object(os, "open", op), mock.patch.object(os, "fsync", fs), mock.patch.object(os, "replace", rep):
            self.assertEqual(self.run_main(["--write", self.target]), 0, self.text())
        self.assertEqual(order, ["fsync", "replace"])
        (tmp, fl), = flags.items()
        self.assertEqual(os.path.dirname(tmp), self.dir)
        self.assertNotEqual(tmp, self.target)
        self.assertTrue(fl & os.O_EXCL and fl & os.O_NOFOLLOW and fl & os.O_NONBLOCK)
        self.assertEqual(self.files(), ["queue.json"])
        # three bad targets: a link, a FIFO, a folder
        real = os.path.join(self.dir, "real.json")
        spit(real, b"keep")
        link, fifo, folder = (os.path.join(self.dir, n) for n in ("link.json", "fifo.json", "folder.json"))
        os.symlink(real, link)
        os.mkfifo(fifo)
        os.mkdir(folder)
        for bad in (link, fifo, folder):
            self.lines.clear()
            self.assert_not_checked(self.run_main(["--write", bad]))
        self.assertEqual(slurp(real), b"keep")
        self.assertTrue(stat.S_ISFIFO(os.lstat(fifo).st_mode) and os.path.islink(link) and os.path.isdir(folder))

    def test_the_doc_names_the_producer_and_the_exit_gap(self):
        doc = slurp(os.path.join(ROOT, "docs", "pickup-tick-install.md"), "r")
        m = re.search(r"^## The queue file \(row 1962\)\n(.*?)(?=^## |\Z)", doc, re.S | re.M)
        self.assertTrue(m, "no section 'The queue file (row 1962)'")
        sec = m.group(1)
        self.assertIn("tools/pickup_queue.py", sec)      # fact 1: who makes the queue file
        self.assertIn("python3 tools/pickup_queue.py --write", sec)      # fact 2: the command
        self.assertIn("dry", sec)
        self.assertIn("absolute", sec)      # a relative path is made absolute
        self.assertRegex(sec, r"exit-tickets\.json.*exit-facts\.json.*no producer|no producer.*exit-tickets\.json.*exit-facts\.json")      # fact 3: the exit files


class Hostile(Base):
    def refused(self, target):
        self.assert_not_checked(self.run_main(["--write", target]))

    def test_fifo_target_does_not_hang_and_stays(self):
        os.mkfifo(self.target)
        self.refused(self.target)
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.target).st_mode))
        self.assertEqual(self.files(), ["queue.json"])

    def test_symlink_target_is_refused_and_the_linked_file_stays(self):
        real = os.path.join(self.dir, "real.json")
        spit(real, b"keep")
        os.symlink(real, self.target)
        self.refused(self.target)
        self.assertEqual(slurp(real), b"keep")
        self.assertEqual(self.files(), ["queue.json", "real.json"])

    def test_dangling_link_target_is_refused_and_nothing_is_made(self):
        os.symlink(os.path.join(self.dir, "nowhere"), self.target)
        self.refused(self.target)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "nowhere")))
        self.assertEqual(self.files(), ["queue.json"])

    def test_folder_target_is_refused(self):
        os.mkdir(self.target)
        self.refused(self.target)
        self.assertEqual(os.listdir(self.target), [])

    def test_dev_null_target_is_refused(self):
        before = os.lstat("/dev/null").st_mode
        self.refused("/dev/null")
        self.assertEqual(os.lstat("/dev/null").st_mode, before)
        self.assertEqual(self.files(), [])

    def test_a_refused_target_leaves_an_old_regular_file_alone_when_the_kv_fails(self):
        old = self.old_file(b"\xff\xfe not json")
        self.assert_not_checked(self.run_main(["--write", self.target], reader=raising(OSError("x"))))
        self.assertEqual(slurp(self.target), old)

    def test_a_temp_file_that_is_a_link_or_a_fifo_is_refused(self):
        for make in (lambda p: os.symlink(os.path.join(self.dir, "elsewhere"), p), os.mkfifo):
            tmp = os.path.join(self.dir, "fixed.tmp")
            make(tmp)
            self.lines.clear()
            with mock.patch.object(pickup_queue, "temp_name", return_value=tmp):
                self.assert_not_checked(self.run_main(["--write", self.target]))
            self.assertFalse(os.path.exists(self.target))
            self.assertFalse(os.path.exists(os.path.join(self.dir, "elsewhere")))
            os.unlink(tmp)

    def test_a_failed_rename_removes_the_temp_and_keeps_the_old_file(self):
        old = self.old_file()
        with mock.patch.object(os, "replace", side_effect=OSError("no")):
            self.assert_not_checked(self.run_main(["--write", self.target]))
        self.assertEqual(slurp(self.target), old)
        self.assertEqual(self.files(), ["queue.json"])

    def test_a_failed_write_is_not_swallowed(self):
        old = self.old_file()
        with mock.patch.object(os, "write", side_effect=OSError("disk full")):
            self.assert_not_checked(self.run_main(["--write", self.target]))
        self.assertEqual(slurp(self.target), old)
        self.assertEqual(self.files(), ["queue.json"])

    def test_a_failed_fsync_is_not_swallowed(self):
        with mock.patch.object(os, "fsync", side_effect=OSError("io")):
            self.assert_not_checked(self.run_main(["--write", self.target]))
        self.assertEqual(self.files(), [])

    def test_a_folder_that_is_not_there_is_not_checked(self):
        self.assert_not_checked(self.run_main(["--write", os.path.join(self.dir, "nope", "q.json")]))
        self.assertEqual(self.files(), [])

    def test_reader_errors_without_a_traceback(self):
        for exc in (RecursionError("deep"), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad"), ValueError("v"), KeyError("k")):
            self.lines.clear()
            self.assert_not_checked(self.run_main([], reader=raising(exc)))
            self.assertIn(type(exc).__name__, self.text())

    def test_a_kv_result_that_is_not_a_dict_is_not_checked(self):
        for bad in (["1", "2"], None, "text", 5, ({"1": {"stage": 1}},), ([1], [])):
            self.lines.clear()
            self.assert_not_checked(self.run_main([], reader=lambda b=bad: b))

    def test_odd_rows_are_not_ready_and_never_raise(self):
        rows = {"1": None, "2": [], "3": {"stage": "1", "stage_numbering": 2}, "4": {"stage": True, "stage_numbering": 2}, "5": {"stage": 1, "sub_state": "bogus", "stage_numbering": 2}, "6": {"stage": 1, "stage_numbering": 9},
                "x": {"stage": 1, "stage_numbering": 2}, "²": {"stage": 1, "stage_numbering": 2}, "": {"stage": 1, "stage_numbering": 2}, "7": {"stage": 1, "stage_numbering": 2}}
        self.assertEqual(self.run_main([], reader=reader_of(rows)), 0, self.text())
        self.assertIn('["7"]', self.text())

    def test_printed_text_survives_a_lone_surrogate(self):
        def strict(s):
            s.encode("utf-8")
            self.lines.append(s)
        for argv in (["--write", os.path.join(self.dir, "q\udc80.json")], ["--write", os.path.join(self.dir, "nope\udcff", "q.json")]):
            self.lines.clear()
            with guard():
                pickup_queue.main(argv, reader=reader_of(ROWS), now=NOW, out=strict)
            self.assertTrue(self.lines)
        self.lines.clear()
        with guard():
            rc = pickup_queue.main([], reader=reader_of(ROWS, ["NOT CHECKED: read of ticket 5 failed: \udc80Err\n7"]), now=NOW, out=strict)
        self.assertEqual(rc, 2)
        self.assertNotIn("\n7", "".join(self.lines))      # no forged line from a control character

    def test_a_relative_target_is_made_absolute(self):
        old = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, old)
        self.assertEqual(self.run_main(["--write", "rel.json"]), 0, self.text())
        self.assertIn(os.path.join(os.path.realpath(self.dir), "rel.json"), self.text().replace(self.dir, os.path.realpath(self.dir)))
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "rel.json")))
        self.assertNotIn("written=rel.json", self.text())

    def test_a_failed_key_is_not_checked_exit_2_and_the_good_keys_are_still_listed(self):
        note = "NOT CHECKED: read of ticket 40 failed: TimeoutError"
        self.assert_not_checked(self.run_main([], reader=reader_of(ROWS, [note])))
        self.assertIn(note, self.text())
        self.assertIn('["10", "30"]', self.text())
        self.assertEqual(self.files(), [])

    def test_write_with_a_failed_key_writes_nothing_and_the_old_file_stays(self):
        note = "NOT CHECKED: read of ticket 40 failed: TimeoutError"
        old = self.old_file()
        self.assert_not_checked(self.run_main(["--write", self.target], reader=reader_of(ROWS, [note])))
        self.assertEqual(slurp(self.target), old)
        self.assertEqual(self.files(), ["queue.json"])
        self.assertIn(note, self.text())
        self.assertIn('["10", "30"]', self.text())
        self.assertNotIn("written=" + self.target, self.text())
        self.lines.clear()
        os.unlink(self.target)
        self.assert_not_checked(self.run_main(["--write", self.target], reader=reader_of(ROWS, [note])))
        self.assertEqual(self.files(), [])

    def test_all_keys_failed_is_exit_2_and_nothing_is_listed(self):
        notes = ["NOT CHECKED: read of ticket 40 failed: TimeoutError", "NOT CHECKED: read of ticket 41 failed: OSError"]
        old = self.old_file()
        self.assert_not_checked(self.run_main(["--write", self.target], reader=reader_of({}, notes)))
        for n in notes:
            self.assertIn(n, self.text())
        self.assertNotIn("[", self.text())
        self.assertNotIn("pickup-queue ", self.text())
        self.assertEqual(slurp(self.target), old)

    def test_ready_means_engine_view_and_nothing_else(self):
        with mock.patch.object(pickup_queue.kv_ledger, "engine_view", side_effect=lambda r: (1, False) if r.get("mark") else (None, False)) as ev:
            self.assertEqual(self.run_main([], reader=reader_of({"5": {"stage": 7, "mark": 1}, "6": {"stage": 1}})), 0, self.text())
        self.assertIn('["5"]', self.text())
        self.assertEqual(ev.call_count, 2)
        self.lines.clear()
        new_numbering = {"4": {"stage": 1, "stage_numbering": 2}, "9": {"stage": 7}, "8": {"stage": 1, "sub_state": "qa"}}
        self.assertEqual(self.run_main([], reader=reader_of(new_numbering)), 0)
        self.assertIn('["4"]', self.text())

    def test_stopped_rows_come_first_oldest_stop_first(self):
        rows = {"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "stopped": {"at": 200, "reason": "r", "by": "x"}}, "3": {"stage": 1, "stage_numbering": 2, "stopped": {"at": 100, "reason": "r", "by": "x"}},
                "4": {"stage": 1, "stage_numbering": 2, "stopped": {"at": "bad"}}}
        self.assertEqual(self.run_main([], reader=reader_of(rows)), 0, self.text())
        self.assertIn('["3", "2", "1", "4"]', self.text())

    def test_the_clock_is_the_injected_one(self):
        self.run_main([])
        self.assertIn("2026-12-02 20:00", self.text())

    def test_bad_flags_exit_2(self):
        self.assertEqual(self.run_main(["--nope"]), 2)
        self.assertEqual(self.run_main(["--write"]), 2)


if __name__ == "__main__":
    unittest.main()
