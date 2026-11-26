"""Plan item 3.7 'Each alert is one event and one report line, never silent', done contract 26-11 section 3.7; ruling of the box owner 26-11 13:47 (PROVISIONAL until confirmed).
Found on 9e85fbc: the report (scheduler.report_lines, served at /api/report) is made from the Scheduler's events only, so the two escalations that are flags set inside another
event's fold (a loop cap hit, core.mjs countLoop st.escalated; the second return 5->4, core.mjs flags.escalated) have no line in the report a person reads.
READY_ESCALATED has its own Scheduler event and keeps its one line (no double).
Ruling: scheduler.report_lines stays Scheduler events only; a NEW scheduler.escalation_lines makes ONE line per open escalation of readapi.escalations (kinds loop and
back_to_4_from_5) at the seq of the event whose fold set it, reading through the read API only; readapi.report (/api/report) merges the two in time (seq) order.
LIMIT: a report line is text; nothing is sent to anybody. An escalation line shows only while the escalation is open (readapi.escalations lists open ones): once closed, its line is gone from the report (box owner 26-11 14:23 [P]; follow-up item: escalation events of their own). The cap in the loop line is the cap of the rule files now (the escalation record keeps no cap)."""
import inspect
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import db, ledger, readapi, scheduler  # noqa: E402
from xhelpers import H1, H2, H3, POINTS, XE, XT  # noqa: E402
from test_escalations_25_11 import row_at  # noqa: E402

H = 3600
CORE = Path(__file__).resolve().parent.parent / "xstate" / "core.mjs"
LOOP_WORDS = "the loop of stage"
BACK_WORDS = "from Ready to merge to In reads"


def core_scheduler_events():
    m = re.search(r"export const SCHEDULER_EVENTS = \[([^\]]*)\]", CORE.read_text())
    return re.findall(r'"([A-Z_]+)"', m.group(1))


def load(con, ticket, t, tag="o"):
    for n, (by, ev, ts) in enumerate(t.log):
        r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": f"{tag}{n}", "ts": ts}, XE)
        assert r["status"] == "accepted", r


def send(con, ticket, by, ev, ts, ref):
    r = ledger.submit(con, {"ticket": ticket, "event": ev, "signed_by": by, "order_ref": ref, "ts": ts}, XE)
    assert r["status"] == "accepted", r
    return r["seq"]


def second_return():
    """A row sent back from Ready to merge to In reads twice (core.mjs D4: flags.escalated, to the Head)."""
    t = XT(6)
    for head in (H2, H3):
        t.do("CI", {"kind": "NEW_COMMIT", "head": head, "size": 50})
        t.do("CI", {"kind": "CI_SCAN_GREEN", "head": head})
        t.green(head)
        t.do("FDE", {"kind": "READ_APPROVE", "head": head, "actor": "reader-1", "points": list(POINTS)})
    return t


def report(con, since=0):
    """The report a person reads: readapi.report, as (seq, ticket, text); the same as /api/report (asserted on each call)."""
    got = [(x["seq"], x["ticket"], x["text"]) for x in readapi.report(con, since)]
    st, body = readapi.route(con, "/api/report" + (f"?since={since}" if since else ""))
    assert st == 200, (st, body)
    assert [(x["seq"], x["ticket"], x["text"]) for x in body["lines"]] == got, (body, got)
    return got


def esc_lines(lines, ticket=None):
    return [(s, tk, x) for s, tk, x in lines if (ticket is None or tk == ticket) and (LOOP_WORDS in x or BACK_WORDS in x)]


class EveryKindHasWords(unittest.TestCase):
    def test_every_kind_of_core_scheduler_events_has_its_own_words_not_the_fallback(self):
        kinds = core_scheduler_events()
        self.assertEqual(len(kinds), 17, kinds)                      # core.mjs:499 on 9e85fbc; a new kind without words fails the loop below
        for k in kinds:
            text = scheduler.line({"kind": k, "hours": 5, "stage": 2, "rows": ["T1"], "resumed_by": ["Head"]}, "T1")
            self.assertTrue(text.startswith("ticket T1:"), (k, text))
            self.assertNotIn("scheduler event", text, k)
            self.assertNotEqual(text, scheduler.line({"kind": "NO_SUCH_KIND"}, "T1").replace("NO_SUCH_KIND", k), k)


