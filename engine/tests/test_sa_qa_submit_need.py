"""Row 2043 (Bifrost SA, BIF-08): tools/qa_submit.py takes the `need` of the ticket from the ticket (qa_feed.need_of over the row and the facts of the ticket), never from the order file.
An order whose need differs from the ticket's is refused with one 'not checked:' line, exit 2, nothing written. A ticket with no recorded need is NOT CHECKED, never QA_PASSED.
Decision: ANY difference is refused (lower, higher, extra keys, a non-boolean), so the order file cannot move the need in either direction. Fakes only: a temp ledger file, a fake diff, no live KV, no git."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import qa_submit as q  # noqa: E402
from tests.test_g11_qa_feed import DIFF, facts, row  # noqa: E402
from tests.test_w5_5b_2_qa_submit import line, qa_ticket  # noqa: E402

NONE = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
READ = dict(NONE, read=True)
EYE = dict(NONE, read=True, by_eye=True)
PASS3 = [line("test_honesty"), line("scope"), line("ci")]


def fake_numstat(repo, base, head):
    return DIFF["tools/x.py"]


def fake_merge_base(repo, head):
    return "c" * 40


class Need(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = self.t.name
        self.db = os.path.join(self.d, "l.db")
        qa_ticket(self.db).close()

    def go(self, order, risk="none", *, tf="default", apply=True, ticket="T1"):
        """-> (exit code, stdout, stderr). tf: 'default' = a ticket facts file for `risk`, None = no --ticket-facts, else the object or text written as the file."""
        op = os.path.join(self.d, "order.json")
        Path(op).write_text(order if isinstance(order, str) else json.dumps(order))
        args = [op, "--db", self.db] + (["--apply"] if apply else [])
        if tf is not None:
            if isinstance(tf, str) and tf == "default":
                tf = {"ticket": ticket, "row": row(), "facts": facts(risk=risk)}
            fp = os.path.join(self.d, "ticket.json")
            Path(fp).write_text(tf if isinstance(tf, str) else json.dumps(tf))
            args += ["--ticket-facts", fp]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = q.main(args, numstat=fake_numstat, merge_base=fake_merge_base)
        return code, out.getvalue(), err.getvalue()

    def order(self, need, lines=None):
        return {"ticket": "T1", "need": need, "lines": PASS3 if lines is None else lines}

    def events(self):
        import sqlite3
        c = sqlite3.connect(self.db)
        try:
            return [r[0] for r in c.execute("SELECT kind FROM event_log ORDER BY seq")]
        finally:
            c.close()

    def refused(self, got, word):
        code, out, err = got
        self.assertEqual(code, 2, got)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertTrue(err.startswith("not checked:"), err)
        self.assertIn(word, err)
        self.assertNotIn("QA_PASSED", out)
        self.assertNotIn("Traceback", err)
        self.assertNotIn("QA_PASSED", self.events())
        self.assertNotIn("QA_CHECK_RESULT", self.events())      # nothing half written

    # AP1
    def test_need_comes_from_the_ticket_not_the_order(self):
        # the ticket needs a read; the order says it does not and brings only the three always-lines: the order's need is not used
        self.refused(self.go(self.order(NONE), risk="security"), "read")
        # the ticket needs nothing; the order asks for a read it has no line for: also refused, the order does not move the need either way
        self.refused(self.go(self.order(READ), risk="none"), "read")

    # AP2
    def test_order_cannot_lower_read(self):
        self.refused(self.go(self.order(NONE), risk="security"), "read")
        self.refused(self.go(self.order(dict(EYE, read=False)), risk="visible UI"), "read")

    # AP3
    def test_order_cannot_lower_by_eye(self):
        self.refused(self.go(self.order(READ), risk="visible UI"), "by_eye")

    # AP4
    def test_unknown_need_is_not_checked(self):
        for name, tf in (("no file given", None), ("not json", "{"), ("a list", "[]"), ("no row", {"ticket": "T1", "facts": facts()}), ("no facts", {"ticket": "T1", "row": row()}),
                         ("no body", {"ticket": "T1", "row": row(), "facts": dict(facts(), named={})}), ("another ticket", {"ticket": "T2", "row": row(), "facts": facts()}),
                         ("no ticket", {"row": row(), "facts": facts()}), ("row without a head", {"ticket": "T1", "row": row(gh_state={}), "facts": facts()})):
            with self.subTest(name):
                self.refused(self.go(self.order(NONE), tf=tf), "not checked")
        self.assertEqual(self.go(self.order(NONE), tf="/nonexistent/x.json")[0], 2)
        self.assertEqual(self.events().count("QA_PASSED"), 0)

    # AP5
    def test_matching_order_still_passes(self):
        code, out, err = self.go(self.order(NONE), risk="none")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("QA_PASSED", out)
        self.assertEqual(self.events().count("QA_PASSED"), 1)

    def test_matching_order_that_needs_a_read_waits_for_the_read(self):
        code, out, _ = self.go(self.order(READ), risk="security")
        self.assertEqual(code, 0)
        self.assertNotIn("QA_PASSED", out)
        self.assertEqual(self.events().count("QA_PASSED"), 0)

    def test_dry_run_is_refused_the_same_way(self):
        self.refused(self.go(self.order(NONE), risk="security", apply=False), "read")

    # hostile
    def test_order_need_with_extra_keys_is_refused(self):
        self.refused(self.go(self.order(dict(NONE, extra=True))), "need")

    def test_order_need_not_a_dict_is_refused_not_a_traceback(self):
        for need in (None, [], "need", 7, True):
            with self.subTest(need=need):
                code, out, err = self.go(self.order(need), risk="security")
                self.assertEqual(code, 2)
                self.assertTrue(err.startswith("not checked:"), err)
                self.assertNotIn("Traceback", err)
        self.assertEqual(self.events().count("QA_PASSED"), 0)

    def test_read_or_by_eye_as_a_string_or_number_is_refused(self):
        for bad in ("false", "true", "False", 0, 1, None, [], {}):
            for key in ("read", "by_eye"):
                with self.subTest(key=key, bad=bad):
                    self.refused(self.go(self.order(dict(NONE, **{key: bad}))), key)

    def test_order_raising_need_above_the_ticket_is_refused(self):
        self.refused(self.go(self.order(EYE), risk="security"), "by_eye")
        self.refused(self.go(self.order(READ), risk="none"), "read")

    def test_always_checks_still_cannot_be_lowered(self):
        self.refused(self.go(self.order(dict(NONE, ci=False))), "need")

    def test_ticket_facts_that_say_the_need_is_not_readable_never_pass(self):
        f = facts()
        f["start"]["head"] = "d" * 40            # not the row's head: need_of cannot make a need
        self.refused(self.go(self.order(NONE), tf={"ticket": "T1", "row": row(), "facts": f}), "not checked")

    def test_a_facts_file_can_only_raise_the_ticket_need(self):
        f = facts(need=dict(NONE, read=True))     # the ticket's own facts raise read: an order without it is refused
        self.refused(self.go(self.order(NONE), tf={"ticket": "T1", "row": row(), "facts": f}), "read")

    def test_library_call_with_the_ticket_need_refuses_a_lowered_order(self):
        with self.assertRaises(ValueError) as cm:
            q.run(self.db, self.order(NONE), apply=True, now=2000, ticket_need=READ)
        self.assertTrue(str(cm.exception).startswith("not checked:"))
        self.assertEqual(self.events().count("QA_PASSED"), 0)
        for bad in ({}, "x", dict(READ, read="true")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                q.run(self.db, self.order(NONE), apply=True, now=2000, ticket_need=bad)

    # H1
    def test_ticket_facts_for_another_head_than_the_ledger_head_is_refused(self):
        tf = {"ticket": "T1", "row": row(gh_state={"head_sha": "d" * 40}), "facts": facts(head="d" * 40)}
        self.refused(self.go(self.order(NONE), tf=tf), "head")
        self.assertEqual(self.events().count("QA_PASSED"), 0)

    # D1
    def test_deeply_nested_order_file_is_not_checked_not_a_traceback(self):
        got = self.go("[" * 100000 + "]" * 100000)
        self.refused(got, "")      # one not-checked line; the wording depends on how the python parses the nesting
        self.assertNotIn("Traceback", got[2]); self.assertNotIn("not checked: not checked:", got[2])

    def test_deeply_nested_facts_file_is_not_checked_not_a_traceback(self):
        got = self.go(self.order(NONE), tf="[" * 100000 + "]" * 100000)
        self.refused(got, "")
        self.assertNotIn("Traceback", got[2]); self.assertNotIn("not checked: not checked:", got[2])


if __name__ == "__main__":
    unittest.main()
