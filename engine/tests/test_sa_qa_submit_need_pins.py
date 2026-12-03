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
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import qa_submit as q  # noqa: E402
import qa_tick  # noqa: E402
from bifrost import db  # noqa: E402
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
        self.assertTrue(err.startswith("not checked: no need of the ticket (") and err.endswith(")\n"), err)     # the cause text is CPython's, not pinned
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

    # #43: main passes apply=a.apply, not True
    def test_dry_run_through_main_writes_nothing_and_says_applied_false(self):
        code, out, err = self.go(apply=False)
        self.assertEqual((code, err), (0, ""), (out, err))
        self.assertIs(json.loads(out)["applied"], False)
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())
        self.assertNotIn("QA_PASSED", self.kinds())

    def head_order(self):
        return {"ticket": "T1", "need": dict(NONE), "lines": PASS3}

    def head_refused(self, ticket_head, text, ticket="T1"):
        for apply in (True, False):
            with self.subTest(apply=apply), self.assertRaises(ValueError) as cm:
                o = self.head_order()
                o["ticket"] = ticket
                q.run(self.db, o, apply=apply, now=2000, ticket_need=dict(NONE), ticket_head=ticket_head)
            self.assertEqual(str(cm.exception), text)
        self.assertNotIn("QA_CHECK_RESULT", self.kinds())

    # #48: the ledger has no head for the ticket: not skipped
    def test_ledger_without_a_head_refuses_the_ticket_head(self):
        self.head_refused("a" * 40, "not checked: the ticket facts are for head aaaaaaaa but the ledger's head is None (refused: head differs)", ticket="T9")

    # #46: not only the first 20 characters
    def test_heads_that_differ_at_index_25_are_refused(self):
        h = "a" * 25 + "b" * 15
        self.head_refused(h, "not checked: the ticket facts are for head aaaaaaaa but the ledger's head is aaaaaaaa (refused: head differs)")

    # #47: case counts
    def test_heads_that_differ_only_in_case_are_refused(self):
        self.head_refused("A" * 40, "not checked: the ticket facts are for head AAAAAAAA but the ledger's head is aaaaaaaa (refused: head differs)")

    # #55 / #52 / #58 / #59 / #62
    def test_same_need_key_set_must_be_exact_on_both_sides(self):
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE), dict(NONE, extra=True))
        self.assertEqual(str(cm.exception), "not checked: the ticket has no recorded need")
        short = dict(NONE)
        del short["by_eye"]
        with self.assertRaises(ValueError) as cm:
            q.same_need(short, dict(NONE))
        self.assertEqual(str(cm.exception), "not checked: the order need must name exactly test_honesty, scope, ci, read, by_eye")

    def test_same_need_a_list_of_the_key_names_is_a_value_error_not_a_type_error(self):
        with self.assertRaises(ValueError) as cm:
            q.same_need(list(q.NEED_KEYS), dict(NONE))
        self.assertEqual(str(cm.exception), "not checked: the order need must name exactly test_honesty, scope, ci, read, by_eye")
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE), list(q.NEED_KEYS))
        self.assertEqual(str(cm.exception), "not checked: the ticket has no recorded need")

    def test_same_need_names_the_first_differing_key_in_order(self):
        with self.assertRaises(ValueError) as cm:
            q.same_need(dict(NONE), dict(NONE, test_honesty=False, scope=False))
        self.assertEqual(str(cm.exception), "not checked: the order says need.test_honesty is True but the ticket needs False (the need comes from the ticket, not the order file)")

    # #79
    def test_missing_ticket_facts_file_is_one_not_checked_line(self):
        with self.assertRaises(ValueError) as cm:
            q.ticket_need_from("/nonexistent/ticket.json", "T1", fake_numstat, fake_merge_base)
        self.assertTrue(str(cm.exception).startswith("not checked: no need of the ticket ("), str(cm.exception))
        self.assertTrue(str(cm.exception).endswith(")") and len(str(cm.exception)) > len("not checked: no need of the ticket ()"), str(cm.exception))      # a non-empty cause; the OS wording is not pinned

    # #85
    def test_main_without_db_exits_2(self):
        op = os.path.join(self.d, "order.json")
        Path(op).write_text(json.dumps(self.head_order()))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            q.main([op])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("order and --db are required", err.getvalue())

    # #22: only line 1 of a multi-line cause
    def test_a_multi_line_cause_shows_only_its_first_line(self):
        fp = os.path.join(self.d, "t.json")
        Path(fp).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts()}))
        with mock.patch.object(q.qa_feed, "need_of", side_effect=ValueError("first line\nsecond line")):
            with self.assertRaises(ValueError) as cm:
                q.ticket_need_from(fp, "T1", fake_numstat, fake_merge_base)
        self.assertEqual(str(cm.exception), "not checked: no need of the ticket (first line)")

    # :62 the whole head is compared, not its first 39 characters
    def test_heads_that_differ_only_at_the_last_character_are_refused(self):
        self.head_refused("a" * 39 + "b", "not checked: the ticket facts are for head aaaaaaaa but the ledger's head is aaaaaaaa (refused: head differs)")

    # :62 `is not None`: an empty ticket head is still compared (and differs from the ledger's)
    def test_an_empty_ticket_head_is_refused_not_skipped(self):
        self.head_refused("", "not checked: the ticket facts are for head  but the ledger's head is aaaaaaaa (refused: head differs)")

    # :203 exit 1 when a line is refused (docstring: "1 a line was refused")
    def test_main_exits_1_when_a_line_is_refused(self):
        op = os.path.join(self.d, "order.json")
        bad = dict(line("ci"), result="bogus")
        Path(op).write_text(json.dumps({"ticket": "T1", "need": NONE, "lines": PASS3 + [bad]}))
        fp = os.path.join(self.d, "ticket.json")
        Path(fp).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts()}))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = q.main([op, "--db", self.db, "--ticket-facts", fp, "--apply"], numstat=fake_numstat, merge_base=fake_merge_base)
        self.assertEqual((code, err.getvalue()), (1, ""), out.getvalue())
        self.assertEqual(len(json.loads(out.getvalue())["refused"]), 1, out.getvalue())

    # :112 an empty message is not an IndexError
    def test_an_empty_cause_is_a_not_checked_line_not_an_index_error(self):
        fp = os.path.join(self.d, "t.json")
        Path(fp).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts()}))
        with mock.patch.object(q.qa_feed, "need_of", side_effect=ValueError("")):
            with self.assertRaises(ValueError) as cm:
                q.ticket_need_from(fp, "T1", fake_numstat, fake_merge_base)
        self.assertEqual(str(cm.exception), "not checked: no need of the ticket ()")

    # :108 a row or facts that is not an object
    def test_a_row_or_facts_that_is_not_an_object_is_not_checked(self):
        fp = os.path.join(self.d, "t.json")
        for tf in ({"ticket": "T1", "row": [], "facts": facts()}, {"ticket": "T1", "row": row(), "facts": "x"}):
            with self.subTest(tf=tf):
                Path(fp).write_text(json.dumps(tf))
                with self.assertRaises(ValueError) as cm:
                    q.ticket_need_from(fp, "T1", fake_numstat, fake_merge_base)
                self.assertEqual(str(cm.exception), "not checked: no need of the ticket (needs ticket (the order's), row and facts)")

    # :194 / :195 an order file that is not an object
    def test_an_order_file_that_is_a_json_list_is_one_not_checked_line(self):
        op = os.path.join(self.d, "order.json")
        Path(op).write_text("[]")
        fp = os.path.join(self.d, "ticket.json")
        Path(fp).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts()}))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = q.main([op, "--db", self.db, "--ticket-facts", fp], numstat=fake_numstat, merge_base=fake_merge_base)
        self.assertEqual((code, out.getvalue()), (2, ""))
        self.assertEqual(err.getvalue(), "not checked: the order needs ticket, need (an object) and lines (a list of objects)\n")

    def test_a_non_string_ticket_is_one_not_checked_line(self):
        op = os.path.join(self.d, "order.json")
        Path(op).write_text(json.dumps({"ticket": 7, "need": NONE, "lines": PASS3}))
        fp = os.path.join(self.d, "ticket.json")
        Path(fp).write_text(json.dumps({"ticket": 7, "row": row(), "facts": facts()}))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = q.main([op, "--db", self.db, "--ticket-facts", fp], numstat=fake_numstat, merge_base=fake_merge_base)
        self.assertEqual((code, out.getvalue()), (2, ""))
        self.assertEqual(err.getvalue(), "not checked: the order needs ticket, need (an object) and lines (a list of objects)\n")


