"""Row 2345: the Collector emits READY_FOR_QA for a PR OPENED ready (draft false), so feed-runs.jsonl gets the line exit_tick reads (AP1 to AP5).
The Events API object of a PullRequestEvent has only base, head, id, number, url (Jarvis proof 16-12, Dum-E key evlist-probe-16-12-0035). tools/feed_events.py makes ONE pr.get per opened PR and adds draft, updated_at, title and the
author to the payload; the Collector stays pure. A failed pr.get, or a draft that is not a boolean, gives PR_OPENED only plus one NOT CHECKED line, never READY_FOR_QA."""
import json
import os
import unittest

from test_g11_feed_intake import Env
from test_g11_kv_run_log_2302 import CODE, pr_event
from bifrost import collector
import exit_tick_kv  # noqa: E402,F401
import exit_tick  # noqa: E402
import feed_events as fe  # noqa: E402

HEAD = "a" * 40


def item(action, **pr_extra):
    pr = {"number": 3333, "title": "Row 5: x", "head": {"sha": HEAD, "ref": "row-5"}, "user": {"login": "insyncalan"}, "updated_at": "2026-12-03T10:00:00Z", "html_url": "u"}
    pr.update(pr_extra)
    return {"event": "pull_request", "delivery": "d", "payload": {"action": action, "pull_request": pr, "sender": {"login": "insyncalan"}}}


def names(evs):
    return [e["name"] for e in evs]


def prget_reply(draft, updated="2026-12-15T20:00:00Z"):
    return {"status": "done", "detail": {"pr": {"number": 9, "title": "Row 7: t", "state": "open", "draft": draft, "head_sha": HEAD, "updated_at": updated}}}


class Collect(unittest.TestCase):
    def test_an_opened_non_draft_pr_gives_pr_opened_and_ready_for_qa(self):      # AP1
        col = collector.Collector()
        got = col.ingest(item("opened", draft=False))
        self.assertEqual(names(got), ["PR_OPENED", "READY_FOR_QA"])
        self.assertEqual({(e["head_sha"], e["ticket"], e["pr"]) for e in got}, {(HEAD, "5", 3333)})
        self.assertEqual(got[1]["event_id"], "github:pr:3333:ready:%s:%s" % (HEAD, collector.dubai("2026-12-03T10:00:00Z")))
        self.assertEqual(col.not_checked, [])

    def test_an_opened_draft_pr_gives_pr_opened_only(self):      # AP2 (pin: passes before and after)
        col = collector.Collector()
        self.assertEqual(names(col.ingest(item("opened", draft=True))), ["PR_OPENED"])
        self.assertEqual(col.not_checked, [])

    def test_ready_for_review_still_gives_one_ready_for_qa_and_a_repeat_adds_none(self):      # AP3 (pin)
        col = collector.Collector()
        col.ingest(item("opened", draft=True))
        self.assertEqual(names(col.ingest(item("ready_for_review", draft=False))), ["READY_FOR_QA"])
        self.assertEqual(col.ingest(item("ready_for_review", draft=False)), [])      # the same head, the same id: nothing more

    def test_opened_ready_then_ready_for_review_is_one_signal_for_exit_tick(self):      # AP3, the named limit: two READY_FOR_QA for one head, exit_tick keeps the latest entry per ticket
        col = collector.Collector()
        evs = col.ingest(item("opened", draft=False)) + col.ingest(item("ready_for_review", draft=False, updated_at="2026-12-03T10:05:00Z"))
        rq = [e for e in evs if e["name"] == "READY_FOR_QA"]
        self.assertEqual(len(rq), 2)
        self.assertEqual(len({e["head_sha"] for e in rq}), 1)
        by_ticket = {}
        for e in rq:
            by_ticket[e["ticket"]] = e      # the run log reader keeps the latest per ticket (tools/exit_tick.py _runlog_events)
        self.assertEqual(len(by_ticket), 1)

    def test_a_payload_without_a_boolean_draft_is_not_checked_never_ready(self):      # AP4 (the pure part)
        for odd in (None, "false", 0):
            col = collector.Collector()
            got = col.ingest(item("opened", draft=odd))
            self.assertEqual(names(got), ["PR_OPENED"], odd)
            self.assertEqual(len(col.not_checked), 1, odd)
            self.assertTrue(col.not_checked[0].startswith("NOT CHECKED: PR 3333"), col.not_checked)
        col = collector.Collector()      # no draft key at all (an older source): PR_OPENED only, never ready; the feed always sets the key (None when pr.get failed)
        self.assertEqual(names(col.ingest(item("opened"))), ["PR_OPENED"])


class Feed(Env):
    def prget_send(self, reply):
        def send(op, repo, target, payload, requester, key, reason="", wait=90, **kw):
            self.ops.append(op)
            return reply if op == "pr.get" else self.send_ok(op, repo, target, payload, requester, key, reason, wait)
        return send

    def poll(self, events, send, log):
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        return self.run_main(["--kv", "--apply", "--state-file", self.state, "--repo", CODE, "--run-log", log], fetch=self.fetch_of(events), send=send)

    def slim(self, i, n, action):      # the real Events API object: only base, head, id, number, url
        e = pr_event(i, n, action)
        e["payload"]["pull_request"] = {k: e["payload"]["pull_request"][k] for k in ("number", "head")}
        e["created_at"] = "2026-12-15T20:00:00Z"      # every real Events API object has it
        return e

    def test_a_failed_pr_get_or_a_non_boolean_draft_is_not_checked_never_ready(self):      # AP4
        for reply in (None, {"status": "failed", "detail": {}}, prget_reply("yes"), prget_reply(None)):
            log = os.path.join(self.d.name, "runs-%s.jsonl" % abs(hash(json.dumps(reply, sort_keys=True))))
            rc, out, err = self.poll([self.slim(2, 9, "opened")], self.prget_send(reply), log)
            self.assertFalse(os.path.exists(log) and "READY_FOR_QA" in open(log).read(), reply)
            self.assertIn("NOT CHECKED: PR 9", out + err, reply)

    def test_an_opened_non_draft_pr_ready_event_is_in_the_run_log_and_exit_tick_reads_it(self):      # AP5
        log = os.path.join(self.d.name, "feed-runs.jsonl")
        rc, out, err = self.poll([self.slim(2, 9, "opened")], self.prget_send(prget_reply(False)), log)
        self.assertEqual(self.ops.count("pr.get"), 1, self.ops)
        with open(log) as f:
            lines = [json.loads(x) for x in f.read().splitlines()]
        self.assertEqual(len(lines), 1, (out, err))
        entry = lines[0]["trigger_log"][0]
        self.assertEqual((entry["name"], entry["ticket"], entry["head_sha"]), ("READY_FOR_QA", "7", HEAD))
        events = exit_tick._runlog_events(log)
        sig, why = exit_tick._signal_of(events.get("7"), "7")
        self.assertIsNone(why)
        self.assertEqual((sig["head"], sig["pr"], sig["ticket"]), (HEAD, 9, "7"))

    def test_only_opened_prs_get_a_pr_get(self):      # the cost bound: one read per opened PR of the poll, none for other actions
        log = os.path.join(self.d.name, "feed-runs.jsonl")
        self.poll([self.slim(2, 9, "opened"), self.slim(3, 9, "labeled")], self.prget_send(prget_reply(True)), log)
        self.assertEqual(self.ops.count("pr.get"), 1, self.ops)


if __name__ == "__main__":
    unittest.main()
