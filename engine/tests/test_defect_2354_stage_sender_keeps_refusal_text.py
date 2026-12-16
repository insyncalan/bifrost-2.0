"""Row 2354: build_progress_tick.dume_stage_sender keeps the Dum-E client's refusal text (detail.error, then detail.reason, then error; escaped; at most 200 chars) when the status is error or queued.
No answer at all, or an answer with no text, stays QueueUnreachable. Fakes only: the tower client is a function returning a dict."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
import build_progress_tick as bpt  # noqa: E402
from bifrost import kv_ledger  # noqa: E402


def sender(reply):
    return bpt.dume_stage_sender(lambda *a, **k: reply)


def call(reply):
    return sender(reply)("ledger.correct", "10", {"stage": 1}, "k", "u", "r")


class RefusalText(unittest.TestCase):
    def refused(self, reply):
        with self.assertRaises(kv_ledger.NotChecked) as cm:
            call(reply)
        return cm.exception

    def test_ap1_error_keeps_detail_error(self):
        e = self.refused({"status": "error", "detail": {"error": "stage 1 needs a ready_hash"}})
        self.assertNotIsInstance(e, kv_ledger.QueueUnreachable)
        self.assertIn("stage 1 needs a ready_hash", str(e))
        self.assertIn("NOT CHECKED", str(e))

    def test_ap2_queued_keeps_detail_reason_when_no_detail_error(self):
        e = self.refused({"status": "queued", "detail": {"reason": "client refused: bad key"}})
        self.assertNotIsInstance(e, kv_ledger.QueueUnreachable)
        self.assertIn("client refused: bad key", str(e))

    def test_ap3_top_level_error_is_the_last_source(self):
        e = self.refused({"status": "error", "error": "top text"})
        self.assertIn("top text", str(e))
        e = self.refused({"status": "error", "error": "top text", "detail": {"reason": "reason text"}})
        self.assertIn("reason text", str(e))
        self.assertNotIn("top text", str(e))
        e = self.refused({"status": "error", "error": "top text", "detail": {"error": "err text", "reason": "reason text"}})
        self.assertIn("err text", str(e))
        self.assertNotIn("reason text", str(e))

    def test_ap4_no_answer_and_no_text_stay_queue_unreachable(self):
        for reply in (None, "x", {}, {"status": None}, {"status": "error"}, {"status": "queued", "detail": {}},
                      {"status": "error", "detail": {"error": "", "reason": None}, "error": ""}):
            with self.assertRaises(kv_ledger.QueueUnreachable, msg=repr(reply)):
                call(reply)

    def test_ap5_text_is_escaped_and_cut_to_200(self):
        e = self.refused({"status": "error", "detail": {"error": "a\nNOT CHECKED: forged\x00" + "z" * 500}})
        s = str(e)
        self.assertNotIn("\n", s)
        self.assertNotIn("\x00", s)
        self.assertIn("\\x0a", s)
        tail = s.split("answered", 1)[1]
        self.assertLessEqual(len(tail), 200 + 120, tail)
        self.assertNotIn("z" * 201, s)

    def test_ap6_done_conflict_and_non_string_text(self):
        r = {"status": "done"}
        self.assertIs(call(r), r)
        e = self.refused({"status": "conflict", "detail": {"error": "x"}})
        self.assertNotIsInstance(e, kv_ledger.QueueUnreachable)
        e = self.refused({"status": "error", "detail": {"error": {"a": 1}}, "error": "fallback"})
        self.assertIn("fallback", str(e))


if __name__ == "__main__":
    unittest.main()
