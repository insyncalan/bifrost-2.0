"""Pure parts of live_kv/check_moves.py (log line check) and live_kv/check_reads.py (read-only bucket proxy). No bucket, no store."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from live_kv import check_moves as m  # noqa: E402
from live_kv import check_reads as r  # noqa: E402

T = "01-12-2026 04:42:11 Dubai"


class LogLine(unittest.TestCase):
    def test_item_row(self):
        l = "\t".join([T, "back_move", "row 1678", "by Hawkeye", "stage 2 -> 1; title a -> b", "reason: back_move to 1", "APPLIED", "rev 85076"])
        self.assertTrue(m.log_line_ok(l, "1678", "Hawkeye", "back_move", ("stage",)))
        self.assertFalse(m.log_line_ok(l, "1678", "Other", "back_move", ("stage",)))
        self.assertFalse(m.log_line_ok(l, "1678", "Hawkeye", "back_move", ("sub_state",)))

    def test_non_item_key(self):
        l = "\t".join([T, "check_moves", "key _test/step1", "by check-moves", "changed row,stage,title", "reason: live check create", "APPLIED", "rev 12"])
        self.assertTrue(m.log_line_ok(l, "_test/step1", "check-moves", "check_moves", ("row", "stage", "title")))
        self.assertFalse(m.log_line_ok(l, "_test/other", "check-moves", "check_moves"))
        self.assertFalse(m.log_line_ok(l, "_test/step1", "check-moves", "back_move"))

    def test_with_reason_and_real_shape(self):
        l = "\t".join([T, "back_move", "key _test/step1", "by check-moves", "changed stage", "reason: back_move to 1", "APPLIED", "rev 85076"])
        self.assertTrue(m.log_line_ok(l, "_test/step1", "check-moves", "back_move", ("stage",)))
        self.assertNotIn("stage 2 -> 1", l)

    def test_malformed(self):
        for l in ("", None, "a\tb", "\t".join([T, "back_move", "key _test/step1", "by x", "changed stage", "reason: r", "APPLIED", "rev ?"]),
                  "\t".join([T, "back_move", "key _test/step1", "by x", "changed stage", "reason: r", "PENDING", "rev 3"])):
            self.assertFalse(m.log_line_ok(l, "_test/step1", "x", "back_move", ("stage",)), l)

    def test_expected_fields(self):
        self.assertEqual(m.expected_log_fields("_test/step1", "x", "c", ("stage",)), ["c", "key _test/step1", "by x", "stage"])
        self.assertEqual(m.expected_log_fields("12", "x", "c")[1], "row 12")


class ReadOnly(unittest.TestCase):
    def test_writes_refused(self):
        inner = mock.MagicMock()
        p = r.ReadOnlyBucket(inner)
        for n in ("put", "update", "create", "delete", "purge"):
            with self.assertRaises(AssertionError) as c:
                getattr(p, n)("k", b"v")
            self.assertEqual(str(c.exception), "write attempted: %s" % n)
            getattr(inner, n).assert_not_called()
        self.assertEqual(p.attempts, ["put", "update", "create", "delete", "purge"])

    def test_reads_forwarded(self):
        inner = mock.MagicMock()
        p = r.ReadOnlyBucket(inner)
        p.get("k")
        p.keys()
        p.history("k")
        inner.get.assert_called_once_with("k")
        inner.keys.assert_called_once_with()
        inner.history.assert_called_once_with("k")
        self.assertEqual(p.attempts, [])


if __name__ == "__main__":
    unittest.main()
