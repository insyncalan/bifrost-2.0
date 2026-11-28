"""P9a-12: the collector writes PR_HEAD_CHANGED from a pull_request "synchronize": the PR's head moved, with the PR number and the old and new head.
Keyed source + "pr:<n>:head:<new sha>", so a live event and the catch-up read of the same (PR, head) are one event. github_lines.envelope makes it a ledger record (not a move).
Offline: recorded payloads and a temp ledger. LIMITS: does not prove the live feed delivers synchronize, nor that the hourly read sees a head moved between two reads; the push HEAD_CHANGED is untouched.
Run: cd engine && python3 -m unittest tests.test_p9a_12_pr_head_changed"""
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


def sync(head=B, before=A, n=7, ref="row-9", title="Row 9", forced=None, at="2026-11-27T08:30:00Z"):
    p = {"action": "synchronize", "number": n, "before": before, "after": head, "sender": {"login": "x"},
         "pull_request": {"number": n, "state": "open", "head": {"sha": head, "ref": ref}, "title": title, "updated_at": at, "html_url": "https://example.test/%s" % n}}
    if forced is not None:
        p["forced"] = forced
    return {"event": "pull_request", "payload": p}


def collect(items):
    out = []
    c = collector.Collector(out.append)
    for i in items:
        c.ingest(i)
    return [l for l in out if l["name"] == "PR_HEAD_CHANGED"]


class Collector(unittest.TestCase):
    def test_1_synchronize_gives_one_fact_with_every_field(self):
        got = collect([sync()])
        self.assertEqual(len(got), 1)
        e = got[0]
        self.assertEqual((e["ticket"], e["pr"], e["head_sha"], e["previous_head"], e["forced"]), ("9", 7, B, A, False))
        self.assertEqual((e["source_id"], e["event_id"]), ("pr:7:head:" + B, "github:pr:7:head:" + B))
        self.assertTrue(e["time"].endswith("+04:00"))
        self.assertEqual(e["time"], "2026-11-27T12:30:00+04:00")

    def test_2_same_pr_and_head_twice_is_one_event(self):
        self.assertEqual(len(collect([sync(), sync()])), 1)
        self.assertEqual(len(collect([sync(at="2026-11-27T08:30:00Z"), sync(at="2026-11-27T09:30:00Z")])), 1)

    def test_3_a_new_head_on_the_same_pr_is_a_second_event(self):
        got = collect([sync(), sync(head=C, before=B)])
        self.assertEqual([(e["head_sha"], e["previous_head"]) for e in got], [(B, A), (C, B)])

    def test_4_a_pr_with_no_row_gives_no_event(self):
        self.assertEqual(collect([sync(ref="feature-x", title="Tidy")]), [])

    def test_5_a_head_that_is_not_40_hex_gives_no_event(self):
        self.assertEqual(collect([sync(head="abc123"), sync(head="B" * 40), sync(head=None)]), [])

    def test_6_other_actions_give_none_and_a_bad_before_is_null(self):
        other = sync()
        other["payload"]["action"] = "labeled"
        self.assertEqual(collect([other]), [])
        got = collect([sync(before="zz")])
        self.assertEqual(len(got), 1)
        self.assertIsNone(got[0]["previous_head"])

    def test_7_previous_head_falls_back_to_the_head_seen_before(self):
        item = sync(head=C)
        del item["payload"]["before"]
        got = collect([sync(), item])
        self.assertEqual([(e["head_sha"], e["previous_head"]) for e in got], [(B, A), (C, B)])

    def test_7b_previous_head_is_never_the_new_head(self):
        item = sync()
        del item["payload"]["before"]
        got = collect([sync(), item, sync(head=B)])      # the same head seen again with no `before`: no event (same key), and a first sight has no previous head
        self.assertEqual([(e["head_sha"], e["previous_head"]) for e in got], [(B, A)])
        late = sync(head=C)
        del late["payload"]["before"]
        out = collect([{"event": "check_run", "payload": {"check_run": {"status": "completed", "head_sha": C, "name": "t", "id": 1, "completed_at": "2026-11-27T08:00:00Z",
                                                                    "pull_requests": [{"number": 7}], "check_suite": {"head_branch": "row-9"}, "conclusion": "success"}}}, late])
        self.assertIsNone(out[0]["previous_head"])      # a check run already named this head for the PR: it is not the previous head

    def test_8_forced_is_taken_from_the_payload(self):
        self.assertTrue(collect([sync(forced=True)])[0]["forced"])

    def test_9_the_push_head_changed_is_unchanged(self):
        out = []
        collector.Collector(out.append).ingest({"event": "push", "payload": {"ref": "refs/heads/row-9", "before": A, "after": B, "forced": True, "sender": {"login": "x"}, "repository": {"pushed_at": 1795780000}}})
        self.assertEqual([(l["name"], l["source_id"]) for l in out], [("HEAD_CHANGED", "push:refs/heads/row-9:" + B)])

    def test_10_state_roundtrip_keeps_the_dedupe(self):
        out = []
        c = collector.Collector(out.append)
        c.ingest(sync())
        d = collector.Collector(out.append)
        d.load_state(c.state())
        d.ingest(sync())
        self.assertEqual(len([l for l in out if l["name"] == "PR_HEAD_CHANGED"]), 1)


class Envelope(unittest.TestCase):
    def line(self, **kw):
        l = collect([sync()])[0]
        l.update(kw)
        return l

    def test_6_a_ledger_record_with_pr_head_and_previous_head(self):
        env = github_lines.envelope(self.line())
        self.assertEqual(env["event"], {"kind": "PR_HEAD_CHANGED", "pr": 7, "head_sha": B, "previous_head": A, "forced": False})
        self.assertEqual((env["ticket"], env["source"], env["source_id"], env["head"]), ("9", "github", "pr:7:head:" + B, B))
        self.assertNotIn("PR_HEAD_CHANGED", github_lines.MOVES)
        self.assertIn("PR_HEAD_CHANGED", github_lines.RECORDS)

    def test_6_no_ticket_or_no_whole_head_or_no_pr_gives_none(self):
        self.assertIsNone(github_lines.envelope(self.line(ticket=None)))
        self.assertIsNone(github_lines.envelope(self.line(head_sha="abc")))
        self.assertIsNone(github_lines.envelope(self.line(head_sha=None)))
        self.assertIsNone(github_lines.envelope(self.line(pr=None)))

    def test_6_a_previous_head_that_is_not_whole_is_null(self):
        self.assertIsNone(github_lines.envelope(self.line(previous_head="abc"))["event"]["previous_head"])


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.gw = dume.Gateway(os.path.join(self.tmp.name, "l.db"), now=lambda: T0, backup=False)
        self.addCleanup(self.gw.close)

    def test_7_ledger_holds_it_after_replay_and_a_replayed_line_is_a_duplicate(self):
        facts = collect([sync(), sync(head=C, before=B)])
        envs = github_lines.handed_on(facts)
        self.assertEqual([self.gw.take_in(e) for e in envs], ["queued", "queued"])
        r = self.gw.replay()
        self.assertEqual((r["applied"], r["rejected"]), (2, 0))
        rows = [(t, k) for t, k in self.gw.con.execute("SELECT ticket, kind FROM event_log ORDER BY id")]
        self.assertEqual(rows, [("9", "PR_HEAD_CHANGED")] * 2)
        self.assertEqual([self.gw.take_in(e) for e in envs], ["duplicate", "duplicate"])
        r2 = self.gw.replay()
        self.assertEqual((r2["applied"], r2["rejected"]), (0, 0))


if __name__ == "__main__":
    unittest.main()
