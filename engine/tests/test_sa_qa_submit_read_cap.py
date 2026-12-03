"""Row 2098: tools/qa_submit.py `_read` reads at most exit_tick.MAX_INPUT bytes and closes its fd on every path.
More than the cap is ValueError("file too big (over N bytes)") (the text of exit_tick._load); exactly the cap is read.
The cap is patched small (4096) so no test writes a big file. Fds are counted by an injected failure. Hermetic: tmp files, no live KV, no git, no network."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import qa_submit as q  # noqa: E402

MAX = 4096
ORDER = '{"ticket":"T1","need":{},"lines":[]}'
FACTS = '{"ticket":"T1","row":{},"facts":{}}'
TOO_BIG = "file too big (over %d bytes)" % MAX


def fds():
    return len(os.listdir("/proc/self/fd"))


class QaSubmitReadCap(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        p = mock.patch.object(q.exit_tick, "MAX_INPUT", MAX)
        p.start()
        self.addCleanup(p.stop)

    def sized(self, name, head, n):
        """a file of exactly n bytes that starts with the json `head`"""
        p = os.path.join(self.d, name)
        Path(p).write_bytes(head.encode() + b" " * (n - len(head)))
        return p

    def main(self, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = q.main(args, numstat=lambda *a: None, merge_base=lambda *a: "c" * 40)
        return code, out.getvalue(), err.getvalue()

    def db(self):
        return os.path.join(self.d, "x.db")

    def test_read_one_byte_over_is_value_error(self):
        p = self.sized("a.json", ORDER, MAX + 1)
        with self.assertRaises(ValueError) as c:
            q._read(p)
        self.assertEqual(str(c.exception), TOO_BIG)

    def test_read_exactly_max_input_is_read(self):
        t = q._read(self.sized("a.json", ORDER, MAX))
        self.assertIsInstance(t, str)
        self.assertEqual(len(t), MAX)
        self.assertEqual(json.loads(t)["ticket"], "T1")

    def test_open_failure_closes_fd(self):
        p = self.sized("a.json", ORDER, 100)
        before = fds()
        for _ in range(30):
            with mock.patch("builtins.open", side_effect=OSError("boom")):
                try:
                    q._read(p)
                except OSError:
                    pass
        self.assertEqual(fds(), before)

    def test_read_failure_closes_fd(self):
        p = self.sized("a.json", ORDER, 100)
        before = fds()
        for _ in range(30):
            with mock.patch("qa_submit.os.read", side_effect=OSError("boom")):
                with self.assertRaises(OSError):
                    q._read(p)
        self.assertEqual(fds(), before)

    def test_order_file_over_max_is_not_checked(self):
        op = self.sized("o.json", ORDER, MAX + 1)
        code, out, err = self.main([op, "--db", self.db(), "--ticket-facts", os.path.join(self.d, "f.json")])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(err, "not checked: " + TOO_BIG + "\n")

    def test_facts_file_over_max_is_not_checked(self):
        op = self.sized("o.json", ORDER, 100)
        fp = self.sized("f.json", FACTS, MAX + 1)
        code, out, err = self.main([op, "--db", self.db(), "--ticket-facts", fp])
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(err, "not checked: no need of the ticket (" + TOO_BIG + ")\n")

    def test_kv_order_file_over_max_is_not_checked(self):
        op = self.sized("o.json", '{"ticket":"T1"}', MAX + 1)
        with mock.patch.object(q.kv_ledger, "cli_open", return_value=None) as m:
            code, out, err = self.main([op, "--kv"])
        self.assertEqual(code, 2)
        self.assertEqual(err, "not checked: " + TOO_BIG + "\n")
        self.assertEqual(m.call_count, 0)

    def test_order_file_exactly_max_is_read(self):
        op = self.sized("o.json", ORDER, MAX)
        code, out, err = self.main([op, "--db", self.db()])
        self.assertEqual(code, 2)
        self.assertNotIn("too big", err)
        self.assertIn("--ticket-facts", err)

    def test_facts_file_exactly_max_is_read(self):
        op = self.sized("o.json", ORDER, 100)
        fp = self.sized("f.json", FACTS, MAX)
        code, out, err = self.main([op, "--db", self.db(), "--ticket-facts", fp])
        self.assertEqual(code, 2)
        self.assertNotIn("too big", err)
        self.assertTrue(err.startswith("not checked: no need of the ticket ("), err)

    def test_kv_order_file_exactly_max_is_read(self):
        op = self.sized("o.json", '{"ticket":"T1"}', MAX)
        with mock.patch.object(q.kv_ledger, "cli_open", return_value=None) as m:
            code, out, err = self.main([op, "--kv"])
        self.assertEqual(code, 2)
        self.assertEqual(m.call_count, 1)
        self.assertNotIn("too big", err)

    def test_one_byte_reads_still_cap(self):
        real = os.read
        one = lambda fd, n: real(fd, 1)  # noqa: E731
        over = self.sized("a.json", ORDER, MAX + 1)
        exact = self.sized("b.json", ORDER, MAX)
        with mock.patch("qa_submit.os.read", side_effect=one):
            with self.assertRaises(ValueError) as c:
                q._read(over)
            self.assertEqual(str(c.exception), TOO_BIG)
            self.assertEqual(len(q._read(exact)), MAX)

    def test_bad_utf8_is_unicode_decode_error(self):
        p = os.path.join(self.d, "bad.json")
        Path(p).write_bytes(b'{"ticket":"\xff\xfe"}')
        with self.assertRaises(UnicodeDecodeError):
            q._read(p)


if __name__ == "__main__":
    unittest.main()
