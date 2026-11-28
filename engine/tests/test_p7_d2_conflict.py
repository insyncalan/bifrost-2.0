"""P7 D2, the conflict read: a queued PR that cannot merge gives NO dequeue event; it reaches the engine only from the PR's mergeable state. The Dum-E pr.get detail
(flat: head_sha, head_ref, labels as names, mergeable bool|None, mergeable_state) becomes the collector's PR item (collector.dume_pr_item); a PR whose mergeable is False
is one MERGE_CONFLICT -> MERGE_FAILED reason conflict (-> Rework), never an order to queue again. mergeable None (GitHub still computing) is NOT a conflict.
Fixtures only, no live call. Run: cd engine && python3 -m unittest tests.test_p7_d2_conflict"""
import json
import unittest

from bifrost import collector, merge_path
from bifrost.collector import Collector
from tests import test_p7_d2_wire as W
from tests.test_p7_queue_again import REAL, FakeGitHub, bot

H = "b" * 40


def detail(**kw):
    d = {"number": 2500, "title": "Row 1712 fix", "state": "open", "draft": False, "head_sha": H, "head_ref": "team-cap-1712-27-11", "base_ref": "main", "mergeable": False,
         "mergeable_state": "dirty", "created_at": "c", "labels": ["queue"], "updated_at": "2026-11-27T02:00:00Z", "closed_at": None, "merged_at": None, "merge_commit_sha": None,
         "html_url": "https://example.invalid/pr/2500", "merged": False, "body_len": 3, "body_head": "abc"}
    d.update(kw)
    return d


def facts(d, times=1):
    out = []
    c = Collector(out.append)
    for _ in range(times):
        c.ingest(collector.dume_pr_item(d))
    return out


class ConflictRead(unittest.TestCase):
    def test_1_mergeable_false_and_dirty_on_a_queued_open_pr_is_one_merge_conflict_then_merge_failed(self):
        out = facts(detail(), times=2)                                       # the next hourly read of the same head adds nothing
        self.assertEqual([(e["name"], e["ticket"], e["head_sha"], e["result"]) for e in out], [("MERGE_CONFLICT", "1712", H, "fail")])
        self.assertEqual(merge_path.engine_events(out), [merge_path.merge_failed(H, "conflict", "1712")])

    def test_2_mergeable_false_without_a_state_is_a_conflict_too(self):
        self.assertEqual([e["name"] for e in facts(detail(mergeable_state=None))], ["MERGE_CONFLICT"])

    def test_3_mergeable_none_is_never_a_conflict_whatever_the_state_says(self):
        for st in ("unknown", None, "dirty", "clean"):
            self.assertEqual(facts(detail(mergeable=None, mergeable_state=st)), [], st)

    def test_4_a_clean_or_contradicting_read_gives_no_fact(self):
        for kw in ({"mergeable": True, "mergeable_state": "clean"}, {"mergeable": True, "mergeable_state": "dirty"}, {"mergeable": False, "mergeable_state": "clean"},
                   {"labels": ["v1.4"]}, {"labels": []}):
            self.assertEqual(facts(detail(**kw)), [], kw)

    def test_5_a_closed_or_merged_pr_gives_no_conflict(self):
        for kw in ({"state": "closed"}, {"state": "closed", "merged": True, "merged_at": "2026-11-27T03:00:00Z", "mergeable": False}):
            self.assertNotIn("MERGE_CONFLICT", [e["name"] for e in facts(detail(**kw))], kw)

    def test_6_a_malformed_read_gives_no_fact_and_no_raise(self):
        for bad in (None, {}, detail(head_sha="nope"), detail(head_sha=None), detail(labels=None), detail(labels="queue")):
            self.assertEqual(facts(bad) if bad is not None else [], [], bad)

    def test_7_a_conflict_and_a_dequeue_of_the_same_head_both_reach_the_engine_and_the_conflict_stands(self):
        dq = {"name": "MERGE_DEQUEUED", "head_sha": H, "ticket": "1712", "pr": 2500, "dequeue_code": "CHECKS_INTERRUPTED", "left_at": W.LEFT, "queued_at": "2026-11-27T08:33:14+00:00"}
        for order in (facts(detail()) + [dq], [dq] + facts(detail())):
            types = sorted(e["type"] for e in merge_path.engine_events(order))
            self.assertEqual(types, ["MERGE_FAILED", "MERGE_INTERRUPTED"], types)


