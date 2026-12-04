"""W9-4e: the event feed (poller -> Collector -> envelope -> inbox -> ledger) on a fake events.list. A recorded stream gives the expected ledger; the same stream twice changes nothing; a crash between any two steps
changes nothing in the end; the counters name what was not sent; one run at a time."""
import contextlib
import fcntl
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import db, feed, ledger  # noqa: E402
from bifrost.decide import EngineError  # noqa: E402
import feed_events  # noqa: E402

PLAN = "org/plan"
H, M = "%040x" % 7, "%040x" % 8
S0 = {"last_id": 0, "etag": None}      # a state that has been primed at the start: every event is new


def ev(i, kind, payload, who="lead", at="2026-11-28T08:00:00Z"):
    return {"id": str(i), "type": kind, "created_at": at, "actor": {"login": who}, "repo": {"name": PLAN}, "payload": payload}


def pr(**more):
    return dict(number=11, title="row 7", head={"sha": H, "ref": "row-7"}, user={"login": "insyncalan"}, html_url="https://x/pull/11", updated_at="2026-11-28T09:00:00Z", **more)


EVENTS = [      # newest first, as the Events API gives them
    ev(105, "PushEvent", {"ref": "refs/tags/v1", "before": "0" * 40, "head": H}, who="human"),
    ev(104, "PullRequestEvent", {"action": "closed", "pull_request": pr(merged=True, merged_by={"login": "mergify[bot]"}, merge_commit_sha=M, merged_at="2026-11-28T10:00:00Z")}, who="mergify[bot]"),
    ev(103, "PushEvent", {"ref": "refs/heads/row-7", "before": "1" * 40, "head": H}, who="insyncalan"),
    ev(102, "PullRequestEvent", {"action": "ready_for_review", "pull_request": pr()}, who="builder"),
    ev(101, "IssuesEvent", {"action": "opened", "issue": {"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z"}}),
]


class Fake:
    def __init__(self, events, etag="e1"):
        self.events, self.etag, self.calls = events, etag, 0

    def __call__(self, repo, etag, page):
        self.calls += 1
        if etag == self.etag:
            return {"status": 304, "etag": etag, "poll_interval": 60, "items": [], "next_page": None}
        return {"status": 200, "etag": self.etag, "poll_interval": 60, "items": self.events if page == 1 else [], "next_page": None}


