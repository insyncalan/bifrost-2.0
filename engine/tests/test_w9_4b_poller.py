"""W9-4b: the poller on a FAKE of the events.list contract. A recorded event stream goes in and the Collector's events are the expected ones; the same stream twice changes nothing; a 304, a failed read and a gap are told apart."""
import os
import sys
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import poller  # noqa: E402
from bifrost.collector import Collector  # noqa: E402

PLAN = "org/plan"
H = "%040x" % 7


def ev(i, kind, payload, who="lead", repo=PLAN, at="2026-11-28T08:00:00Z"):
    return {"id": str(i), "type": kind, "created_at": at, "actor": {"login": who}, "repo": {"name": repo}, "payload": payload}


EVENTS = [
    ev(103, "ReleaseEvent", {"action": "published", "release": {"id": 9, "tag_name": "v1", "target_commitish": H, "published_at": "2026-11-28T13:00:00Z"}}, who="github-actions[bot]"),
    ev(102, "PullRequestEvent", {"action": "closed", "pull_request": {"number": 11, "title": "row 7", "user": {"login": "insyncalan"}, "head": {"sha": H, "ref": "row-7"}, "merged": True, "merged_by": {"login": "mergify[bot]"},
                                                                    "merge_commit_sha": "%040x" % 8, "merged_at": "2026-11-28T10:00:00Z", "updated_at": "2026-11-28T10:00:00Z"}}, who="mergify[bot]"),
    ev(101, "IssuesEvent", {"action": "opened", "issue": {"number": 7, "html_url": "https://x/7", "created_at": "2026-11-28T08:00:00Z"}}),
    ev(100, "WatchEvent", {"action": "started"}),
]


class Fake:
    """events.list: pages of newest-first events; an etag that changes when the list does."""
    def __init__(self, events, per_page=2, etag="e1"):
        self.events, self.per, self.etag, self.calls, self.fail = events, per_page, etag, [], False

    def __call__(self, repo, etag, page):
        self.calls.append((repo, etag, page))
        if self.fail:
            return None
        if etag == self.etag:
            return {"status": 304, "etag": etag, "poll_interval": 60, "items": [], "next_page": None}
        chunk = self.events[(page - 1) * self.per: page * self.per]
        return {"status": 200, "etag": self.etag, "poll_interval": 60, "items": chunk, "next_page": page + 1 if page * self.per < len(self.events) else None}