def add(con, ticket, kind, head=None, seq=None):
    """One raw event_log row (the next seq of the ticket unless seq is given)."""
    if seq is None:
        seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM event_log WHERE ticket = ?", (ticket,)).fetchone()[0]
    con.execute("INSERT INTO event_log (ticket, seq, event_id, source, source_id, kind, body, head, actor, role, ts, time_dubai, content_sha, writer) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ticket, seq, "t:%s-%s" % (ticket, seq), "t", "%s-%s" % (ticket, seq), kind, json.dumps({"type": kind, "head": head}), head, "bot", "CI", 1_795_000_000 + seq, "x", "x", "Dum-E"))


class Reads(unittest.TestCase):
    """Row 2043: the head and ledger reads of qa_submit, on a real migrated ledger with raw rows."""
    def setUp(self):
        self.con = db.migrate(db.connect())
        self.addCleanup(self.con.close)

    # same_need `is not`: an int that equals the bool is still not the bool
    def test_same_need_int_against_bool_is_refused(self):
        for key in q.NEED_KEYS:
            for order_val, ticket_val in ((1, True), (0, False)):
                with self.subTest(key=key, order=order_val):
                    with self.assertRaises(ValueError) as cm:
                        q.same_need(dict(NONE, **{key: order_val}), dict(NONE, **{key: ticket_val}))
                    self.assertEqual(str(cm.exception), "not checked: the order says need.%s is %s but the ticket needs %s (the need comes from the ticket, not the order file)" % (key, order_val, ticket_val))

    # `kind != 'QA_CHECK_RESULT'`
    def test_a_newer_qa_result_at_another_head_does_not_move_the_head(self):
        add(self.con, "T9", "BUILD_EXIT_CHECKED", "a" * 40)
        add(self.con, "T9", "QA_CHECK_RESULT", "b" * 40)
        self.assertEqual(q.current_head(self.con, "T9"), "a" * 40)

    # `ORDER BY seq DESC`
    def test_the_newest_non_qa_event_names_the_head(self):
        add(self.con, "T9", "BUILD_EXIT_CHECKED", "a" * 40)
        add(self.con, "T9", "BUILD_EXIT_CHECKED", "b" * 40)
        self.assertEqual(q.current_head(self.con, "T9"), "b" * 40)

    # `head IS NOT NULL`
    def test_a_newest_event_without_a_head_is_skipped(self):
        add(self.con, "T9", "BUILD_EXIT_CHECKED", "a" * 40)
        add(self.con, "T9", "BODY_CHANGED", None)
        self.assertEqual(q.current_head(self.con, "T9"), "a" * 40)

    def test_no_head_at_all_is_none(self):
        add(self.con, "T9", "BODY_CHANGED", None)
        self.assertIsNone(q.current_head(self.con, "T9"))

    # `AND head = ?`
    def test_ledger_results_are_only_those_of_the_asked_head(self):
        add(self.con, "T9", "QA_CHECK_RESULT", "a" * 40)
        add(self.con, "T9", "QA_CHECK_RESULT", "b" * 40)
        add(self.con, "T9", "QA_CHECK_RESULT", "a" * 40)
        self.assertEqual([e for e, _ in q.ledger_results(self.con, "T9", "a" * 40)], ["t:T9-1", "t:T9-3"])
        self.assertEqual([e for e, _ in q.ledger_results(self.con, "T9", "b" * 40)], ["t:T9-2"])


class Unreadable(unittest.TestCase):
    """Row 2043: tools/qa_submit.py _read (through exit_tick.open_regular) on a folder, a symlink to a regular file and a FIFO, as --ticket-facts and as the order file.
    One 'not checked' line, exit 2, nothing written, no hang. Only the prefix and a non-empty cause are pinned, never the OS wording."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.db = os.path.join(self.d, "l.db")
        qa_ticket(self.db).close()
        self.before = self.kinds()
        self.good_order = os.path.join(self.d, "order.json")
        Path(self.good_order).write_text(json.dumps({"ticket": "T1", "need": NONE, "lines": PASS3}))
        self.good_facts = os.path.join(self.d, "ticket.json")
        Path(self.good_facts).write_text(json.dumps({"ticket": "T1", "row": row(), "facts": facts(risk="none")}))

    def kinds(self):
        c = sqlite3.connect(self.db)
        try:
            return [r[0] for r in c.execute("SELECT kind FROM event_log ORDER BY seq")]
        finally:
            c.close()

    def make(self, kind, good):
        """a path of the asked kind: dir, symlink (to the good regular file), fifo"""
        p = os.path.join(self.d, "odd-" + kind)
        if kind == "dir":
            os.mkdir(p)
        elif kind == "symlink":
            os.symlink(good, p)
        else:
            os.mkfifo(p)
        return p

    def run_main(self, args):
        """q.main in a thread with a timeout: a read that blocks on a FIFO fails the test (the write end is opened to free the thread) and never hangs the suite"""
        box = {}

        def work():
            out, err = io.StringIO(), io.StringIO()
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    box["got"] = (q.main(args, numstat=fake_numstat, merge_base=fake_merge_base), out.getvalue(), err.getvalue())
            except BaseException as e:  # noqa: BLE001 (reported below)
                box["exc"] = e

        th = threading.Thread(target=work, daemon=True)
        th.start()
        th.join(10)
        if th.is_alive():
            for n in os.listdir(self.d):
                fp = os.path.join(self.d, n)
                if n.startswith("odd-fifo"):
                    try:
                        os.close(os.open(fp, os.O_WRONLY | os.O_NONBLOCK))
                    except OSError:
                        pass
            th.join(10)
            self.fail("qa_submit.main blocked on the file it was given")
        if "exc" in box:
            raise box["exc"]
        return box["got"]

    def check(self, got):
        code, out, err = got
        self.assertEqual((code, out), (2, ""), got)
        self.assertTrue(err.startswith("not checked: ") and err.endswith("\n"), err)
        self.assertEqual(err.count("\n"), 1, err)
        self.assertTrue(err[len("not checked: "):].strip(), err)
        self.assertEqual(self.kinds(), self.before)

    def test_ticket_facts_that_is_not_a_regular_file(self):
        for kind in ("dir", "symlink", "fifo"):
            with self.subTest(kind=kind):
                p = self.make(kind, self.good_facts)
                self.check(self.run_main([self.good_order, "--db", self.db, "--ticket-facts", p, "--apply"]))

    def test_order_file_that_is_not_a_regular_file(self):
        for kind in ("dir", "symlink", "fifo"):
            with self.subTest(kind=kind):
                p = self.make(kind, self.good_order)
                self.check(self.run_main([p, "--db", self.db, "--ticket-facts", self.good_facts, "--apply"]))

    def test_kv_order_file_that_is_not_a_regular_file(self):
        good = os.path.join(self.d, "kv-order.json")
        Path(good).write_text(json.dumps({"ticket": "T1"}))
        for kind in ("dir", "symlink", "fifo"):
            with self.subTest(kind=kind):
                p = self.make(kind, good)
                with mock.patch.object(q.kv_ledger, "cli_open", side_effect=AssertionError("the KV was opened")):
                    self.check(self.run_main([p, "--kv"]))


if __name__ == "__main__":
    unittest.main()
