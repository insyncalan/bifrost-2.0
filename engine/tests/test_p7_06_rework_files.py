"""P7-06: the tick orders the fix-diff read once per (ticket, PR head). A PR_HEAD_CHANGED of the ledger (P9a-12: pr, head_sha = the new head) for a ticket in Rework (work active, stage 4,
sub_state rework) that comes AFTER the ticket's newest MERGE_FAILED gives one READ_FIX_DIFF order, built by rework.fix_read_order(ticket, pr, failed head, new head, files); it is recorded as
one ledger event (source 'rework-read', id ticket + head), so a second tick for the same head adds nothing and a new head adds a second order. failed_head = the newest MERGE_FAILED's head_sha.
fix_files: the fact carries no file list (the diff has not been read), so the order's `files` is [] = the reader takes the files from the diff failed..new head; the step does NOT list the fix files
and does not check them against the PR files (rework.check_fix does that later, on REWORK_FIX_RECORDED). A MERGE_FAILED with no head: NOT CHECKED, tried again at the next tick.
Offline: a temp ledger, no gh. Run: cd engine && python3 -m unittest tests.test_p7_06_rework_files"""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

T0 = 1795000000
H, H2, H3 = "b" * 40, "c" * 40, "d" * 40
STEP = "rework read"


class ReworkReadStep(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, rework, sweep, tick
        self.dume, self.rework, self.sweep, self.tick = dume, rework, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p7-06-read-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        self.now = T0
        self.put("TICKET_CREATED", 0)
        self.state()

    def put(self, kind, stage, ticket="9", **body):
        self.now += 1
        gw = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            got = gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.now), "event": dict(body, kind=kind, ticket=ticket),
                             "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def state(self, stage=4, sub="rework", work="active"):
        con = sqlite3.connect(self.path)
        try:
            r = con.execute("SELECT state FROM ticket_state WHERE ticket = '9'").fetchone()
            st = dict(json.loads(r[0]), stage=stage, sub_state=sub, work_state=work)
            con.execute("UPDATE ticket_state SET stage = ?, sub_state = ?, work_state = ?, state = ? WHERE ticket = '9'", (stage, sub, work, json.dumps(st)))
            con.commit()
        finally:
            con.close()

    def failed(self, **kw):
        self.put("MERGE_FAILED", 4, **dict({"head_sha": H, "reason": "red", "pr_files": ["a.py", "b.py"]}, **kw))

    def moved(self, head=H2, before=H, pr=7):
        self.put("PR_HEAD_CHANGED", 4, pr=pr, head_sha=head, previous_head=before, forced=False)

    def tick_once(self):
        self.now += 3600
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", os.path.join(self.dir.name, "bundles")])
        return json.loads(out.getvalue().strip().splitlines()[-1])

    def orders(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [json.loads(b) for (b,) in con.execute("SELECT body FROM event_log WHERE kind = 'READ_FIX_DIFF' ORDER BY id")]
        finally:
            con.close()

    def rows(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return con.execute("SELECT id, source, source_id, event_id, stage FROM event_log WHERE kind = 'READ_FIX_DIFF' ORDER BY id").fetchall()
        finally:
            con.close()

    def lines(self, said):
        return [s for s in said["steps"] if s["step"] == STEP]

    def test_1_a_new_head_in_rework_gives_the_order_built_by_fix_read_order(self):
        self.failed()
        self.moved()
        said = self.tick_once()
        got = self.orders()
        want = self.rework.fix_read_order("9", 7, H, H2, [])
        self.assertEqual(len(got), 1)
        self.assertEqual({k: got[0][k] for k in want}, want)
        self.assertEqual((got[0]["diff"], got[0]["whole_pr"], got[0]["files"], got[0]["head_sha"]), ("%s..%s" % (H, H2), False, [], H2))
        self.assertEqual((len(self.lines(said)), self.lines(said)[0]["exit"], self.lines(said)[0]["ordered"]), (1, 0, 1))

    def test_2_a_second_tick_for_the_same_head_emits_nothing_and_leaves_no_line(self):
        self.failed()
        self.moved()
        self.tick_once()
        said = self.tick_once()
        self.assertEqual(len(self.orders()), 1)
        self.assertEqual(self.lines(said), [])

    def test_3_the_same_head_twice_in_the_ledger_is_one_order(self):
        self.failed()
        self.moved()
        self.moved()
        self.tick_once()
        self.assertEqual(len(self.orders()), 1)

    def test_4_a_new_head_emits_again_with_its_own_diff(self):
        self.failed()
        self.moved()
        self.tick_once()
        self.moved(head=H3, before=H2)
        self.tick_once()
        self.assertEqual([o["diff"] for o in self.orders()], ["%s..%s" % (H, H2), "%s..%s" % (H, H3)])

    def test_5_a_ticket_not_in_rework_gets_no_order(self):
        for kw in ({"work": "hold"}, {"work": "escalated"}, {"stage": 3}, {"sub": None}):
            self.failed()
            self.moved()
            self.state(**kw)
            said = self.tick_once()
            self.assertEqual((self.orders(), self.lines(said)), ([], []), kw)
            self.state()
            self.state(**kw)

    def test_6_no_merge_failed_is_not_checked_and_records_nothing(self):
        self.moved()
        said = self.tick_once()
        self.assertEqual(self.orders(), [])
        self.assertIn("NOT CHECKED", self.lines(said)[0]["said"])

    def test_7_a_head_change_before_the_merge_failed_is_not_a_fix(self):
        self.moved(head=H3, before=H2)                     # an older head; the queue then failed on H
        self.failed()
        said = self.tick_once()
        self.assertEqual((self.orders(), self.lines(said)), ([], []))

    def test_8_the_failed_head_itself_gives_no_order(self):
        self.failed()
        self.moved(head=H, before=H3)
        said = self.tick_once()
        self.assertEqual((self.orders(), self.lines(said)), ([], []))

    def test_9_the_newest_merge_failed_is_the_failed_head(self):
        self.failed()
        self.failed(head_sha=H2)
        self.moved(head=H3, before=H2)
        self.tick_once()
        self.assertEqual(self.orders()[0]["diff"], "%s..%s" % (H2, H3))

    def test_10_the_order_names_the_pr_of_the_fact(self):
        self.failed()
        self.moved(pr=12)
        self.tick_once()
        self.assertEqual(self.orders()[0]["pr"], 12)

    def test_11_no_fact_no_order_no_line(self):
        self.failed()
        said = self.tick_once()
        self.assertEqual((self.orders(), self.lines(said)), ([], []))

    def test_12_the_order_event_has_source_rework_read_its_id_and_stage_4(self):
        self.failed()
        self.moved()
        self.tick_once()
        (row,) = self.rows()
        self.assertEqual((row[1], row[2], row[3], row[4]), ("rework-read", "9:" + H2, "rework-read:9:" + H2, 4))

    def test_13_not_checked_is_exit_0(self):
        self.moved()
        line = self.lines(self.tick_once())[0]
        self.assertEqual((line["exit"], line["ordered"]), (0, 0))

    def test_14_a_refused_append_is_exit_2_and_said(self):
        self.failed()
        self.moved()
        gw = self.dume.Gateway(self.path, now=lambda: self.now)         # the event id of the order is already used by another kind: the append is refused
        try:
            got = gw.append({"ticket": "9", "seq": gw.last_seq("9") + 1, "source": "rework-read", "source_id": "9:" + H2, "event": {"kind": "NOTE", "ticket": "9"},
                             "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)
        line = self.lines(self.tick_once())[0]
        self.assertEqual((self.orders(), line["exit"], line["ordered"]), ([], 2, 0))
        self.assertIn("read order not recorded", line["said"])
        self.assertNotIn("NOT CHECKED", line["said"])

    def test_17_a_refusal_is_said_with_the_first_150_characters_of_its_reason(self):
        self.failed()
        self.moved()
        gw = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            gw.append({"ticket": "9", "seq": gw.last_seq("9") + 1, "source": "rework-read", "source_id": "9:" + H2, "event": {"kind": "NOTE", "ticket": "9"},
                       "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        said = self.lines(self.tick_once())[0]["said"]
        head = "ticket 9: read order not recorded: "
        reason = ("event id 'rework-read:9:%s' is already used by NOTE (event 4 of ticket 9) with other content (IR-3): refused, no" % H2)
        self.assertEqual(len(reason), 150)
        self.assertEqual(said, head + reason)

    def test_18_the_order_event_is_written_by_the_engine_as_dume_bot(self):
        self.failed()
        self.moved()
        self.tick_once()
        con = self.sweep.open_read_only(self.path)
        try:
            self.assertEqual([tuple(r) for r in con.execute("SELECT role, actor FROM event_log WHERE kind = 'READ_FIX_DIFF'")], [("Engine", "dume-bot")])
        finally:
            con.close()

    def test_19_the_plan_order_with_a_queue_label_line_has_rework_read_right_before_it(self):
        self.failed()
        self.moved()
        self.put("TICKET_CREATED", 0, ticket="8")                        # a second ticket in stage 4, active, with a PR and a head: the queue label step has an order for it
        self.put("NOTE", 4, ticket="8", pr=5)
        con = sqlite3.connect(self.path)
        try:
            st = dict(json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket = '8'").fetchone()[0]), stage=4, sub_state=None, work_state="active", head=H3)
            con.execute("UPDATE ticket_state SET stage = 4, sub_state = NULL, work_state = 'active', state = ? WHERE ticket = '8'", (json.dumps(st),))
            con.commit()
        finally:
            con.close()
        said = self.tick_once()
        self.assertEqual([s["step"] for s in said["steps"]], ["take in", "sweep", "take in", "rework read", "queue label"])

    def test_15_two_new_heads_before_one_tick_are_ordered_oldest_first(self):
        self.failed()
        self.moved(head=H2, before=H)
        self.moved(head=H3, before=H2)
        said = self.tick_once()
        rows = self.rows()
        self.assertEqual([r[2] for r in rows], ["9:" + H2, "9:" + H3])
        self.assertEqual([o["diff"] for o in self.orders()], ["%s..%s" % (H, H2), "%s..%s" % (H, H3)])
        self.assertLess(rows[0][0], rows[1][0])
        self.assertEqual(self.lines(said)[0]["ordered"], 2)

    def test_16_the_step_runs_after_rework_submit(self):
        self.failed()
        self.moved()
        self.put("REWORK_FIX_RECORDED", 4, pr=7, fixed_head=H3, fix_files=["a.py"], proofs={}, read_head=H3)
        said = self.tick_once()
        names = [s["step"] for s in said["steps"]]
        self.assertEqual(len(self.orders()), 1)
        self.assertIn("rework submit", names)
        self.assertIn(STEP, names)
        self.assertEqual(names.index(STEP), names.index("rework submit") + 1)

    def test_20_a_merge_failed_without_a_head_is_not_checked_and_orders_nothing(self):
        self.put("MERGE_FAILED", 4, reason="red", pr_files=["a.py"])
        self.moved()
        line = self.lines(self.tick_once())[0]
        self.assertEqual(self.orders(), [])
        self.assertEqual((line["exit"], line["ordered"]), (0, 0))
        self.assertEqual(line["said"], "NOT CHECKED: ticket 9 has no MERGE_FAILED with a head: fix-diff read not ordered")

    def _no_head_tickets(self, n):
        for k in range(n):
            t = str(100 + k)
            self.put("TICKET_CREATED", 0, ticket=t)
            con = sqlite3.connect(self.path)
            try:
                r = con.execute("SELECT state FROM ticket_state WHERE ticket = ?", (t,)).fetchone()
                st = dict(json.loads(r[0]), stage=4, sub_state="rework", work_state="active")
                con.execute("UPDATE ticket_state SET stage = 4, sub_state = 'rework', work_state = 'active', state = ? WHERE ticket = ?", (json.dumps(st), t))
                con.commit()
            finally:
                con.close()
            self.put("MERGE_FAILED", 4, ticket=t, reason="red", pr_files=["a.py"])
            self.put("PR_HEAD_CHANGED", 4, ticket=t, pr=7, head_sha=H2, previous_head=H, forced=False)
        return ["NOT CHECKED: ticket %s has no MERGE_FAILED with a head: fix-diff read not ordered" % (100 + k) for k in range(n)]

    def test_21_the_said_line_is_cut_at_exactly_500_characters(self):
        parts = self._no_head_tickets(8)
        joined = "; ".join(parts)
        self.assertGreater(len(joined), 500)
        said = self.lines(self.tick_once())[0]["said"]
        self.assertEqual(len(said), 500)
        self.assertEqual(said, joined[:500])

    def test_22_two_said_lines_are_joined_with_semicolon_space(self):
        parts = self._no_head_tickets(2)
        said = self.lines(self.tick_once())[0]["said"]
        self.assertEqual(said, "; ".join(parts))


if __name__ == "__main__":
    unittest.main()
