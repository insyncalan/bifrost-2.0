"""P7-02: the engine orders the `queue` label, Dum-E adds it. Offline: the order is recorded in the ledger (QUEUE_LABEL_ORDERED, carrying the Dum-E request), nothing is sent.
gh_dume.DumeGh.label_add_request builds the request (the shape of the issue.label.add op of tower/dume_consumer.py: target = PR number, payload {"labels": [...]}); the tick step
bifrost.queue_label.step takes merge_path.queue_order for each ticket in stage 4 (active, not Rework) with a PR and head and records one order per (ticket, head)."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

T0 = 1795000000
H, H2 = "a" * 40, "b" * 40
from bifrost import gh_dume as _gd
SLUG = next(iter(_gd.REPOS))   # the one repo the adapter serves


class P702(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, gh_dume, sweep, tick
        self.dume, self.gh_dume, self.sweep, self.tick = dume, gh_dume, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p702-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now = T0
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)

    def put(self, kind, stage, ticket="9", head=None, **body):
        self.now += 1
        gw = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            env = {"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.now), "event": dict(body, kind=kind, ticket=ticket),
                   "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": self.now}
            if head:
                env["head"] = head
            got = gw.append(env)
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def orders(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [json.loads(b) for (b,) in con.execute("SELECT body FROM event_log WHERE kind = 'QUEUE_LABEL_ORDERED' ORDER BY id")]
        finally:
            con.close()

    def step(self, gh_repo=SLUG):
        from bifrost import queue_label
        self.now += 3600
        return queue_label.step(self.path, self.now, gh_repo)

    def ready(self, ticket="9", pr=7, head=H):
        self.put("TICKET_CREATED", 0, ticket=ticket)
        self.put("QA_PASSED", 4, ticket=ticket, head=head, pr=pr)

    def test_1_the_request_is_the_label_add_op_of_dume_and_nothing_is_sent(self):
        sent = []
        d = self.gh_dume.DumeGh(lambda op, args: sent.append((op, args)))
        r = d.label_add_request(SLUG, 7, key="queue:9:" + H)
        self.assertEqual((r["op"], r["repo"], r["target"], r["payload"], r["key"], r["v"]), ("issue.label.add", "code", "7", {"labels": ["queue"]}, "queue:9:" + H, 1))
        self.assertEqual(sent, [])                      # recorded, not sent
        for bad in (0, -1, True, "7", None):
            with self.assertRaises(self.gh_dume.DumeGhError):
                d.label_add_request(SLUG, bad, key="k")
        with self.assertRaises(self.gh_dume.DumeGhError):
            d.label_add_request("other/repo", 7, key="k")
        with self.assertRaises(self.gh_dume.DumeGhError):
            d.label_add_request(SLUG, 7, key="")

    def test_2_a_ready_ticket_gets_one_recorded_order_with_the_request(self):
        self.ready()
        got = self.step()
        self.assertEqual((got["exit"], got["orders"]), (0, 1), got)
        o = self.orders()
        self.assertEqual(len(o), 1, o)
        self.assertEqual((o[0]["ticket"], o[0]["pr"], o[0]["head_sha"], o[0]["order_key"]), ("9", 7, H, "queue:9:" + H))
        self.assertEqual((o[0]["request"]["op"], o[0]["request"]["target"], o[0]["request"]["payload"]), ("issue.label.add", "7", {"labels": ["queue"]}))

    def test_3_the_same_head_is_never_ordered_twice_a_new_head_is(self):
        self.ready()
        self.step()
        self.assertIsNone(self.step())                  # nothing new: no step line
        self.assertEqual(len(self.orders()), 1)
        self.put("HEAD_CHANGED", 4, head=H2, pr=7)
        self.step()
        self.assertEqual([x["head_sha"] for x in self.orders()], [H, H2])

    def test_4_never_for_rework_hold_or_another_stage(self):
        import sqlite3
        self.put("TICKET_CREATED", 0, ticket="10")      # stage 0
        self.ready(ticket="11")
        self.ready(ticket="12")
        self.ready(ticket="13")
        con = sqlite3.connect(self.path)                # the state columns as engine_gate keeps them: 4R is stage 4 with sub_state rework
        con.execute("UPDATE ticket_state SET sub_state = 'rework' WHERE ticket = '11'")
        con.execute("UPDATE ticket_state SET work_state = 'hold' WHERE ticket = '12'")
        con.commit()
        con.close()
        got = self.step()
        self.assertEqual((got["exit"], got["orders"]), (0, 1), got)
        self.assertEqual([o["ticket"] for o in self.orders()], ["13"])

    def test_5_a_ticket_without_a_pr_number_gets_no_order(self):
        self.put("TICKET_CREATED", 0)
        self.put("QA_PASSED", 4, head=H)
        self.assertIsNone(self.step())
        self.assertEqual(self.orders(), [])

    def test_6_no_repo_given_says_not_checked_and_records_nothing(self):
        self.ready()
        got = self.step(gh_repo=None)
        self.assertIn("NOT CHECKED", got["said"])
        self.assertEqual(self.orders(), [])

    def test_7_the_tick_runs_the_step_and_a_second_tick_adds_nothing(self):
        self.ready()
        lines = []
        for _ in range(2):
            self.now += 3600
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", os.path.join(self.dir.name, "b"), "--gh-repo", SLUG])
            lines.append(json.loads(out.getvalue().splitlines()[-1]))
        self.assertEqual([s["orders"] for s in lines[0]["steps"] if s["step"] == "queue label"], [1], lines[0])
        self.assertEqual([s for s in lines[1]["steps"] if s["step"] == "queue label"], [])
        self.assertEqual(len(self.orders()), 1)

    def test_8_the_head_is_the_one_of_ticket_state_not_the_newest_event_head_column(self):
        import sqlite3
        self.ready(head=H)
        self.put("NOTE", 4, head=H2)                    # the newest event's head column is H2 ...
        con = sqlite3.connect(self.path)
        try:                                             # ... while ticket_state holds H (the source queue_again_orders reads)
            st = json.loads(con.execute("SELECT state FROM ticket_state WHERE ticket = '9'").fetchone()[0])
            st["head"] = H
            con.execute("UPDATE ticket_state SET state = ? WHERE ticket = '9'", (json.dumps(st),))
            con.commit()
        finally:
            con.close()
        got = self.step()
        self.assertEqual((got["exit"], got["orders"]), (0, 1), got)
        o = self.orders()
        self.assertEqual((o[0]["head_sha"], o[0]["order_key"].endswith(H)), (H, True), o)

    def test_9_the_pr_is_the_one_of_the_newest_event_by_id(self):
        self.ready(pr=7)
        self.put("PR_REPLACED", 4, head=H, pr=8)        # the newest event by id carries another PR: it must win
        got = self.step()
        self.assertEqual((got["exit"], got["orders"]), (0, 1), got)
        o = self.orders()
        self.assertEqual((o[0]["pr"], o[0]["request"]["target"]), (8, "8"), o)


if __name__ == "__main__":
    unittest.main()