class OneLinePerEscalation(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())

    def cap_hit(self, ticket="R4"):
        t = XT(4)
        load(self.con, ticket, t)
        seqs = [send(self.con, ticket, "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{n}", "points": ["AP1"]}, t.ts + 60 * n, f"rc{n}") for n in (1, 2)]
        return seqs, t.ts + 120

    def test_a_loop_cap_hit_gives_exactly_one_line_with_stage_attempt_cap_and_to(self):
        seqs, ts = self.cap_hit()
        (e,) = readapi.escalations(self.con)
        self.assertEqual((e["kind"], e["loop_stage"], e["to"], e["since_ts"]), ("loop", 4, "wanda", ts))
        got = esc_lines(report(self.con))
        self.assertEqual(len(got), 1, got)
        seq, tk, text = got[0]
        self.assertEqual((seq, tk), (seqs[1], "R4"))
        for word in ("ticket R4:", "ESCALATED to wanda", "the loop of stage 4 (In reads)", "attempt 2", "cap 2", "two CHANGES rounds: Wanda decides"):
            self.assertIn(word, text)

    def test_a_second_return_from_5_to_4_gives_exactly_one_line_with_reason_and_to(self):
        load(self.con, "B", second_return())
        (e,) = readapi.escalations(self.con)
        self.assertEqual((e["kind"], e["to"]), ("back_to_4_from_5", "Head"))
        got = esc_lines(report(self.con))
        self.assertEqual(len(got), 1, got)
        seq, tk, text = got[0]
        at = self.con.execute("SELECT seq FROM events WHERE ticket='B' AND ts=?", (e["since_ts"],)).fetchall()
        self.assertEqual([seq], [r[0] for r in at])
        for word in ("ticket B:", "ESCALATED to Head", "the same row went back from Ready to merge to In reads twice (last: NEW_COMMIT)"):
            self.assertIn(word, text)

    def test_the_line_of_an_escalation_carries_the_rows_marks_as_every_report_line_does(self):
        seqs, ts = self.cap_hit()
        send(self.con, "R4", "Head", {"kind": "PIN", "reason": "freeze", "by": "w", "expires": ts + 7 * 24 * H}, ts + 60, "pin")
        ((_, _, text),) = esc_lines(report(self.con))
        self.assertIn("[PINNED by Head", text)

    def test_every_open_escalation_but_ready_has_exactly_one_line_and_ready_keeps_its_own_event_line(self):
        for stage in (0, 2, 4, 5, 6):
            load(self.con, f"R{stage}", row_at(stage))
        load(self.con, "B", second_return())
        lines = report(self.con)
        esc = [(e["ticket"], e["kind"]) for e in readapi.escalations(self.con) if e["kind"] != "ready"]
        self.assertEqual(len(esc), 6, esc)
        for tk, kind in esc:
            words = LOOP_WORDS if kind == "loop" else BACK_WORDS
            self.assertEqual(len([x for _, t, x in lines if t == tk and words in x]), 1, (tk, kind, lines))
        self.assertEqual(len(esc_lines(lines)), 6)
        self.assertFalse([x for _, _, x in lines if "ESCALATED to" in x and "no builder and no activity" in x], "READY_ESCALATED is not doubled")

    def test_a_ready_escalation_is_one_line_its_own_event(self):
        t = XT(1)
        t.ts += 4 * H + 60
        t.do("Scheduler", {"kind": "READY_ESCALATED", "hours": 4})
        load(self.con, "Y", t)
        self.assertEqual([e["kind"] for e in readapi.escalations(self.con)], ["ready"])
        lines = report(self.con)
        self.assertEqual([x for _, _, x in lines if "ESCALATE" in x], [lines[-1][2]])
        self.assertEqual(len(lines), 1, lines)
        self.assertEqual(scheduler.escalation_lines(self.con), [])


