"""Row 1933: tools/digest_tick.py calls digest_send.send_digest from the KV plan and the entry checks. Dry by default. Every call is a fake: a fake KV, a temporary state folder, a stub sender;
nothing is sent and the live KV and GitHub are not read."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import digest_tick  # noqa: E402

NOW = 1796000000
DEADLINE = "DL-1"
BAD_FACTS = {"lint": {"pass": False, "codes": ["L1"]}, "stamp": "stale", "tests": ["t::T::t"], "already_on_main": []}


GOOD_FACTS = {"pickup": {"by": "Alan"}, "head": "a" * 40, "depends_on": [], "files": [], "busy": [], "claim": {"owners": ["Stark"]}, "queue_top": "5", "ticket": "5", "five_hash": {"now": "h", "ready": "h"},
              "lint": {"pass": True, "codes": []}, "stamp": "current", "tests": ["t::T::t"], "already_on_main": []}


class FakeLedger:
    """A KVLedger stand-in with rows() and close() only; a write would raise."""
    def __init__(self, rows):
        self.r, self.closed = rows, False

    def rows(self):
        return self.r

    def close(self):
        self.closed = True


class Sender:
    def __init__(self, fail_first=False):
        self.calls, self.fail_first = [], fail_first

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        if self.fail_first and len(self.calls) == 1:
            raise RuntimeError("send returned 1")


class Tick(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.state = os.path.join(self.d, "state")
        os.makedirs(self.state)

    def files(self, queue, facts):
        q, f = os.path.join(self.d, "q.json"), os.path.join(self.d, "f.json")
        Path(q).write_text(json.dumps(queue))
        Path(f).write_text(json.dumps(facts))
        return ["--queue", q, "--facts", f]

    def run_tick(self, args, sender, opener=None, now=NOW):
        out, err = io.StringIO(), io.StringIO()
        rows = {"5": {"row": 5, "stage": 1, "stage_numbering": 2}}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = digest_tick.main(["--state-dir", self.state] + args, opener=opener or (lambda: FakeLedger(rows)), sender=sender, now=now)
        return code, out.getvalue(), err.getvalue()

    def short_args(self):      # a lead with 7 of 10 and an empty queue
        return self.files([], {}) + ["--lead", "Stark", "--have", "7"]

    def entry_args(self):      # a queued ticket that fails lint and review_stamp; the lead is full, so no shortfall line
        return self.files(["5"], {"5": BAD_FACTS}) + ["--lead", "Stark", "--have", "10"]

    def test_the_default_run_sends_and_writes_nothing(self):
        s = Sender()
        code, out, _ = self.run_tick(self.short_args() + ["--deadline", DEADLINE], s)
        self.assertEqual((code, s.calls, os.listdir(self.state)), (0, [], []))
        self.assertIn("Stark: 7 of 10 in Build, short by 3", out)

    def test_each_shortfall_line_is_sent_once(self):
        s = Sender()
        code, _, _ = self.run_tick(self.short_args() + ["--send", "--deadline", DEADLINE], s)
        self.assertEqual(code, 0)
        self.assertEqual(len(s.calls), 1)
        self.assertTrue(s.calls[0][1].startswith("Stark: 7 of 10 in Build, short by 3"))
        self.assertIn(DEADLINE, s.calls[0][1])

    def test_each_entry_line_is_sent_once(self):
        s = Sender()
        code, _, _ = self.run_tick(self.entry_args() + ["--send", "--deadline", DEADLINE], s)
        self.assertEqual(code, 0)
        self.assertEqual(len(s.calls), 2)
        self.assertTrue(all(c[1].startswith("ENTRY BLOCKED") for c in s.calls))
        self.assertIn("lint", s.calls[0][1])
        self.assertIn("stamp on exact hash", s.calls[1][1])

    def test_a_second_run_sends_nothing_again(self):
        args = self.entry_args() + ["--send", "--deadline", DEADLINE]
        s1, s2 = Sender(), Sender()
        self.run_tick(args, s1)
        code, _, _ = self.run_tick(args, s2, now=NOW + 60)
        self.assertEqual((len(s1.calls), len(s2.calls), code), (2, 0, 0))

    def test_send_without_a_deadline_is_refused(self):
        for extra in ([], ["--deadline", "  "]):
            s = Sender()
            code, _, err = self.run_tick(self.short_args() + ["--send"] + extra, s)
            self.assertEqual((code, s.calls, os.listdir(self.state)), (2, [], []))
            self.assertIn("REFUSED", err)

    def test_an_unreadable_kv_sends_nothing(self):
        def opener():
            raise OSError("no kv")
        s = Sender()
        code, out, err = self.run_tick(self.short_args() + ["--send", "--deadline", DEADLINE], s, opener=opener)
        self.assertEqual((code, s.calls, out), (2, [], ""))
        self.assertIn("not checked", err)

    def test_a_failing_send_is_reported_and_the_rest_go(self):
        s = Sender(fail_first=True)
        code, _, err = self.run_tick(self.entry_args() + ["--send", "--deadline", DEADLINE], s)
        self.assertEqual(code, 2)
        texts = [c[1] for c in s.calls]
        self.assertTrue(any(t.startswith("ENTRY BLOCKED") and "stamp on exact hash" in t for t in texts))
        self.assertIn("NOT CHECKED", err)

    def run_rows(self, rows, args, sender=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = digest_tick.main(["--state-dir", self.state] + args, opener=lambda: FakeLedger(rows), sender=sender or Sender(), now=NOW)
        return code, out.getvalue(), err.getvalue()

    def test_a_ticket_that_passes_the_entry_check_gives_no_message(self):
        from bifrost import entry_check
        self.assertEqual(entry_check.entry_check(dict(GOOD_FACTS))["result"], "pass")
        s = Sender()
        code, out, _ = self.run_tick(self.files(["5"], {"5": GOOD_FACTS}) + ["--lead", "Stark", "--have", "10", "--send", "--deadline", DEADLINE], s)
        self.assertEqual((code, s.calls, out), (0, [], ""))

    def test_a_missing_ticket_a_wrong_stage_and_no_facts_give_no_entry_line(self):
        # Ticket 1933 names no entry line for these; entry lines are for a refused entry check only, so they are not checked here and give none
        rows = {"6": {"row": 6, "stage": 2, "stage_numbering": 2}, "7": {"row": 7, "stage": 1, "stage_numbering": 2}}
        s = Sender()
        code, out, _ = self.run_rows(rows, self.files(["9", "6", "7"], {"9": BAD_FACTS, "6": BAD_FACTS}) + ["--lead", "Stark", "--have", "10", "--send", "--deadline", DEADLINE], s)
        self.assertEqual((code, s.calls, out), (0, [], ""))

    def test_a_run_without_have_is_the_not_checked_lead_line(self):
        # Q3 ruling: with no --have the line is the approved 'not checked' line
        s = Sender()
        code, _, _ = self.run_tick(self.files([], {}) + ["--lead", "Stark", "--send", "--deadline", DEADLINE], s)
        self.assertEqual(code, 0)
        self.assertEqual(len(s.calls), 1)
        self.assertTrue(s.calls[0][1].startswith("Stark: not checked: the Build count of this lead was not read"))

    def test_a_garbled_queue_or_facts_file_is_not_checked_and_sends_nothing(self):
        bad = os.path.join(self.d, "bad.json")
        Path(bad).write_text("{not json")
        good = self.files([], {})
        for flag, i in (("--queue", 1), ("--facts", 3)):
            args = list(good) + ["--lead", "Stark", "--have", "7", "--send", "--deadline", DEADLINE]
            args[args.index(flag) + 1] = bad
            s = Sender()
            code, out, err = self.run_tick(args, s)
            self.assertEqual((code, s.calls, out), (2, [], ""))
            self.assertIn("not checked", err)

    def test_a_dry_run_without_a_deadline_prints_the_bare_lines(self):
        s = Sender()
        code, out, _ = self.run_tick(self.short_args(), s)
        self.assertEqual((code, s.calls, os.listdir(self.state)), (0, [], []))
        self.assertEqual(out.strip(), "Stark: 7 of 10 in Build, short by 3 (the queue is empty)")

    def test_a_dry_run_prints_the_entry_lines_with_the_deadline_suffix(self):
        s = Sender()
        code, out, _ = self.run_tick(self.entry_args() + ["--deadline", DEADLINE], s)
        self.assertEqual((code, s.calls), (0, []))
        self.assertEqual(out.splitlines(), ["ENTRY BLOCKED 5: lint not checked or failed digest DL-1", "ENTRY BLOCKED 5: stamp on exact hash not checked or failed digest DL-1"])

    def test_a_dry_run_exits_2_when_a_queued_ticket_stage_is_unreadable(self):
        s = Sender()
        code, _, err = self.run_rows({"5": {"row": 5, "stage": 9, "stage_numbering": 2}}, self.files(["5"], {"5": BAD_FACTS}) + ["--lead", "lead-a", "--have", "10"], s)
        self.assertEqual((code, s.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 5", err)
        self.assertNotIn("NOT CHECKED: NOT CHECKED", err)

    def test_send_mode_prints_every_message(self):
        s = Sender()
        _, out, _ = self.run_tick(self.entry_args() + ["--send", "--deadline", DEADLINE], s)
        self.assertEqual(out.splitlines(), [c[1] for c in s.calls])
        self.assertEqual(len(out.splitlines()), 2)

    def test_entry_lines_go_before_the_shortfall_line(self):
        s = Sender()
        self.run_tick(self.files(["5"], {"5": BAD_FACTS}) + ["--lead", "lead-a", "--have", "7", "--send", "--deadline", DEADLINE], s)
        texts = [c[1] for c in s.calls]
        self.assertEqual(len(texts), 3)
        self.assertTrue(texts[0].startswith("ENTRY BLOCKED") and texts[1].startswith("ENTRY BLOCKED"))
        self.assertTrue(texts[2].startswith("lead-a: 7 of 10 in Build, short by 3"))

    def test_the_shortfall_counts_the_entries_of_this_sweep(self):
        s = Sender()
        code, out, _ = self.run_tick(self.files(["5"], {"5": GOOD_FACTS}) + ["--lead", "lead-a", "--have", "7"], s)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "lead-a: 8 of 10 in Build, short by 2 (no enterable ticket in the queue)")

    def test_the_limit_sets_the_of_number(self):
        _, out, _ = self.run_tick(self.files([], {}) + ["--lead", "lead-a", "--have", "7", "--limit", "8"], Sender())
        self.assertEqual(out.strip(), "lead-a: 7 of 8 in Build, short by 1 (the queue is empty)")

    def test_a_failed_kv_key_is_a_not_checked_line_exit_2(self):
        k = FakeLedger({})
        k.failed_lines = lambda: ["NOT CHECKED: read of ticket 9 failed: Boom"]
        s = Sender()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = digest_tick.main(["--state-dir", self.state] + self.short_args(), opener=lambda: k, sender=s, now=NOW)
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue(), "NOT CHECKED: read of ticket 9 failed: Boom\n")

    def test_a_failed_send_is_exact_escalated_and_retried_the_same_day(self):
        line1 = "ENTRY BLOCKED 5: lint not checked or failed"
        args = self.entry_args() + ["--send", "--deadline", DEADLINE]
        s1, s2 = Sender(fail_first=True), Sender()
        code, _, err = self.run_tick(args, s1)
        self.assertEqual((code, err), (2, "NOT CHECKED: send of '%s' failed\n" % line1))
        texts = [c[1] for c in s1.calls]
        for who in digest_tick.notifier.ESCALATE_TO:
            self.assertIn((who, "send failed (%s): %s digest DL-1" % (digest_tick.notifier.ESCALATE_TO[0], line1)), [(c[0], c[1]) for c in s1.calls])
        self.assertEqual(sum(1 for t in texts if t.startswith("ENTRY BLOCKED 5: stamp")), 1)
        code2, _, err2 = self.run_tick(args, s2, now=NOW + 60)
        self.assertEqual((code2, err2, [c[1] for c in s2.calls]), (0, "", [line1 + " digest DL-1"]))


class Wo(unittest.TestCase):
    def test_wo_sender_runs_the_daily_cut_command(self):
        with mock.patch.object(digest_tick.os.path, "exists", return_value=True), mock.patch.object(digest_tick.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0)
            digest_tick.wo_sender("Jarvis", "x" * 1000, "k")
        args, kw = run.call_args
        self.assertEqual(args[0], ["python3", digest_tick.WO, "send", "--from", "wanda", "--lead", "jarvis", "--no-gh", "x" * 900])
        self.assertEqual((kw["cwd"], kw["capture_output"], kw["timeout"]), (os.path.dirname(digest_tick.WO), True, 60))

    def test_a_nonzero_exit_gives_the_not_checked_send_line(self):
        d = tempfile.mkdtemp()
        q, f = os.path.join(d, "q.json"), os.path.join(d, "f.json")
        Path(q).write_text("[]")
        Path(f).write_text("{}")
        err = io.StringIO()
        with mock.patch.object(digest_tick.os.path, "exists", return_value=True), mock.patch.object(digest_tick.subprocess, "run", return_value=mock.Mock(returncode=1)), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = digest_tick.main(["--state-dir", d, "--queue", q, "--facts", f, "--lead", "Stark", "--have", "7", "--send", "--deadline", DEADLINE],
                                    opener=lambda: FakeLedger({}), now=NOW)
        self.assertEqual(code, 2)
        self.assertIn("NOT CHECKED: send of 'Stark: 7 of 10 in Build, short by 3 (the queue is empty)' failed", err.getvalue())

    def test_a_missing_wo_py_raises(self):
        with mock.patch.object(digest_tick.os.path, "exists", return_value=False), self.assertRaises(RuntimeError):
            digest_tick.wo_sender("Jarvis", "x", "k")


class NonRegularInputs(unittest.TestCase):
    """A --queue/--facts that is not a regular file (a symlink counts) is refused before it is opened. The tool runs as a subprocess with a hard timeout so a regression fails in 5 s and never hangs."""
    def tool(self, *args):
        tool = str(ROOT / "tools" / "digest_tick.py")
        return subprocess.run([sys.executable, tool, "--lead", "Stark"] + list(args), capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)

    def check(self, flag, path):
        r = self.tool(flag, path)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(r.stdout, "")
        self.assertEqual([l for l in r.stderr.splitlines() if l.startswith("NOT CHECKED")], ["NOT CHECKED: %s is not a regular file" % os.path.basename(path)])

    def test_a_fifo_is_refused_for_each_flag(self):
        d = tempfile.mkdtemp()
        fifo = os.path.join(d, "q.fifo")
        os.mkfifo(fifo)
        self.check("--queue", fifo)
        self.check("--facts", fifo)

    def test_a_symlink_to_a_fifo_is_refused_at_once(self):
        d = tempfile.mkdtemp()
        fifo, link = os.path.join(d, "q.fifo"), os.path.join(d, "link.json")
        os.mkfifo(fifo)
        os.symlink(fifo, link)
        self.check("--queue", link)

    def test_a_symlink_to_a_regular_file_is_refused(self):
        d = tempfile.mkdtemp()
        real, link = os.path.join(d, "q.json"), os.path.join(d, "link.json")
        Path(real).write_text("[]")
        os.symlink(real, link)
        self.check("--queue", link)
        self.check("--facts", link)

    def test_a_folder_is_refused(self):
        self.check("--facts", tempfile.mkdtemp())

    def test_a_file_swapped_for_a_fifo_after_the_check_cannot_hang_the_tool(self):
        """The path is read through ONE open: the swap happens right after open_regular, a second open of the path would block on the FIFO."""
        d = tempfile.mkdtemp()
        q = os.path.join(d, "q.json")
        Path(q).write_text("[]")
        real, calls = digest_tick.exit_tick.open_regular, []

        def swapping(path, flags, *a):
            fd = real(path, flags, *a)
            calls.append(path)
            os.unlink(path)
            os.mkfifo(path)
            return fd
        res = []

        def go():
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                res.append(digest_tick.main(["--queue", q, "--lead", "Stark"], opener=lambda: FakeLedger({}), sender=Sender(), now=NOW))
        with mock.patch.object(digest_tick.exit_tick, "open_regular", swapping):
            th = threading.Thread(target=go, daemon=True)
            th.start()
            th.join(5)
        self.assertFalse(th.is_alive(), "the tool hung on the swapped path")
        self.assertEqual((res, calls), ([0], [q]))

    def test_dev_zero_is_refused(self):
        if not os.path.exists("/dev/zero"):
            return      # a box without it has nothing to refuse
        self.check("--queue", "/dev/zero")


class HaveBound(unittest.TestCase):
    def parse(self, have):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            digest_tick.main(["--lead", "Stark", "--have", have], opener=lambda: FakeLedger({}), sender=Sender(), now=NOW)
        return cm.exception.code, err.getvalue()

    def test_a_negative_or_huge_or_odd_have_is_a_usage_error(self):
        for have in ("-5", "1000001", "abc", "2.5"):
            code, err = self.parse(have)
            self.assertEqual(code, 2, have)
            self.assertIn("--have must be a whole number 0..1000000", err)

    def test_a_space_a_newline_a_plus_or_another_script_of_digits_is_refused(self):
        for have in (" 1", "1\n", "+1", "\uff11\uff12", "\u0663"):
            code, err = self.parse(have)
            self.assertEqual(code, 2, repr(have))
            self.assertIn("--have must be a whole number 0..1000000", err)
            self.assertNotIn("Traceback", err)

    def test_the_ends_of_the_range_are_accepted(self):
        for have in (0, 1000000):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = digest_tick.main(["--lead", "Stark", "--have", str(have)], opener=lambda: FakeLedger({}), sender=Sender(), now=NOW)
            self.assertEqual(code, 0, have)


class Doc(unittest.TestCase):
    def test_the_install_document_names_the_command(self):
        t = (ROOT / "docs" / "digest-tick-install.md").read_text(encoding="utf-8")
        self.assertIn("tools/digest_tick.py", t)
        self.assertIn("no cron line", t.lower())


if __name__ == "__main__":
    unittest.main()
