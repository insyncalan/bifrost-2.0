"""Row 2043 follow-up (tests only) for tools/qa_submit.py: pins for the need checks of PR 848 that the first test file left open.
Dry run compares the ticket head; the head compare sees a difference after the first character; a non-bool ticket need is refused even when the order says the same;
a too-deep ticket need file is one 'not checked' line; a cause is cut at 150 characters; the exact reason texts; the default readers are qa_tick.git_numstat (diff) and qa_tick.git_merge_base (base).
Fakes only: a temp ledger file, fake readers, no live KV, no git."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import qa_submit as q  # noqa: E402
import qa_tick  # noqa: E402
from tests.test_g11_qa_feed import DIFF, facts, row  # noqa: E402
from tests.test_w5_5b_2_qa_submit import line, qa_ticket  # noqa: E402

NONE = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
READ = dict(NONE, read=True)
PASS3 = [line("test_honesty"), line("scope"), line("ci")]
BASE40 = "c" * 40


def fake_numstat(repo, base, head):
    return DIFF["tools/x.py"]


def fake_merge_base(repo, head):
    return BASE40


class Pins(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.db = os.path.join(self.d, "l.db")
        qa_ticket(self.db).close()

    def go(self, need=NONE, risk="none", *, tf="default", apply=True, numstat=fake_numstat, merge_base=fake_merge_base):
        op = os.path.join(self.d, "order.json")
        Path(op).write_text(json.dumps({"ticket": "T1", "need": need, "lines": PASS3}))
        if isinstance(tf, str) and tf == "default":
            tf = {"ticket": "T1", "row": row(), "facts": facts(risk=risk)}
        fp = os.path.join(self.d, "ticket.json")
        Path(fp).write_text(tf if isinstance(tf, str) else json.dumps(tf))
        args = [op, "--db", self.db, "--ticket-facts", fp] + (["--apply"] if apply else [])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = q.main(args, numstat=numstat, merge_base=merge_base)
        return code, out.getvalue(), err.getvalue()

    def kinds(self):
        c = sqlite3.connect(self.db)
        try:
            return [r[0] for r in c.execute("SELECT kind FROM event_log ORDER BY seq")]
        finally:
            c.close()

    def one_line(self, got, text):
        code, out, err = got
        self.assertEqual((code, out), (2, ""), got)
        self.assertEqual(err, text + "\n")
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())

    # M5
    def test_dry_run_refuses_a_stale_ticket_head(self):
        h = "d" * 40
        got = self.go(tf={"ticket": "T1", "row": row(gh_state={"head_sha": h}), "facts": facts(head=h)}, apply=False)
        self.one_line(got, "not checked: the ticket facts are for head dddddddd but the ledger's head is aaaaaaaa (refused: head differs)")

    # M4 (apply and dry run: the heads share the first character and the first 8, and differ at the 20th)
    def test_head_that_differs_only_after_the_first_character_is_refused(self):
        h = "a" * 19 + "b" * 21
        for apply in (True, False):
            with self.subTest(apply=apply):
                got = self.go(tf={"ticket": "T1", "row": row(gh_state={"head_sha": h}), "facts": facts(head=h)}, apply=apply)
                self.one_line(got, "not checked: the ticket facts are for head aaaaaaaa but the ledger's head is aaaaaaaa (refused: head differs)")
        h2 = "a" + "b" * 39
        self.one_line(self.go(tf={"ticket": "T1", "row": row(gh_state={"head_sha": h2}), "facts": facts(head=h2)}), "not checked: the ticket facts are for head abbbbbbb but the ledger's head is aaaaaaaa (refused: head differs)")

    # M2 / M3: same_need called with the SAME non-bool value on both sides
    def test_non_bool_ticket_need_is_refused_even_when_the_order_says_the_same(self):
        for key in q.NEED_KEYS:
            for bad in (1, 0, "true", "false", None):
                with self.subTest(key=key, bad=bad):
                    n = dict(NONE, **{key: bad})
                    with self.assertRaises(ValueError) as cm:
                        q.same_need(dict(n), dict(n))
                    self.assertEqual(str(cm.exception), "not checked: the ticket has no recorded need")
        q.same_need(dict(NONE), dict(NONE))       # booleans that agree pass
        q.same_need(dict(READ), dict(READ))

    def test_non_bool_ticket_need_through_run_is_refused(self):
        for bad in (dict(NONE, read=0), dict(NONE, by_eye="false"), dict(NONE, read=1)):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as cm:
                q.run(self.db, {"ticket": "T1", "need": dict(NONE), "lines": PASS3}, apply=True, now=2000, ticket_need=bad)
            self.assertEqual(str(cm.exception), "not checked: the ticket has no recorded need")
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())

    # M6
    def test_too_deep_ticket_need_file_is_one_not_checked_line(self):
        got = self.go(tf="[" * 100000 + "]" * 100000)
        code, out, err = got
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err.count("\n"), 1, err)
        self.assertEqual(err, "not checked: no need of the ticket (maximum recursion depth exceeded while decoding a JSON array from a unicode string)\n")
        self.assertNotIn("Traceback", err)
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())

    # M7
    def test_a_cause_longer_than_150_characters_is_cut_at_150(self):
        Boom = type("B" * 300, (Exception,), {})

        def bad_merge_base(repo, head):
            raise Boom("x")
        with self.assertRaises(ValueError) as cm:
            fp = os.path.join(self.d, "t.json")
            Path(fp).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts()}))
            q.ticket_need_from(fp, "T1", fake_numstat, bad_merge_base)
        text = str(cm.exception)
        prefix, suffix = "not checked: no need of the ticket (", ")"
        self.assertTrue(text.startswith(prefix) and text.endswith(suffix), text)
        cause = text[len(prefix):-len(suffix)]
        self.assertEqual(len(cause), 150)
        self.assertTrue(cause.startswith("no merge-base of origin/main and the head (BBBB"), cause)

    # M8 / M13 / M16
    def test_full_reason_texts(self):
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE), {})
        self.assertEqual(str(cm.exception), "not checked: the ticket has no recorded need")
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE, read=True), dict(NONE))
        self.assertEqual(str(cm.exception), "not checked: the order says need.read is True but the ticket needs False (the need comes from the ticket, not the order file)")
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE), dict(NONE, by_eye=True))
        self.assertEqual(str(cm.exception), "not checked: the order says need.by_eye is False but the ticket needs True (the need comes from the ticket, not the order file)")
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE, extra=True), dict(NONE))
        self.assertEqual(str(cm.exception), "not checked: the order need must name exactly test_honesty, scope, ci, read, by_eye")

    def test_full_reason_texts_through_main(self):
        self.one_line(self.go(NONE, risk="security"),
                      "not checked: the order says need.read is False but the ticket needs True (the need comes from the ticket, not the order file)")
        h = "d" * 40
        self.one_line(self.go(tf={"ticket": "T1", "row": row(gh_state={"head_sha": h}), "facts": facts(head=h)}),
                      "not checked: the ticket facts are for head dddddddd but the ledger's head is aaaaaaaa (refused: head differs)")
        self.one_line(self.go(tf={"ticket": "T1", "row": row(), "facts": {}}), "not checked: no need of the ticket (no named.body)")

    # M10
    def test_default_readers_are_qa_tick_numstat_for_the_diff_and_merge_base_for_the_base(self):
        calls = []

        def numstat(repo, base, head):
            calls.append(("numstat", repo, base, head))
            return DIFF["tools/x.py"]

        def merge_base(repo, head):
            calls.append(("merge_base", repo, head))
            return BASE40
        h = "a" * 40
        with mock.patch.object(qa_tick, "git_numstat", numstat), mock.patch.object(qa_tick, "git_merge_base", merge_base):
            code, out, err = self.go(numstat=None, merge_base=None)
        self.assertEqual((code, err), (0, ""), (out, err))
        self.assertIn("QA_PASSED", out)
        self.assertEqual(calls, [("merge_base", "/r", h), ("numstat", "/r", BASE40, h)])


if __name__ == "__main__":
    unittest.main()