class TheRuling(unittest.TestCase):
    """Box owner 26-11 13:47 [P]: report_lines stays Scheduler events only; escalation_lines is new and reads only through the read API; /api/report merges both."""

    def setUp(self):
        self.con = db.migrate(db.connect())
        load(self.con, "R2", row_at(2))
        load(self.con, "B", second_return())
        load(self.con, "R4", row_at(4))

    def test_report_lines_alone_has_no_escalation_line(self):
        lines = scheduler.report_lines(self.con)
        self.assertTrue(lines)
        self.assertEqual(esc_lines(lines), [], lines)
        sched = self.con.execute("SELECT seq FROM events WHERE signed_by='Scheduler' ORDER BY seq").fetchall()
        self.assertEqual([s for s, _, _ in lines], [r[0] for r in sched])

    def test_the_report_is_report_lines_and_escalation_lines_merged_in_seq_order(self):
        own, esc = scheduler.report_lines(self.con), scheduler.escalation_lines(self.con)
        self.assertEqual([tk for _, tk, _ in esc], ["R2", "B", "R4"])
        self.assertEqual(esc, esc_lines(esc))
        got = report(self.con)
        self.assertEqual(len(got), len(own) + len(esc))
        self.assertEqual(sorted(got), sorted(own + esc))
        self.assertEqual([s for s, _, _ in got], sorted(s for s, _, _ in got))
        for since in sorted({s for s, _, _ in got}):
            self.assertEqual(report(self.con, since), [x for x in got if x[0] > since])

    def test_escalation_lines_reads_through_the_read_api_and_nothing_else(self):
        src = inspect.getsource(scheduler.escalation_lines) + inspect.getsource(scheduler.escalation_seq)
        for word in ("execute", "SELECT", "snapshot", "json.loads"):
            self.assertNotIn(word, src)
        real = {k: getattr(readapi, k) for k in ("escalations", "state", "history", "fold_steps")}
        con = self.con
        seen = set()

        class NoSql:
            def execute(self, *a, **k):
                raise AssertionError("escalation_lines read the database itself: %r" % (a[:1],))

        def via(name):
            def f(_con, *a, **k):
                seen.add(name)
                return real[name](con, *a, **k)
            return f
        try:
            for k in real:
                setattr(readapi, k, via(k))
            got = scheduler.escalation_lines(NoSql())
        finally:
            for k, v in real.items():
                setattr(readapi, k, v)
        self.assertEqual(got, scheduler.escalation_lines(con))
        self.assertEqual(len(got), 3)
        self.assertTrue({"escalations", "state", "history"} <= seen, seen)

    def test_an_escalation_whose_time_no_event_of_its_row_has_is_not_silent_it_sits_at_the_rows_last_event(self):
        real = readapi.escalations
        off = [dict(e, since_ts=e["since_ts"] + 7) if e["ticket"] == "B" else e for e in real(self.con)]
        last_b = readapi.history(self.con, "B")[-1]["seq"]
        self.assertFalse([x for x in readapi.history(self.con, "B") if x["ts"] == [e for e in off if e["ticket"] == "B"][0]["since_ts"]])
        try:
            readapi.escalations = lambda con: off
            got = [x for x in report(self.con) if x[1] == "B" and BACK_WORDS in x[2]]
        finally:
            readapi.escalations = real
        self.assertEqual([s for s, _, _ in got], [last_b])


class NoDuplicate(unittest.TestCase):
    def test_a_second_report_and_a_second_sweep_with_nothing_new_add_no_line(self):
        con = db.migrate(db.connect())
        t = XT(4)
        for n in (1, 2):
            t.do("FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{n}", "points": ["AP1"]})
        load(con, "R4", t)
        load(con, "B", second_return())
        now = t.ts + 30 * H
        scheduler.run_once(con, now, XE)
        first = report(con)
        self.assertEqual(len(esc_lines(first)), 2, first)
        self.assertEqual(report(con), first, "a second report")
        res = scheduler.run_once(con, now, XE)
        self.assertEqual(res["accepted"], 0, res)
        again = report(con)
        self.assertEqual(len(again), len(first), "a second sweep with nothing new adds 0 lines")
        self.assertEqual(again, first)
        last = max(s for s, _, _ in first)
        self.assertEqual(report(con, last), [])