class ConflictGivesNoQueueAgain(W.P7D2Wire.__mro__[1]):                      # unittest.TestCase
    setUp = W.P7D2Wire.setUp                  # a ledger with ticket 9 in stage 4 and one MERGE_INTERRUPTED (the wire's own fixture)
    put, run_tick, results, step = W.P7D2Wire.put, W.P7D2Wire.run_tick, W.P7D2Wire.results, W.P7D2Wire.step

    def rework(self):
        """The ledger's Rework as the engine writes it (engine_gate: "4R" is stage 4 with sub_state rework): the stage number stays 4."""
        import sqlite3
        con = sqlite3.connect(self.path)
        try:
            (js,) = con.execute("SELECT state FROM ticket_state WHERE ticket = '9'").fetchone()
            con.execute("UPDATE ticket_state SET sub_state = 'rework', state = ? WHERE ticket = '9'", (json.dumps(dict(json.loads(js), sub_state="rework")),))
            con.commit()
        finally:
            con.close()

    def test_8_a_ticket_in_rework_after_the_conflict_gets_no_order_and_no_executor_call(self):
        from bifrost import tick
        self.assertEqual(len(tick.queue_again_orders(self.path)), 1)              # before: the interruption alone is one order
        self.rework()                                                              # the conflict (MERGE_FAILED) moved it to 4R
        self.assertEqual(tick.queue_again_orders(self.path), [])
        gh = FakeGitHub([bot(7213662373, REAL)], react=False)
        code, said = self.run_tick(gh)
        self.assertEqual(self.results(), [])
        self.assertEqual(self.step(said), [])
        self.assertEqual(gh.calls, [])

    def test_9_the_merge_path_gives_no_order_for_a_ticket_in_4r(self):
        intr = {"ticket": "9", "head_sha": H, "left_at": W.LEFT, "pr": 7}
        self.assertIsNone(merge_path.requeue_order(intr, {"state": "4R", "work": "active"}, set()))


STATE4 = {"stage": 4, "sub_state": None, "work_state": "active", "head": None, "since": 1, "hold": None, "escalated_to": None, "engine": {"state": "4", "work": "active", "done_check_failed": False}}