class Poller(unittest.TestCase):
    def run_poll(self, fake, state, col):
        return poller.poll_once(fake, PLAN, state, col.ingest, prime=False)

    def test_a_recorded_stream_gives_the_expected_events_oldest_first_and_unmapped_types_are_listed(self):
        col, state, fake = Collector(plan_repo=PLAN), {}, Fake(EVENTS)
        out = []
        col.emit = out.append
        r = self.run_poll(fake, state, col)
        self.assertEqual((r["status"], r["new"], r["mapped"], r["skipped"]), ("ok", 4, 3, [("WatchEvent", "100")]))
        self.assertEqual([(e["name"], e["ticket"], e["actor"]) for e in out],
                         [("TICKET_CREATED", "7", "lead"), ("MERGED", "7", "mergify[bot]"), ("RELEASE_PUBLISHED", None, "github-actions[bot]")])
        self.assertEqual(fake.calls, [(PLAN, None, 1), (PLAN, None, 2)])      # both pages were read
        self.assertEqual(state, {"etag": "e1", "last_id": 103})

    def test_the_same_stream_twice_changes_nothing_and_a_304_is_unchanged(self):
        col, state, fake = Collector(plan_repo=PLAN), {}, Fake(EVENTS)
        out = []
        col.emit = out.append
        self.run_poll(fake, state, col)
        r = self.run_poll(fake, state, col)      # same etag: the read says 304
        self.assertEqual((r["status"], r["new"], len(out)), ("unchanged", 0, 3))
        state["etag"] = None      # a lost etag: the list is read again, nothing is new
        r = self.run_poll(fake, state, col)
        self.assertEqual((r["status"], r["new"], len(out)), ("ok", 0, 3))
        fake.events = [ev(104, "IssuesEvent", {"action": "opened", "issue": {"number": 8, "html_url": "https://x/8", "created_at": "2026-11-28T14:00:00Z"}})] + EVENTS
        fake.etag = "e2"
        r = self.run_poll(fake, state, col)
        self.assertEqual((r["status"], r["new"], r["mapped"], len(out), state), ("ok", 1, 1, 4, {"etag": "e2", "last_id": 104}))
        self.assertEqual(len(fake.calls), 5)      # the last poll stopped at page 1: it already held id 103

    def test_a_failed_read_is_not_checked_and_the_state_does_not_move(self):
        col, state, fake = Collector(plan_repo=PLAN), {"etag": "e0", "last_id": 50}, Fake(EVENTS)
        fake.fail = True
        r = self.run_poll(fake, state, col)
        self.assertEqual((r["status"], state), ("not_checked", {"etag": "e0", "last_id": 50}))
        for bad in ({"status": 500}, {"status": 200, "items": [{"id": "x"}]}, {"status": 200, "items": "no"}):
            r = poller.poll_once(lambda *a, b=bad: b, PLAN, state, col.ingest)
            self.assertEqual((r["status"], state), ("not_checked", {"etag": "e0", "last_id": 50}))

    def test_pages_that_do_not_reach_the_last_event_seen_are_a_gap_and_the_items_are_still_handed_on(self):
        col, state, fake = Collector(plan_repo=PLAN), {"etag": None, "last_id": 5}, Fake(EVENTS, per_page=2)
        r = poller.poll_once(fake, PLAN, state, col.ingest, max_pages=1)
        self.assertEqual((r["status"], r["new"], state["last_id"]), ("gap", 0, 5))      # row 2237: a named stop, not moved

    def test_a_malformed_mapped_event_is_listed_by_the_collector_not_raised(self):
        col, state = Collector(plan_repo=PLAN), {}
        bad = [ev(200, "PullRequestEvent", {"action": "closed", "pull_request": {"number": 1}})]      # no head, no merge fields
        r = self.run_poll(Fake(bad), state, col)
        self.assertEqual((r["status"], r["mapped"], len(col.skipped)), ("ok", 1, 1))

    def test_the_command_prints_the_events_saves_the_state_only_when_not_dry_and_exits_by_status(self):
        import json
        import tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
        import poll_events
        with tempfile.TemporaryDirectory() as t:
            st, lines, fake = os.path.join(t, "s.json"), [], Fake(EVENTS)
            self.assertEqual(poll_events.main(["--repo", PLAN, "--plan-repo", PLAN, "--state-file", st, "--since", "0", "--dry-run"], fake, lines.append), 0)
            self.assertFalse(os.path.exists(st))      # dry run: no state saved
            self.assertEqual(poll_events.main(["--repo", PLAN, "--plan-repo", PLAN, "--state-file", st, "--since", "0"], fake, lines.append), 0)
            self.assertEqual(json.load(open(st)), {"etag": "e1", "last_id": 103})
            self.assertEqual([json.loads(x)["name"] for x in lines if x.startswith("{")], ["TICKET_CREATED", "MERGED", "RELEASE_PUBLISHED"] * 2)
            self.assertTrue(lines[-1].startswith("poll ok new=4 mapped=3 skipped=1"))
            fake.fail = True
            self.assertEqual(poll_events.main(["--repo", PLAN, "--plan-repo", PLAN, "--state-file", st, "--dry-run"], fake, lines.append), 2)
            self.assertIn("poll not_checked", lines[-1])

    def test_a_first_poll_only_primes_and_an_empty_200_or_an_ended_list_is_not_a_gap(self):
        col, state, fake = Collector(plan_repo=PLAN), {}, Fake(EVENTS)
        out = []
        col.emit = out.append
        r = poller.poll_once(fake, PLAN, state, col.ingest)
        self.assertEqual((r["status"], r["new"], out, state), ("primed", 0, [], {"etag": "e1", "last_id": 103, "seen": [100, 101, 102, 103]}))
        r = poller.poll_once(lambda *a: {"status": 200, "etag": "e2", "items": [], "next_page": None}, PLAN, state, col.ingest)
        self.assertEqual((r["status"], state["last_id"]), ("unchanged", 103))
        r = poller.poll_once(Fake([ev(300, "IssuesEvent", {"action": "opened", "issue": {"number": 9, "html_url": "x", "created_at": "2026-11-28T14:00:00Z"}})], etag="e3"), PLAN, state, col.ingest)
        self.assertEqual((r["status"], r["new"]), ("ok", 1))      # the list ended without id 103: all that exists was read

    def test_a_non_ascii_digit_id_is_not_checked_and_an_event_of_another_repo_is_counted_not_handed_on(self):
        col, state = Collector(plan_repo=PLAN), {"etag": None, "last_id": 1}
        r = poller.poll_once(lambda *a: {"status": 200, "etag": "x", "items": [dict(EVENTS[0], id="\u00b2")], "next_page": None}, PLAN, state, col.ingest)
        self.assertEqual((r["status"], state["last_id"]), ("not_checked", 1))
        out = []
        col.emit = out.append
        r = poller.poll_once(Fake([ev(400, "IssuesEvent", {"action": "opened", "issue": {"number": 5, "html_url": "x", "created_at": "2026-11-28T14:00:00Z"}}, repo="org/other")], etag="e9"), PLAN, state, col.ingest)
        self.assertEqual((r["status"], r["new"], r["mapped"], r["other_repo"], out), ("ok", 1, 0, 1, []))

    def test_a_merge_event_without_merged_by_or_merge_commit_sha_gives_no_merged_event(self):
        col, state, out = Collector(plan_repo=PLAN), {}, []
        col.emit = out.append
        pr = {"number": 11, "title": "row 7", "head": {"sha": H, "ref": "row-7-x"}, "merged": True, "merged_at": "2026-11-28T10:00:00Z", "updated_at": "2026-11-28T10:00:00Z"}
        r = poller.poll_once(Fake([ev(500, "PullRequestEvent", {"action": "closed", "pull_request": pr}, who="mergify[bot]")]), PLAN, state, col.ingest, prime=False)
        self.assertEqual((r["mapped"], out, len(col.skipped)), (1, [], 1))      # the merge is LOST from the feed, listed in the Collector's skipped (the daily drift check shows it)

    def test_the_command_prints_the_events_first_and_saves_after_so_a_crash_between_repeats_never_loses(self):
        import json
        import tempfile
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
        import poll_events
        with tempfile.TemporaryDirectory() as t:
            st, seen = os.path.join(t, "s.json"), []
            self.assertEqual(poll_events.main(["--repo", PLAN, "--plan-repo", PLAN, "--state-file", st], Fake(EVENTS), lambda line: None), 0)      # a first run primes
            self.assertEqual(json.load(open(st))["last_id"], 103)
            fake = Fake([ev(104, "IssuesEvent", {"action": "opened", "issue": {"number": 8, "html_url": "x", "created_at": "2026-11-28T14:00:00Z"}})] + EVENTS, etag="e2")

            def crash(line):
                raise RuntimeError("killed after the event was printed, before the save")
            with self.assertRaises(RuntimeError):
                poll_events.main(["--repo", PLAN, "--plan-repo", PLAN, "--state-file", st], fake, crash)
            self.assertEqual(json.load(open(st))["last_id"], 103)      # not saved: the event is read again, not lost
            lines = []
            self.assertEqual(poll_events.main(["--repo", PLAN, "--plan-repo", PLAN, "--state-file", st], fake, lines.append), 0)
            self.assertEqual([json.loads(x)["name"] for x in lines if x.startswith("{")], ["TICKET_CREATED"])
            self.assertEqual(json.load(open(st))["last_id"], 104)
            self.assertFalse(os.path.exists(st + ".tmp"))

    def test_a_dume_key_with_a_repo_slash_and_a_weak_etag_is_valid_and_stable(self):
        k = poller.dume_key("poll", "insyncalan/clark-plan", 'W/"abc/def"', 1)
        self.assertRegex(k + ":1764300000", poller.KEY_OK)
        self.assertEqual(k, poller.dume_key("poll", "insyncalan/clark-plan", 'W/"abc/def"', 1))
        self.assertNotEqual(k, poller.dume_key("poll", "insyncalan/clark-plan", 'W/"abc/def"', 2))
        self.assertNotRegex("poll:insyncalan/clark-plan:W/\"x\":1", poller.KEY_OK)      # what the first real run sent

    def test_the_command_sends_a_valid_key_for_a_weak_etag(self):
        import types
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools"))
        import poll_events
        sent = []
        fake = types.SimpleNamespace(send=lambda op, repo, target, payload, requester, key, *a, **k: sent.append(key) or {"status": "done", "detail": {"status": 304, "etag": "x", "items": []}},
                                     ok=lambda r: True)
        with unittest.mock.patch.dict(sys.modules, {"dume_client": fake}):
            poll_events.dume_fetch("poller")("insyncalan/clark-plan", 'W/"a/b"', 1)
        self.assertRegex(sent[0], poller.KEY_OK)

    def test_a_full_window_that_holds_the_saved_last_id_stays_ok(self):      # R4 row 2237 (Romanoff 12:49): the one new test next to the edited line
        events = [ev(1000 - n, "WatchEvent", {}) for n in range(300)]
        fake = Fake(events, per_page=30)
        r = poller.poll_once(fake, PLAN, {"last_id": 800}, Collector(plan_repo=PLAN).ingest)
        self.assertEqual((len(fake.calls), r["status"], r["new"]), (7, "ok", 200))      # ids 1000..801 are new, 800 is inside the window (reached on page 7: the read stops there): nothing lost

    def test_ten_pages_of_thirty_are_read_and_an_eleventh_is_not(self):
        events = [ev(1000 - n, "WatchEvent", {}) for n in range(300)]
        fake = Fake(events, per_page=30)
        r = poller.poll_once(fake, PLAN, {"last_id": 1}, Collector(plan_repo=PLAN).ingest)
        self.assertEqual((len(fake.calls), r["status"], r["new"]), (10, "gap", 0))      # R4 row 2237 (Romanoff 12:49): a FULL 300 window with no next page whose ids never reach the saved last_id 1 may have lost older events: a gap, nothing handed on (was ok, 300)
        fake = Fake(events + [ev(5000 - n, "WatchEvent", {}) for n in range(30)], per_page=30)
        r = poller.poll_once(fake, PLAN, {"last_id": 1}, Collector(plan_repo=PLAN).ingest)
        self.assertEqual((len(fake.calls), r["status"]), (10, "gap"))      # more pages exist than the limit: a gap, said so


if __name__ == "__main__":
    unittest.main()