class Order(unittest.TestCase):
    def test_the_line_sits_at_the_seq_of_the_event_that_set_it_even_among_events_of_the_same_second(self):
        con = db.migrate(db.connect())
        t = XT(4)
        load(con, "S", t)
        ts = t.ts + 60
        a = send(con, "S", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-1", "points": ["AP1"]}, ts, "a")
        b = send(con, "S", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": "reader-2", "points": ["AP1"]}, ts, "b")
        c = send(con, "S", "CI", {"kind": "CHECK_GREEN", "name": "Scan", "head": H1}, ts, "c")
        self.assertEqual(len({a, b, c}), 3)
        ((seq, _, _),) = esc_lines(report(con))
        self.assertEqual(seq, b, "the second CHANGES read hit the cap, not the first and not the green after it")
        self.assertEqual(len(esc_lines(report(con, b - 1))), 1)
        self.assertEqual(esc_lines(report(con, b)), [])

    def test_a_second_return_sits_at_the_event_that_set_it_when_an_earlier_event_has_the_same_second(self):
        con = db.migrate(db.connect())
        t = second_return()
        i = max(n for n, (_, ev, _) in enumerate(t.log) if ev["kind"] == "NEW_COMMIT")
        log = [(by, ev, t.log[i][2] if n == i - 1 else ts) for n, (by, ev, ts) in enumerate(t.log)]
        self.assertEqual(log[i - 1][1]["kind"], "READ_APPROVE")
        for n, (by, ev, ts) in enumerate(log):
            send(con, "B", by, ev, ts, f"o{n}")
        (e,) = readapi.escalations(con)
        self.assertEqual(e["kind"], "back_to_4_from_5")
        same = [r[0] for r in con.execute("SELECT seq FROM events WHERE ticket='B' AND ts=? ORDER BY seq", (e["since_ts"],))]
        self.assertEqual(len(same), 2)
        ((seq, _, _),) = esc_lines(report(con))
        self.assertEqual(seq, same[1], "the NEW_COMMIT that took the row back, not the READ_APPROVE of the same second")

    def test_lines_come_in_seq_order_and_an_escalation_follows_the_line_of_the_event_that_set_it(self):
        con = db.migrate(db.connect())
        load(con, "R2", row_at(2))                                   # the stage 2 loop is escalated by the Scheduler's second CHASE
        load(con, "B", second_return())
        t = XT(4)
        load(con, "R4", t)
        for n in (1, 2):
            send(con, "R4", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": f"reader-{n}", "points": ["AP1"]}, t.ts + 60 * n, f"rc{n}")
        lines = report(con)
        seqs = [s for s, _, _ in lines]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual([tk for _, tk, _ in esc_lines(lines)], ["R2", "B", "R4"])
        chase = [i for i, (_, tk, x) in enumerate(lines) if tk == "R2"]
        last_chase = con.execute("SELECT max(seq) FROM events WHERE ticket='R2' AND json_extract(event, '$.kind')='CHASE'").fetchone()[0]
        self.assertEqual([lines[i][0] for i in chase][-2:], [last_chase, last_chase])
        self.assertIn("chase", lines[chase[-2]][2])
        self.assertIn(LOOP_WORDS, lines[chase[-1]][2])
        y = XT(1)                                                    # a Scheduler event AFTER every escalation: the merge is in seq order, not report_lines then escalation_lines
        y.ts += 4 * H + 60
        y.do("Scheduler", {"kind": "READY_ESCALATED", "hours": 4})
        load(con, "Y", y)
        lines = report(con)
        self.assertEqual([s for s, _, _ in lines], sorted(s for s, _, _ in lines))
        self.assertEqual(lines[-1][1], "Y")
        self.assertGreater(lines[-1][0], max(s for s, _, _ in esc_lines(lines)))


if __name__ == "__main__":
    unittest.main()


class EngineCannotStart(unittest.TestCase):
    """Box owner 26-11 14:23 [P]: the read server may start the engine for the fold only when an escalation sits among events of the same second; when the engine cannot
    start then, /api/report answers one refusal line with a non-200 status, never a report without that line."""
    def tie(self):
        con = db.migrate(db.connect())
        t = XT(4)
        load(con, "S", t)
        ts = t.ts + 60
        for n, actor in enumerate(("reader-1", "reader-2")):
            send(con, "S", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": actor, "points": ["AP1"]}, ts, f"t{n}")
        return con

    def down(self, err):
        from unittest import mock
        return mock.patch.object(ledger, "default_engine", side_effect=err)

    def test_the_report_is_refused_with_one_line_and_503_when_the_engine_cannot_start(self):
        con = self.tie()
        for err in (FileNotFoundError(2, "No such file or directory", "node"), RuntimeError("the xstate machine did not build: line one\nline two")):
            with self.subTest(err=repr(err)), self.down(err):
                st, body = readapi.route(con, "/api/report")
                self.assertEqual(st, 503)
                self.assertEqual(set(body), {"ok", "error"})
                self.assertIs(body["ok"], False)
                self.assertNotIn("\n", body["error"])
                self.assertTrue(body["error"].startswith("the report cannot be made: the engine cannot start ("), body["error"])
                self.assertIn(" ".join(str(err).split())[:40], body["error"])

    def test_an_engine_that_dies_during_the_fold_gives_the_same_503_line_never_a_partial_report(self):
        """Box owner 26-11 14:49 [P] (b): the engine starts, then its worker dies after its first answer: one refusal line, 503, no lines."""
        from unittest import mock
        con = self.tie()

        class Dying:
            def __init__(self):
                self.n = 0

            def __getattr__(self, name):
                real = getattr(XE, name)
                if not callable(real):
                    return real

                def call(*a, **k):
                    self.n += 1
                    if self.n > 1:
                        raise RuntimeError("the xstate worker died: [Errno 32] Broken pipe")
                    return real(*a, **k)
                return call

        dying = Dying()
        with mock.patch.object(ledger, "default_engine", return_value=dying):
            st, body = readapi.route(con, "/api/report")
        self.assertGreater(dying.n, 1, "the engine was started and called during the fold")
        self.assertEqual(st, 503, body)
        self.assertEqual(set(body), {"ok", "error"}, "no lines: never a partial report")
        self.assertIs(body["ok"], False)
        self.assertNotIn("\n", body["error"])
        self.assertTrue(body["error"].startswith("the report cannot be made: the engine cannot start ("), body["error"])
        self.assertIn("the xstate worker died", body["error"])

    def test_the_report_fold_writes_nothing_to_the_file(self):
        """Box owner 26-11 14:49 [P] (c): /api/report with a same-second pair (the fold runs) over the read server's own read-only open
        leaves the file's bytes and its mtime as they were, and answers 200."""
        import hashlib
        import os
        import tempfile
        d = tempfile.mkdtemp()
        path = os.path.join(d, "ledger.db")
        con = db.migrate(db.connect(path))
        t = XT(4)
        load(con, "S", t)
        ts = t.ts + 60
        for n, actor in enumerate(("reader-1", "reader-2")):
            send(con, "S", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": actor, "points": ["AP1"]}, ts, f"t{n}")
        con.close()
        before = (hashlib.sha256(open(path, "rb").read()).hexdigest(), os.stat(path).st_mtime_ns, sorted(os.listdir(d)))
        ro = readapi.open_readonly(path)
        self.addCleanup(ro.close)
        st, body = readapi.route(ro, "/api/report")
        self.assertEqual(st, 200, body)
        self.assertEqual(len(esc_lines([(x["seq"], x["ticket"], x["text"]) for x in body["lines"]])), 1, "the fold ran: the escalation line is there")
        self.assertEqual((hashlib.sha256(open(path, "rb").read()).hexdigest(), os.stat(path).st_mtime_ns, sorted(os.listdir(d))), before,
                         "the file's bytes, its mtime and the folder are unchanged")

    def test_with_no_escalation_among_events_of_the_same_second_the_engine_is_not_started_and_the_report_is_200(self):
        con = db.migrate(db.connect())
        t = XT(4)
        load(con, "S", t)
        for n, actor in enumerate(("reader-1", "reader-2")):
            send(con, "S", "FDE", {"kind": "READ_CHANGES", "head": H1, "actor": actor, "points": ["AP1"]}, t.ts + 60 + n, f"t{n}")
        with self.down(FileNotFoundError(2, "No such file or directory", "node")) as m:
            st, body = readapi.route(con, "/api/report")
        self.assertEqual(st, 200, body)
        self.assertEqual(len(esc_lines([(x["seq"], x["ticket"], x["text"]) for x in body["lines"]])), 1)
        m.assert_not_called()
