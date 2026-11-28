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


if __name__ == "__main__":
    unittest.main()
