"""Row 1933: tools/digest_tick.py calls digest_send.send_digest from the KV plan and the entry checks. Dry by default. Every call is a fake: a fake KV, a temporary state folder, a stub sender;
nothing is sent and the live KV and GitHub are not read."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import digest_tick  # noqa: E402

NOW = 1796000000
DEADLINE = "DL-1"
BAD_FACTS = {"lint": {"pass": False, "codes": ["L1"]}, "stamp": "stale", "tests": ["t::T::t"], "already_on_main": []}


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


class Doc(unittest.TestCase):
    def test_the_install_document_names_the_command(self):
        t = (ROOT / "docs" / "digest-tick-install.md").read_text(encoding="utf-8")
        self.assertIn("tools/digest_tick.py", t)
        self.assertIn("no cron line", t.lower())


if __name__ == "__main__":
    unittest.main()