class ConflictPins(unittest.TestCase):
    def after_head(self, items):
        """The facts the items AFTER the first one give. items[0] is the set-up (pr_seen: it names the PR's head, and since P9a-12 it is itself one PR_HEAD_CHANGED fact):
        it is ingested with a silent emit, so a pin counts only what the comment (the rest) gives."""
        out = []
        c = Collector(lambda e: None)
        c.ingest(items[0])
        c.emit = out.append
        for i in items[1:]:
            c.ingest(i)
        return out

    def ledger_states(self, events):
        """The engine events (merge_path.engine_events) as the gateway's decide (engine_gate.decide) takes them: the ticket's state after each one."""
        from bifrost import engine_gate
        st, out = STATE4, []
        for n, e in enumerate(events, 1):
            body = dict({k: v for k, v in e.items() if k != "type"}, kind=e["type"])
            st = engine_gate.decide(st, {"ticket": "1712", "seq": n, "source": "engine", "source_id": "s%d" % n, "event": body, "stage": 4, "actor": "dume-bot", "role": "Engine", "ts": 100 + n})
            out.append((st["stage"], st["sub_state"], st["engine"]["state"], st.get("row")))
        return out

    def test_10_merge_interrupted_after_merge_failed_same_head_leaves_ticket_in_rework(self):
        dq = {"name": "MERGE_DEQUEUED", "head_sha": H, "ticket": "1712", "pr": 2500, "dequeue_code": "CHECKS_INTERRUPTED", "left_at": W.LEFT, "queued_at": "2026-11-27T08:33:14+00:00"}
        events = merge_path.engine_events(facts(detail()) + [dq])
        self.assertEqual([(e["type"], e["head_sha"]) for e in events], [("MERGE_FAILED", H), ("MERGE_INTERRUPTED", H)])
        # TRUE result, read from the code: MERGE_INTERRUPTED has no row in rules/transitions.json, so the ledger RECORDS it and the state stays where the conflict put it: 4R (stage 4, Rework)
        self.assertEqual(self.ledger_states(events), [(4, "rework", "4R", "T20"), (4, "rework", "4R", "T20")])
        self.assertEqual(self.ledger_states(events[::-1]), [(4, None, "4", None), (4, "rework", "4R", "T20")])      # the other order: the interruption changes nothing, the conflict then moves to 4R
        self.assertIsNone(merge_path.requeue_order(dict(events[1], pr=2500), {"state": "4R", "work": "active"}, set()))      # and no order to queue it again

    def test_p7_d2_mergify_refusal_comment_ignored_for_conflict(self):
        # INVENTED fixture: no real refusal text of Mergify for a conflicting PR is known here. It copies the shape of the bot comments of test_p7_dequeue (comment(): a mergify[bot]
        # issue_comment on the PR) with a plain body (no hidden payload block) and a made-up sentence; nothing in the code reads the sentence.
        from tests.test_p7_dequeue import FIRST, body, comment, pr_seen
        refused = body(dict(FIRST, state="refused", dequeue_reason={"code": "PR_CONFLICT", "label": "conflict", "message": "invented"}))      # invented state and code, the real payload frame
        for text in (refused, "The pull request cannot be queued: it has merge conflicts that must be resolved first.", "**Merge conflict**: this pull request conflicts with main."):
            for action in ("created", "edited"):
                conflict = [{"name": "MERGE_CONFLICT", "head_sha": H, "ticket": "1712", "pr": 7}]
                base = merge_path.engine_events(conflict)
                got = self.after_head([pr_seen(H), comment(text, action=action)])
                self.assertEqual(got, [], (text, action))      # the comment alone gives no collector fact
                self.assertEqual(merge_path.engine_events(got + conflict), base, (text, action))
                self.assertEqual([e["type"] for e in base], ["MERGE_FAILED"])      # one event, no MERGE_INTERRUPTED, so no order to queue again either

    def test_p7_d2_comment_of_a_non_bot_login_gives_no_fact(self):
        from tests.test_p7_dequeue import FIRST, body, comment, pr_seen
        self.assertEqual([e["name"] for e in self.after_head([pr_seen(H), comment(body(FIRST))])], ["MERGE_DEQUEUED"])      # control: the same comment from the bot is one fact
        for login in ("octocat", "mergify", "mergify-bot", "github-actions[bot]"):
            self.assertEqual(self.after_head([pr_seen(H), comment(body(FIRST), user=login)]), [], login)

    def test_p7_d2_comment_action_deleted_gives_no_fact(self):
        from tests.test_p7_dequeue import FIRST, body, comment, pr_seen
        for action in ("created", "edited"):
            self.assertEqual([e["name"] for e in self.after_head([pr_seen(H), comment(body(FIRST), action=action)])], ["MERGE_DEQUEUED"], action)      # control
        for action in ("deleted", None, ""):
            self.assertEqual(self.after_head([pr_seen(H), comment(body(FIRST), action=action)]), [], action)

    def test_p7_d2_dequeued_state_without_left_at_gives_no_dequeued_payload(self):
        from tests.test_p7_dequeue import FIRST, body, comment, pr_seen
        self.assertEqual(len(self.after_head([pr_seen(H), comment(body(FIRST))])), 1)      # control: with left_at it is one fact
        for left in ("missing", None, ""):
            pay = {k: v for k, v in FIRST.items() if k != "left_at"}
            if left != "missing":
                pay["left_at"] = left
            self.assertEqual(self.after_head([pr_seen(H), comment(body(pay))]), [], left)

    def test_p7_d2_dequeued_with_a_conflict_code_gives_no_interruption_and_leaves_the_conflict_alone(self):
        self.assertNotIn("PR_CONFLICT", merge_path.INTERRUPTED_CODES)
        self.assertNotIn("PR_CONFLICT", merge_path.FAILED_CODES)
        self.assertIn("CHECKS_INTERRUPTED", merge_path.INTERRUPTED_CODES)      # the membership test is not an empty one
        dq = {"name": "MERGE_DEQUEUED", "head_sha": H, "ticket": "1712", "pr": 2500, "dequeue_code": "PR_CONFLICT", "left_at": W.LEFT, "queued_at": "2026-11-27T08:33:14+00:00"}
        self.assertEqual(merge_path.engine_events([dq]), [])      # alone: recorded by the collector, no engine event
        events = merge_path.engine_events(facts(detail()) + [dq])
        self.assertEqual([(e["type"], e["head_sha"]) for e in events], [("MERGE_FAILED", H)])      # the conflicting PR: one MERGE_FAILED, no MERGE_INTERRUPTED
        self.assertEqual([e["type"] for e in merge_path.engine_events([dq] + facts(detail()))], ["MERGE_FAILED"])
        self.assertEqual(merge_path.engine_events([dict(dq, dequeue_code="CHECKS_INTERRUPTED")])[0]["type"], "MERGE_INTERRUPTED")      # control: a real interruption code still gives one

if __name__ == "__main__":
    unittest.main()
