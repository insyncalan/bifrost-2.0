"""P9a-13: the hourly read of an OPEN PR (collector.rest_pr_item, as live_reads.mergeable_items hands it on) writes PR_HEAD_CHANGED when its head differs from the last head
the collector saw for that PR. Same key (pr:<n>:head:<sha>) and fields as P9a-12, so a synchronize and the read of the same head are one fact. previous_head is the earlier head,
never the new one; forced is false (a read cannot tell). A first read with no earlier head gives no fact (P9a-12 gives previous_head null for a live event, because the event is
itself the change; a read of one head is not a change). A merged or closed PR gives none; a read that failed is not a read.
Offline: recorded shapes and a temp ledger. LIMITS: not run against a real PR read; live_reads.mergeable_items still hands on only dirty queued PRs (its pins are unchanged), so the
collector side is what this proves; no read order (P7-06c).
Run: cd engine && python3 -m unittest tests.test_p9a_13_hourly_head"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))

from bifrost import collector, dume, github_lines

T0 = 1_795_780_000 + 10 ** 7
A, B, C = "a" * 40, "b" * 40, "c" * 40


def read(head=B, n=7, ref="row-9", title="Row 9", state="open", merged=False, at="2026-11-27T09:30:00Z"):
    pr = {"number": n, "state": state, "merged": merged, "head": {"sha": head, "ref": ref}, "title": title, "updated_at": at, "html_url": "https://example.test/%s" % n}
    return hourly(collector.rest_pr_item(pr))


def hourly(item):
    """the item as the hourly open-PR read hands it on (the marker live_reads.mergeable_items sets); a conflict read (P7-12) has none"""
    return dict(item, hourly=True)


def sync(head=B, before=A, n=7, ref="row-9", title="Row 9"):
    return {"event": "pull_request", "payload": {"action": "synchronize", "number": n, "before": before, "after": head, "sender": {"login": "x"},
            "pull_request": {"number": n, "state": "open", "head": {"sha": head, "ref": ref}, "title": title, "updated_at": "2026-11-27T08:30:00Z", "html_url": "https://example.test/%s" % n}}}


def collect(items):
    out = []
    c = collector.Collector(out.append)
    for i in items:
        c.ingest(i)
    return [l for l in out if l["name"] == "PR_HEAD_CHANGED"]


class Hourly(unittest.TestCase):
    def test_1_head_moved_between_two_reads_gives_one_fact(self):
        got = collect([read(A), read(B)])
        self.assertEqual(len(got), 1)
        e = got[0]
        self.assertEqual((e["ticket"], e["pr"], e["head_sha"], e["previous_head"], e["forced"]), ("9", 7, B, A, False))
        self.assertEqual((e["source_id"], e["event_id"]), ("pr:7:head:" + B, "github:pr:7:head:" + B))
        self.assertEqual(e["time"], "2026-11-27T13:30:00+04:00")

    def test_2_same_head_again_gives_none(self):
        self.assertEqual(collect([read(A), read(A), read(A)]), [])
        self.assertEqual(len(collect([read(A), read(B), read(B)])), 1)

    def test_3_synchronize_then_read_of_the_same_head_is_one_fact(self):
        got = collect([sync(B, A), read(B)])
        self.assertEqual([(e["head_sha"], e["previous_head"]) for e in got], [(B, A)])
        got = collect([read(A), sync(B, A), read(B)])
        self.assertEqual(len(got), 1)

    def test_3b_read_then_synchronize_of_the_same_head_is_one_fact(self):
        got = collect([read(A), read(B), sync(B, A)])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["source_id"], "pr:7:head:" + B)

    def test_4_first_read_with_no_earlier_head_gives_none(self):
        self.assertEqual(collect([read(B)]), [])

    def test_5_a_second_move_is_a_second_fact_and_previous_is_never_new(self):
        got = collect([read(A), read(B), read(C)])
        self.assertEqual([(e["head_sha"], e["previous_head"]) for e in got], [(B, A), (C, B)])
        self.assertTrue(all(e["previous_head"] != e["head_sha"] for e in got))

    def test_6_merged_or_closed_pr_gives_no_head_fact(self):
        self.assertEqual(collect([read(A), read(B, state="closed", merged=True)]), [])
        self.assertEqual(collect([read(A), read(B, state="closed")]), [])
        merged_at = collector.rest_pr_item({"number": 7, "state": "closed", "merged_at": "2026-11-27T09:00:00Z", "head": {"sha": B, "ref": "row-9"}, "title": "Row 9"})
        self.assertEqual(collect([read(A), merged_at]), [])

    def test_7_a_read_that_failed_is_not_a_fact(self):
        self.assertEqual(collect([read(A), {"event": "pull_request", "delivery": "rest:7", "payload": {}}]), [])
        self.assertEqual(collect([read(A), hourly(collector.dume_pr_item(None))]), [])
        self.assertEqual(collect([read(A), hourly(collector.dume_pr_item({"number": 7, "head_sha": "zz", "labels": []}))]), [])

    def test_8_bad_sha_gives_none(self):
        self.assertEqual(collect([read(A), read("abc123"), read("B" * 40), read(None)]), [])
        self.assertEqual(collect([read(A), read(B)])[0]["previous_head"], A)

    def test_9_no_row_gives_none(self):
        self.assertEqual(collect([read(A, ref="feature-x", title="Tidy"), read(B, ref="feature-x", title="Tidy")]), [])

    def test_10_a_live_event_with_no_action_is_not_a_read(self):
        item = read(B)
        item["delivery"] = "hook:1"
        got = collect([sync(A, "9" * 40), item])
        self.assertEqual([(e["head_sha"], e["previous_head"]) for e in got], [(A, "9" * 40)])      # the synchronize only

    def test_11_state_roundtrip_keeps_the_head_and_the_dedupe(self):
        out = []
        c = collector.Collector(out.append)
        c.ingest(read(A))
        d = collector.Collector(out.append)
        d.load_state(c.state())
        d.ingest(read(B))
        e = collector.Collector(out.append)
        e.load_state(d.state())
        e.ingest(read(B))
        self.assertEqual([(l["head_sha"], l["previous_head"]) for l in out if l["name"] == "PR_HEAD_CHANGED"], [(B, A)])

    def test_12_an_open_read_without_a_head_move_still_gives_nothing(self):
        out = []
        collector.Collector(out.append).ingest(read(A))
        self.assertEqual(out, [])

    def test_14_a_merge_queue_draft_read_gives_no_head_fact(self):
        q = dict(ref="mergify/merge-queue/x", title="merge queue: checking #7 on main (3a41155)")
        self.assertEqual(collect([read(A), read(B, **q)]), [])
        self.assertEqual(collect([read(A, **q), read(B, **q)]), [])

    def test_15_a_bad_earlier_head_gives_no_fact(self):
        out = []
        c = collector.Collector(out.append)
        c.ingest(read("abc123"))
        c.ingest(read(B))
        self.assertEqual([l for l in out if l["name"] == "PR_HEAD_CHANGED"], [])

    def test_16_state_roundtrip_through_json(self):
        out = []
        c = collector.Collector(out.append)
        c.ingest(read(A))
        s = json.loads(json.dumps(c.state()))
        d = collector.Collector(out.append)
        d.load_state(s)
        d.ingest(read(B))
        self.assertEqual([(l["head_sha"], l["previous_head"]) for l in out if l["name"] == "PR_HEAD_CHANGED"], [(B, A)])

    def test_17_a_rest_item_with_an_action_is_not_the_hourly_read(self):
        item = read(B)
        item["payload"]["action"] = "edited"
        self.assertEqual(collect([read(A), item]), [])

    def test_18_a_detail_with_no_state_or_a_state_that_is_not_open_gives_none(self):
        for state in (None, "OPEN", "Open", "opened", ""):
            item = hourly(collector.dume_pr_item({"number": 7, "head_sha": B, "head_ref": "row-9", "title": "Row 9", "state": state, "labels": []}))
            first = hourly(collector.dume_pr_item({"number": 7, "head_sha": A, "head_ref": "row-9", "title": "Row 9", "state": "open", "labels": []}))
            self.assertEqual(collect([first, item]), [], state)
            self.assertEqual(collect([read(A), read(B, state=state)]), [], state)
        no_key = hourly(collector.dume_pr_item({"number": 7, "head_sha": A, "head_ref": "row-9", "title": "Row 9", "labels": []}))
        no_key2 = hourly(collector.dume_pr_item({"number": 7, "head_sha": B, "head_ref": "row-9", "title": "Row 9", "labels": []}))
        self.assertEqual(collect([no_key, no_key2]), [])

    def test_19_a_pr_number_that_is_not_an_int_gives_none(self):
        for n in (True, "7", None, 7.0):
            self.assertEqual(collect([read(A, n=n), read(B, n=n)]), [], repr(n))

    def test_22_a_pr_number_that_is_zero_or_negative_gives_none_and_does_not_crash(self):
        # the code keeps the head for such a number but writes no fact: only an int above zero is a PR number
        for n in (0, -1, -7):
            self.assertEqual(collect([read(A, n=n), read(B, n=n)]), [], repr(n))
            self.assertEqual(collect([read(A, n=n), read(B, n=n), read(C, n=n)]), [], repr(n))

    def test_20_the_read_fact_carries_result_actor_and_evidence(self):
        def with_user(head):
            item = read(head)
            item["payload"]["sender"] = {"login": "author-x"}
            return item
        got = collect([with_user(A), with_user(B)])
        self.assertEqual(len(got), 1)
        e = got[0]
        self.assertEqual(e["result"], "not checked")
        self.assertEqual(e["actor"], "author-x")
        self.assertEqual(e["evidence"], "https://example.test/7")

    def test_21_a_delivery_that_is_not_rest_colon_is_not_a_read(self):
        for delivery in ("rest", "restx", "rest-7", "restore"):
            item = read(B)
            item["delivery"] = delivery
            self.assertEqual(collect([read(A), item]), [], delivery)


class OnlyHourly(unittest.TestCase):
    """the head read belongs to the hourly open-PR read alone: a conflict read (P7-12, collector.dume_pr_item / rest_pr_item with no hourly marker) gives no PR_HEAD_CHANGED"""

    def conflict(self, head):
        return collector.dume_pr_item({"number": 7, "head_sha": head, "head_ref": "row-9", "title": "Row 9", "state": "open", "mergeable": False, "mergeable_state": "dirty",
                                       "labels": ["merge-queue"]})

    def test_23_a_conflict_style_read_of_a_moved_head_gives_no_head_fact(self):
        self.assertEqual(collect([self.conflict(A), self.conflict(B)]), [])
        self.assertEqual(collect([collector.rest_pr_item(read(A)["payload"]["pull_request"]), collector.rest_pr_item(read(B)["payload"]["pull_request"])]), [])

    def test_24_the_hourly_read_of_the_same_moved_head_gives_one_fact(self):
        got = collect([hourly(self.conflict(A)), hourly(self.conflict(B))])
        self.assertEqual([(g["head_sha"], g["previous_head"]) for g in got], [(B, A)])

    def test_25_a_conflict_read_still_moves_the_seen_head_for_a_later_hourly_read(self):
        got = collect([self.conflict(A), self.conflict(B), read(C)])
        self.assertEqual([(g["head_sha"], g["previous_head"]) for g in got], [(C, B)])

    def test_26_the_hourly_marker_is_set_by_rest_pr_item_only_when_asked(self):
        pr = read(A)["payload"]["pull_request"]
        self.assertNotIn("hourly", collector.rest_pr_item(pr))
        self.assertIs(collector.rest_pr_item(pr, hourly=True)["hourly"], True)
        self.assertIs(collector.rest_pr_item(pr, hourly=False).get("hourly"), None)

    def test_27_the_items_live_reads_hands_on_carry_the_hourly_marker(self):
        from bifrost import live_reads
        pr = {"number": 7, "state": "open", "mergeable_state": "dirty", "head": {"sha": A, "ref": "row-9"}, "title": "Row 9", "labels": [{"name": collector.QUEUE_LABEL}]}

        class Poller:
            def get(self, path):
                return dict(pr)
        got = live_reads.mergeable_items(Poller(), "o/r", [pr], 10, {})
        self.assertEqual([i.get("hourly") for i in got["items"]], [True])


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gw = dume.Gateway(os.path.join(self.tmp.name, "l.db"), now=lambda: T0, backup=False)
        self.addCleanup(self.gw.close)

    def test_13_ledger_replay_applies_it(self):
        facts = collect([read(A), read(B)])
        envs = github_lines.handed_on(facts)
        self.assertEqual([self.gw.take_in(e) for e in envs], ["queued"])
        r = self.gw.replay()
        self.assertEqual((r["applied"], r["rejected"]), (1, 0))
        self.assertEqual([(t, k) for t, k in self.gw.con.execute("SELECT ticket, kind FROM event_log")], [("9", "PR_HEAD_CHANGED")])
        self.assertEqual(envs[0]["event"], {"kind": "PR_HEAD_CHANGED", "pr": 7, "head_sha": B, "previous_head": A, "forced": False})


if __name__ == "__main__":
    unittest.main()
