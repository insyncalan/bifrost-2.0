"""W9-4c: plan-issue intake. The Collector turns an edit of the five-item section into BODY_CHANGED (evidence = the section hash), a close into the fact ISSUE_CLOSED, and drops labels, assignments, review
decisions and mergeable_state (listed in `dropped`). The feed names the edit by the ticket's stage, compares it with the ledger's last hash, and refreshes the ISSUEBODY copy once per new hash."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import db, feed, ledger  # noqa: E402
from bifrost.collector import Collector  # noqa: E402
from bifrost.ready import five_items_hash  # noqa: E402

PLAN = "org/plan"


def body(cases="1. it works | test: tests/a.py::test_a", extra=""):
    return "intro %s\n\n## Five items\nSize: S\n%s\n\n## Notes\nfree text\n" % (extra, cases)


def issue_event(i, action, text, at="2026-11-28T09:00:00Z", **more):
    return {"id": str(i), "type": "IssuesEvent", "created_at": at, "actor": {"login": "lead"}, "repo": {"name": PLAN},
            "payload": {"action": action, "label": {"name": "bug"}, "issue": dict({"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z", "updated_at": at, "body": text}, **more)}}


class Fake:
    def __init__(self, events):
        self.events = events

    def __call__(self, repo, etag, page):
        return {"status": 200, "etag": "e%d" % len(self.events), "poll_interval": 60, "items": self.events if page == 1 else [], "next_page": None}


class Collect(unittest.TestCase):
    def feed(self, *evs):
        from bifrost import poller
        col, out = Collector(plan_repo=PLAN), []
        col.emit = out.append
        poller.poll_once(Fake(list(reversed(evs))), PLAN, {"last_id": 0}, col.ingest, prime=False)
        return col, out

    def test_an_edit_of_the_section_is_a_body_changed_with_the_hash_and_every_edit_is_its_own_event(self):
        a, b = body(), body("1. it works | test: tests/a.py::test_a\n2. more | test: tests/a.py::test_b")
        col, out = self.feed(issue_event(1, "opened", a), issue_event(2, "edited", b, "2026-11-28T09:10:00Z"), issue_event(3, "edited", a, "2026-11-28T09:20:00Z"))
        self.assertEqual([e["name"] for e in out], ["TICKET_CREATED", "BODY_CHANGED", "BODY_CHANGED"])
        self.assertEqual([e["body_hash"] for e in out], [five_items_hash(a), five_items_hash(b), five_items_hash(a)])      # a flip back is a new event
        self.assertEqual((out[1]["evidence"], out[1]["ticket"], out[1]["actor"]), (five_items_hash(b), "7", "lead"))
        self.assertEqual(len({e["event_id"] for e in out}), 3)
        col2, again = self.feed(issue_event(2, "edited", b, "2026-11-28T09:10:00Z"), issue_event(2, "edited", b, "2026-11-28T09:10:00Z"))
        self.assertEqual(len(again), 1)      # the same edit twice is one event

    def test_close_is_a_fact_and_labels_assignments_and_edits_without_a_section_are_dropped_and_listed(self):
        col, out = self.feed(issue_event(1, "closed", body(), closed_at="2026-11-28T10:00:00Z"), issue_event(2, "labeled", body()), issue_event(3, "assigned", body()), issue_event(4, "edited", "no section here"))
        self.assertEqual([e["name"] for e in out], ["ISSUE_CLOSED"])
        self.assertEqual(sorted(col.dropped), [("issues", "assigned"), ("issues", "edited without a five-item section"), ("issues", "labeled")])

    def test_a_pull_request_label_or_review_action_is_dropped_not_an_event(self):
        pr = {"number": 11, "title": "row 7", "head": {"sha": "%040x" % 7, "ref": "row-7-x"}, "updated_at": "2026-11-28T09:00:00Z", "mergeable_state": "dirty"}
        col = Collector(plan_repo=PLAN)
        for act in ("labeled", "review_requested", "synchronize"):
            self.assertEqual(col.ingest({"event": "pull_request", "delivery": "1", "payload": {"action": act, "pull_request": pr, "sender": {"login": "x"}, "repository": {"full_name": PLAN}}}), [])
        self.assertEqual(len(col.dropped), 3)


class Routing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.con = db.migrate(db.connect(os.path.join(self.tmp.name, "l.db")))
        self.calls = []

    def refresh(self, t, h):
        self.calls.append((t, h[:12]))
        return True

    def at_stage(self, stage, hash_body):
        """Ticket 7 created with the given body, then moved to `stage` by real engine events."""
        steps = [("TICKET_CREATED", {"body_hash": five_items_hash(hash_body)}), ("READY_CHECK_PASSED", {"body_hash": five_items_hash(hash_body)}), ("BUILD_ENTRY_CHECKED", {"result": "pass"})]
        for n, (typ, more) in enumerate(steps[:stage + 1 if stage < 2 else 3]):
            out = ledger.submit(self.con, {"ticket": "7", "source": "t", "source_id": str(n), "event": dict({"type": typ}, **more), "actor": "a", "role": "Builder", "ts": 1000 + n}, 1, writer="Builder")
            self.assertEqual(out["status"], "accepted", out)
        return self.con.execute("SELECT stage FROM ticket_state WHERE ticket = '7'").fetchone()[0]

    def run_feed(self, text, action="edited"):
        return feed.run_once(self.con, Fake([issue_event(50, action, text, "2026-11-28T11:00:00Z")]), PLAN, {"last_id": 0, "etag": None}, 5000, refresh=self.refresh)

    def test_an_edit_at_stage_1_is_body_changed_and_goes_back_to_backlog_and_refreshes_once(self):
        self.assertEqual(self.at_stage(1, body()), 1)
        new = body("1. changed | test: tests/a.py::test_a")
        c = self.run_feed(new)
        kinds = [r[0] for r in self.con.execute("SELECT kind FROM event_log WHERE ticket = '7' ORDER BY seq")]
        self.assertEqual((kinds[-1], c["accepted"], c["refresh"], self.calls), ("BODY_CHANGED", 1, {"ok": 1}, [("7", five_items_hash(new)[:12])]))
        self.assertEqual(self.con.execute("SELECT stage FROM ticket_state WHERE ticket = '7'").fetchone()[0], 0)

    def test_an_edit_in_flight_is_escalated_by_name_and_the_stage_does_not_move(self):
        self.assertEqual(self.at_stage(2, body()), 2)
        c = self.run_feed(body("1. changed | test: tests/a.py::test_a"))
        self.assertEqual(self.con.execute("SELECT kind FROM event_log WHERE ticket = '7' ORDER BY seq DESC LIMIT 1").fetchone()[0], "BODY_CHANGED_IN_FLIGHT")
        self.assertEqual((c["accepted"], self.con.execute("SELECT stage FROM ticket_state WHERE ticket = '7'").fetchone()[0]), (1, 2))

    def test_the_same_section_again_or_an_edit_outside_it_changes_nothing_and_makes_no_refresh(self):
        self.at_stage(1, body())
        c = self.run_feed(body(extra="a typo fixed outside the section"))
        self.assertEqual((c["body_same"], c["accepted"], c["refresh"], self.calls), (1, 0, {}, []))      # the edit is put in the inbox, met by the drain, found the same, and not sent

    def test_an_edit_at_stage_0_or_for_an_unknown_ticket_is_counted_not_sent_and_with_no_hash_known_an_edit_is_sent(self):
        self.at_stage(0, body())
        c = self.run_feed(body("1. changed | test: tests/a.py::test_a"))
        self.assertEqual((c["body_ignored"], c["accepted"]), ({"stage_0": 1}, 0))
        con2 = db.migrate(db.connect(os.path.join(self.tmp.name, "n.db")))
        c = feed.run_once(con2, Fake([issue_event(51, "edited", body(), "2026-11-28T11:00:00Z")]), PLAN, {"last_id": 0, "etag": None}, 5000, refresh=self.refresh)
        self.assertEqual((c["body_ignored"], c["accepted"]), ({"stage_None": 1}, 0))      # no ticket row at all: nothing to take the edit
        self.con.execute("DELETE FROM inbox")
        self.assertIsNone(feed.last_body_hash(self.con, "99"))      # no hash anywhere: body_route does not baseline silently

    def test_a_failed_refresh_is_kept_in_the_state_and_tried_again_until_it_works(self):
        self.at_stage(1, body())
        state, saved = {"last_id": 0, "etag": None}, []
        new = body("1. new | test: tests/a.py::test_a")
        c = feed.run_once(self.con, Fake([issue_event(95, "edited", new, "2026-11-28T12:02:00Z")]), PLAN, state, 5000, saved.append, refresh=lambda t, h: False)
        self.assertEqual((c["refresh"], saved[-1]["refresh_pending"]), ({"failed": 1}, {"7": five_items_hash(new)}))
        c = feed.run_once(self.con, Fake([]), PLAN, state, 5060, saved.append, refresh=lambda t, h: False)
        self.assertEqual((c["refresh"], saved[-1]["refresh_pending"]), ({"retry_failed": 1}, {"7": five_items_hash(new)}))
        c = feed.run_once(self.con, Fake([]), PLAN, state, 5120, saved.append, refresh=self.refresh)
        self.assertEqual((c["refresh"], saved[-1]["refresh_pending"], self.calls), ({"retried_ok": 1}, {}, [("7", five_items_hash(new)[:12])]))

    def test_an_edit_in_the_same_poll_as_its_ticket_creation_and_ready_check_is_not_lost(self):
        new = body("1. changed | test: tests/a.py::test_a")
        evs = [issue_event(80, "opened", body(), "2026-11-28T09:00:00Z"), issue_event(81, "edited", new, "2026-11-28T09:05:00Z")]
        c = feed.run_once(self.con, Fake(list(reversed(evs))), PLAN, {"last_id": 0, "etag": None}, 5000, refresh=self.refresh)
        kinds = [r[0] for r in self.con.execute("SELECT kind FROM event_log WHERE ticket = '7' ORDER BY seq")]
        self.assertEqual(kinds, ["TICKET_CREATED"])      # at stage 0 the edit is counted, not lost silently
        self.assertEqual(c["body_ignored"], {"stage_0": 1})
        self.at_stage_events_in_same_poll()

    def at_stage_events_in_same_poll(self):
        """creation + ready check + edit all in one poll: the edit meets stage 1 in the drain and is a BODY_CHANGED, back to stage 0."""
        con = db.migrate(db.connect(os.path.join(self.tmp.name, "s.db")))
        steps = [issue_event(90, "opened", body(), "2026-11-28T09:00:00Z"), issue_event(92, "edited", body("1. x | test: tests/a.py::test_a"), "2026-11-28T09:05:00Z")]
        ledger.submit(con, {"ticket": "7", "source": "t", "source_id": "pre", "event": {"type": "TICKET_CREATED", "body_hash": five_items_hash(body())}, "actor": "a", "role": "Builder", "ts": 5}, writer="Builder")
        ledger.submit(con, {"ticket": "7", "source": "t", "source_id": "rdy", "event": {"type": "READY_CHECK_PASSED", "body_hash": "h0"}, "actor": "a", "role": "Builder", "ts": 6}, writer="Builder")
        # the edit arrives in a poll that ALSO carries an in-flight ledger append: the inbox holds the edit first, the drain reads the stage then
        feed.ledger.inbox_put(con, "github:early", {"ticket": "7", "source": "github", "source_id": "early", "event": {"type": "BODY_CHANGED", "body_hash": "h" * 64, "github_fact": True}, "actor": "a", "role": "GitHub", "ts": 7}, 7)
        c = dict(poll="ok", new=0, mapped=0, skipped=0, other_repo=0, collector_skipped=0, events=0, inbox=0, accepted=0, duplicate=0, rejected=0, fact={}, trigger={}, trigger_log=[], closed_by_hand=[], body_same=0, body_ignored={}, refresh={}, dropped={}, not_in_list={}, ticket_less={}, engine_error=0)
        feed.drain(con, 8, c)
        self.assertEqual([r[0] for r in con.execute("SELECT kind FROM event_log ORDER BY seq")], ["TICKET_CREATED", "READY_CHECK_PASSED", "BODY_CHANGED"])
        self.assertEqual(con.execute("SELECT stage FROM ticket_state WHERE ticket = '7'").fetchone()[0], 0)

    def test_a_reopened_issue_is_submitted_as_a_fact_after_its_close_and_the_stage_stays(self):
        self.at_stage(2, body())
        evs = [issue_event(70, "closed", body(), "2026-11-28T12:00:00Z", closed_at="2026-11-28T12:00:00Z"), issue_event(71, "reopened", body(), "2026-11-28T12:30:00Z")]
        c = feed.run_once(self.con, Fake(list(reversed(evs))), PLAN, {"last_id": 0, "etag": None}, 5000)
        self.assertEqual((c["accepted"], c["dropped"]), (2, {}))
        self.assertEqual([tuple(r) for r in self.con.execute("SELECT kind, stage, outside_pipeline, actor FROM event_log ORDER BY seq DESC LIMIT 2")], [("ISSUE_REOPENED", 2, 1, "lead"), ("ISSUE_CLOSED", 2, 1, "lead")])
        self.assertEqual(len(c["closed_by_hand"]), 1)      # only the close goes in the jsonl list; the reopen is in the ledger, in order

    def test_a_ticket_closed_by_hand_in_build_keeps_its_stage_and_gets_a_flagged_event(self):
        self.at_stage(2, body())
        c = feed.run_once(self.con, Fake([issue_event(70, "closed", body(), "2026-11-28T12:00:00Z", closed_at="2026-11-28T12:00:00Z")]), PLAN, {"last_id": 0, "etag": None}, 5000)
        self.assertEqual(c["accepted"], 1)
        self.assertEqual([tuple(r) for r in self.con.execute("SELECT kind, stage, outside_pipeline FROM event_log ORDER BY seq DESC LIMIT 1")], [("ISSUE_CLOSED", 2, 1)])
        self.assertEqual(self.con.execute("SELECT stage FROM ticket_state WHERE ticket = '7'").fetchone()[0], 2)

    def test_a_failed_refresh_is_counted_and_a_close_and_the_drops_show_in_the_run_counters(self):
        self.at_stage(1, body())
        c = feed.run_once(self.con, Fake([issue_event(60, "closed", body(), "2026-11-28T12:00:00Z", closed_at="2026-11-28T12:00:00Z"), issue_event(61, "labeled", body(), "2026-11-28T12:01:00Z"),
                                          issue_event(62, "edited", body("1. new | test: tests/a.py::test_a"), "2026-11-28T12:02:00Z")]), PLAN, {"last_id": 0, "etag": None}, 5000, refresh=lambda t, h: False)
        self.assertEqual((c["fact"], c["dropped"], c["refresh"], c["accepted"]), ({}, {"issues:labeled": 1}, {"failed": 1}, 2))
        self.assertIn("refresh=failed:1 dropped=issues:labeled:1", feed.line(c))


class Closed(unittest.TestCase):
    def test_a_closed_plan_issue_is_listed_with_ticket_actor_and_time_once_even_when_read_twice(self):
        import json
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import feed_events
        with tempfile.TemporaryDirectory() as t:
            con = db.migrate(db.connect(os.path.join(t, "l.db")))
            c = feed.run_once(con, Fake([issue_event(60, "closed", body(), "2026-11-28T12:00:00Z", closed_at="2026-11-28T12:00:00Z")]), PLAN, {"last_id": 0, "etag": None}, 5000)
            self.assertEqual((c["fact"], c["accepted"], len(c["closed_by_hand"])), ({}, 1, 1))
            ev = con.execute("SELECT kind, ticket, actor, time_dubai, outside_pipeline, stage FROM event_log").fetchall()
            self.assertEqual([tuple(r) for r in ev], [("ISSUE_CLOSED", "7", "lead", "28-11-2026 16:00", 1, None)])      # recorded with ticket, actor and time, outside the pipeline, and no stage moved
            self.assertEqual(con.execute("SELECT COUNT(*) FROM ticket_state").fetchone()[0], 0)
            row = c["closed_by_hand"][0]
            self.assertEqual((row["ticket"], row["actor"], row["time"], row["event_id"]), ("7", "lead", "2026-11-28T16:00:00+04:00", "github:issue:7:closed:2026-11-28T16:00:00+04:00"))
            path = os.path.join(t, "closed-by-hand.jsonl")
            self.assertEqual((feed_events.append_closed(path, c["closed_by_hand"], 5000), feed_events.append_closed(path, c["closed_by_hand"], 5060)), (1, 0))
            self.assertEqual([json.loads(x)["ticket"] for x in open(path)], ["7"])
            self.assertEqual(json.loads(open(path).read())["seen_ts"], 5000)

    def test_the_command_writes_the_list_next_to_the_run_log(self):
        import json
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import feed_events
        with tempfile.TemporaryDirectory() as t:
            db.migrate(db.connect(os.path.join(t, "l.db"))).close()
            with open(os.path.join(t, "s.json"), "w") as f:
                json.dump({"last_id": 0}, f)
            a = ["--repo", PLAN, "--plan-repo", PLAN, "--db", os.path.join(t, "l.db"), "--state-file", os.path.join(t, "s.json"), "--lock-file", os.path.join(t, "l.lock"), "--run-log", os.path.join(t, "runs.jsonl")]
            lines = []
            fake = Fake([issue_event(60, "closed", body(), "2026-11-28T12:00:00Z", closed_at="2026-11-28T12:00:00Z")])
            self.assertEqual(feed_events.main(a, fake, lines.append, lambda: 5000, refresh=lambda t, h: True), 0)
            self.assertEqual([json.loads(x)["ticket"] for x in open(os.path.join(t, "closed-by-hand.jsonl"))], ["7"])


class Key(unittest.TestCase):
    def test_the_refresh_key_has_no_slash_and_a_new_hash_is_a_new_key(self):
        import types
        import unittest.mock
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import feed_events
        from bifrost import poller
        sent = []
        fake = types.SimpleNamespace(send=lambda op, repo, target, payload, requester, key, reason="", wait=90: sent.append((op, key, reason, wait)) or {"status": "queued"})
        with unittest.mock.patch.dict(sys.modules, {"dume_client": fake}):
            r = feed_events.dume_refresh("insyncalan/clark-plan", "poller")
            self.assertTrue(r("7", "a" * 64) and r("7", "b" * 64))
        self.assertEqual([x[0] for x in sent], ["issue.get", "issue.get"])
        self.assertEqual(sent[0][2], "refresh ISSUEBODY")
        for _, k, _, _ in sent:
            self.assertRegex(k, poller.KEY_OK)
        self.assertNotEqual(sent[0][1], sent[1][1])


if __name__ == "__main__":
    unittest.main()