class Feed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.t = self.tmp.name

    def con(self, name="l.db"):
        return db.migrate(db.connect(os.path.join(self.t, name)))

    @staticmethod
    def dump(con):
        return ([tuple(r) for r in con.execute("SELECT ticket, seq, event_id, kind, stage, role, actor, outside_pipeline FROM event_log ORDER BY id")],
                [tuple(r) for r in con.execute("SELECT ticket, seq, stage, state FROM ticket_state ORDER BY ticket")])

    def clean(self):
        con = self.con("baseline.db")
        c = feed.run_once(con, Fake(EVENTS), PLAN, dict(S0), 5000)
        return con, c

    def test_a_recorded_stream_gives_the_expected_ledger_and_counters(self):
        con, c = self.clean()
        events, states = self.dump(con)
        self.assertEqual([(e[2], e[3], e[5], e[7]) for e in events],
                         [("github:issue:7:opened", "TICKET_CREATED", "GitHub", 0), ("github:push:refs/heads/row-7:%s" % H, "HEAD_CHANGED", "GitHub", 1),
                          ("github:pr:11:merged:%s" % M, "MERGED", "Mergify", 1)])      # a hand-less merge at stage 0 has no row: recorded and flagged, not refused
        self.assertEqual([(s[0], s[2]) for s in states], [("7", 0)])
        self.assertEqual((c["poll"], c["new"], c["mapped"], c["events"], c["inbox"], c["accepted"], c["duplicate"], c["rejected"], c["engine_error"]), ("ok", 5, 5, 5, 3, 3, 0, 0, 0))
        self.assertEqual((c["fact"], c["trigger"], c["not_in_list"], c["ticket_less"]), ({"TAG_CREATED": 1}, {"READY_FOR_QA": 1}, {}, {}))

    def test_the_same_stream_twice_changes_nothing(self):
        con, _ = self.clean()
        before = self.dump(con)
        state = dict(S0)
        c = feed.run_once(con, Fake(EVENTS), PLAN, state, 6000)      # the state was lost: everything is read again
        self.assertEqual((self.dump(con), c["inbox"], c["accepted"], c["rejected"]), (before, 0, 0, 0))
        c = feed.run_once(con, Fake(EVENTS), PLAN, state, 7000)      # now the etag matches: 304
        self.assertEqual((c["poll"], c["new"], self.dump(con)), ("unchanged", 0, before))

    def test_a_crash_after_the_inbox_and_before_the_state_is_saved_changes_nothing_in_the_end(self):
        want = self.dump(self.clean()[0])
        con, saved = self.con(), []

        def boom(s):
            raise RuntimeError("killed before the state was saved")
        with self.assertRaises(RuntimeError):
            feed.run_once(con, Fake(EVENTS), PLAN, dict(S0), 5000, boom)
        self.assertEqual((self.dump(con)[0], con.execute("SELECT COUNT(*) FROM inbox WHERE status = 'pending'").fetchone()[0]), ([], 3))      # nothing in the ledger yet, the envelopes wait
        feed.run_once(con, Fake(EVENTS), PLAN, dict(S0), 5001, saved.append)      # no state was saved: the same events are read again
        self.assertEqual(self.dump(con), want)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0], 3)      # no second copy of any envelope

    def test_a_crash_in_the_middle_of_the_ledger_append_resumes_where_it_stopped_and_an_engine_failure_waits(self):
        want = self.dump(self.clean()[0])
        con, real, n = self.con(), ledger.submit, {"n": 0}

        def flaky(*a, **k):
            n["n"] += 1
            if n["n"] == 2:
                raise RuntimeError("killed in the append")
            return real(*a, **k)
        state = dict(S0)
        with mock.patch.object(ledger, "submit", flaky), self.assertRaises(RuntimeError):
            feed.run_once(con, Fake(EVENTS), PLAN, state, 5000, lambda s: None)
        self.assertEqual(len(self.dump(con)[0]), 1)      # the first envelope was appended whole, the second is not half written
        c = feed.run_once(con, Fake(EVENTS), PLAN, dict(state, etag=None), 5001)      # the next run drains the rest
        self.assertEqual((self.dump(con), c["accepted"]), (want, 2))
        con2 = self.con("e.db")
        with mock.patch.object(ledger, "submit", side_effect=EngineError("node missing")):
            c = feed.run_once(con2, Fake(EVENTS), PLAN, dict(S0), 5000)
        self.assertEqual((c["engine_error"], c["accepted"], con2.execute("SELECT COUNT(*) FROM inbox WHERE status = 'pending'").fetchone()[0]), (1, 0, 3))
        feed.run_once(con2, Fake(EVENTS), PLAN, dict(S0), 5001)
        self.assertEqual(self.dump(con2), want)

    def test_a_name_the_list_gains_is_picked_up_without_a_code_change(self):
        con = self.con()
        with mock.patch.object(feed, "LIST", feed.LIST | {"READY_FOR_QA"}), mock.patch.object(feed, "TRIGGERS", frozenset()):
            c = feed.run_once(con, Fake(EVENTS), PLAN, dict(S0), 5000)
        self.assertEqual((c["trigger"], c["inbox"], c["accepted"]), ({}, 4, 4))
        self.assertIn("READY_FOR_QA", [e[3] for e in self.dump(con)[0]])

    def test_a_trigger_is_counted_and_logged_with_its_head_actor_and_time_and_never_submitted_or_rejected(self):
        con = self.con()
        extra = ev(106, "PullRequestEvent", {"action": "labeled", "pull_request": pr()})
        c = feed.run_once(con, Fake(EVENTS), PLAN, dict(S0), 5000)
        self.assertEqual(c["trigger"], {"READY_FOR_QA": 1})
        self.assertEqual([(t["name"], t["ticket"], t["head_sha"], t["actor"]) for t in c["trigger_log"]], [("READY_FOR_QA", "7", H, "builder")])
        self.assertTrue(c["trigger_log"][0]["time"])
        self.assertEqual((con.execute("SELECT COUNT(*) FROM rejected").fetchone()[0], con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'READY_FOR_QA'").fetchone()[0]), (0, 0))
        with mock.patch.object(feed, "TRIGGERS", frozenset(("PICKUP_REQUESTED",))), mock.patch.object(feed, "Collector") as K:
            K.return_value.pr_row, K.return_value.skipped = {}, []
            K.return_value.ingest.return_value = [{"name": "PICKUP_REQUESTED", "ticket": "9", "head_sha": H, "actor": "lead", "time": "2026-11-28T09:00:00+04:00", "source": "github", "source_id": "x"}]
            c = feed.run_once(self.con("p.db"), Fake([extra]), PLAN, dict(S0), 5000)
        self.assertEqual((c["trigger"], c["inbox"], c["accepted"], c["rejected"]), ({"PICKUP_REQUESTED": 1}, 0, 0, 0))

    @staticmethod
    def put_state(path, state):
        with open(path, "w") as f:
            json.dump(state, f)

    def test_a_first_run_only_primes_and_replays_no_history(self):
        con, saved = self.con(), []
        c = feed.run_once(con, Fake(EVENTS), PLAN, {}, 5000, saved.append)
        self.assertEqual((c["poll"], c["new"], c["inbox"], c["accepted"], self.dump(con)[0]), ("primed", 0, 0, 0, []))
        self.assertEqual(saved[-1]["last_id"], 105)

    def test_the_command_takes_the_paths_as_arguments_appends_one_run_line_and_runs_one_at_a_time(self):
        db_path = os.path.join(self.t, "c.db")
        self.con("c.db").close()
        a = ["--repo", PLAN, "--plan-repo", PLAN, "--db", db_path, "--state-file", os.path.join(self.t, "s.json"), "--lock-file", os.path.join(self.t, "l.lock"), "--run-log", os.path.join(self.t, "runs.jsonl")]
        lines = []
        self.put_state(a[7], S0)
        self.assertEqual(feed_events.main(a, Fake(EVENTS), lines.append, lambda: 5000), 0)
        self.assertTrue(lines[-1].startswith("feed poll=ok new=5 mapped=5 other_repo=0 events=5 inbox=3 accepted=3 duplicate=0 rejected=0 fact=TAG_CREATED:1 trigger=READY_FOR_QA:1 not_in_list=none ticket_less=none body_same=0 body_ignored=none refresh=none dropped=none engine_error=0"), lines[-1])
        run = json.loads(open(a[-1]).read().splitlines()[-1])
        self.assertEqual((run["ts"], run["accepted"], run["fact"], run["trigger"]), (5000, 3, {"TAG_CREATED": 1}, {"READY_FOR_QA": 1}))
        self.assertEqual(feed_events.main(a, Fake(EVENTS), lines.append, lambda: 5060), 0)      # the saved etag: 304
        self.assertTrue(lines[-1].startswith("feed poll=unchanged new=0"))
        self.assertEqual(len(open(a[-1]).read().splitlines()), 2)
        with open(os.path.join(self.t, "l.lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with contextlib.redirect_stdout(open(os.devnull, "w")):
                self.assertEqual(feed_events.main(a, Fake(EVENTS), lines.append), 0)
            self.assertEqual(lines[-1], "feed skipped: another run holds the lock")
        self.assertEqual(len(open(a[-1]).read().splitlines()), 2)      # a skipped run writes no run line
        self.assertEqual(feed_events.main(a[:5] + [os.path.join(self.t, "none.db")] + a[6:], Fake(EVENTS), lines.append), 2)      # no ledger file: not checked


if __name__ == "__main__":
    unittest.main()
