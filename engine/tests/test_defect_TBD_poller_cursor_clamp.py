"""Row TBD: the poller's saved cursor (state last_id) can never be above the real event ids. A cursor above the newest real id on page 1 can never be reached, so every real event looked "seen" and nothing was ever handed on again.
poll_once now clamps such a cursor to the newest real event id: status "unchanged", why names it, nothing handed on, state saved with the clamped id; the next newer event is handed on.
Fixtures of test_w9_4b_poller only (a fake events.list); no network, no live KV."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bifrost import poller  # noqa: E402
from test_w9_4b_poller import Fake, EVENTS, PLAN, ev  # noqa: E402


def run(events, state, **k):
    got = []
    fake = Fake(events, per_page=k.pop("per_page", 2))
    r = poller.poll_once(fake, PLAN, state, got.append, **k)
    return r, got, fake


class Clamp(unittest.TestCase):
    def test_a_cursor_above_the_newest_real_id_is_clamped_and_nothing_is_handed_on(self):      # AP1: last_id 5000000 vs newest 103: status unchanged, new 0, 0 handed on, last_id 103, etag saved, why names both ids
        state = {"etag": None, "last_id": 5000000}
        r, got, fake = run(EVENTS, state)
        self.assertEqual((r["status"], r["new"], got, state["last_id"], state["etag"]), ("unchanged", 0, [], 103, "e1"))
        self.assertEqual((r["old_id"], r["newest_id"], r["oldest_id"]), (5000000, 103, 102))
        self.assertIn("5000000", r["why"])
        self.assertIn("clamped to 103", r["why"])

    def test_after_the_clamp_the_next_newer_event_is_handed_on(self):      # AP2: the cursor is not stuck: event 104 arrives on the next poll, 1 handed on, last_id 104
        state = {"etag": None, "last_id": 5000000}
        run(EVENTS, state)
        newer = [ev(104, "IssuesEvent", {"action": "opened", "issue": {"number": 8, "html_url": "https://x/8", "created_at": "2026-11-28T09:00:00Z"}})] + EVENTS
        fake = Fake(newer, etag="e2")
        got = []
        r = poller.poll_once(fake, PLAN, state, got.append)
        self.assertEqual((r["status"], r["new"], len(got), state["last_id"]), ("ok", 1, 1, 104))

    def test_a_cursor_above_the_newest_id_on_a_long_list_reads_only_page_1(self):      # AP3: 4 pages of 2 events, cursor far above: 1 fetch (page 1), clamped to the newest id
        many = [ev(200 - i, "WatchEvent", {"action": "started"}) for i in range(8)]
        state = {"etag": None, "last_id": 10 ** 12}
        r, got, fake = run(many, state)
        self.assertEqual((r["status"], state["last_id"], [c[2] for c in fake.calls]), ("unchanged", 200, [1]))

    def test_clamp_also_holds_with_an_explicit_reset(self):      # AP4: reset=True with a cursor above every id: clamped, no exception, last_id the newest id
        state = {"etag": None, "last_id": 5000000}
        r, got, fake = run(EVENTS, state, reset=True)
        self.assertEqual((r["status"], state["last_id"], got), ("unchanged", 103, []))

    def test_a_cursor_at_or_below_the_newest_id_is_not_clamped(self):      # pin: cursor 103 (equal) reads unchanged without the clamp text; cursor 101 hands on 2 events and moves to 103
        for last, new, why_clamped in ((103, 0, False), (101, 2, False)):
            state = {"etag": None, "last_id": last}
            r, got, fake = run(EVENTS, state)
            self.assertEqual((r["new"], "clamped" in r["why"], state["last_id"]), (new, why_clamped, 103), last)

    def test_a_cursor_over_the_hard_limit_is_still_not_checked(self):      # pin: MAX_CURSOR is the older, separate refusal
        state = {"etag": None, "last_id": poller.MAX_CURSOR + 1}
        r, got, fake = run(EVENTS, state)
        self.assertEqual((r["status"], state["last_id"], fake.calls), ("not_checked", poller.MAX_CURSOR + 1, []))

    def test_an_empty_200_cannot_clamp_and_keeps_the_cursor(self):      # pin: no real id to compare with, so the cursor stays and the status is unchanged (as before)
        state = {"etag": None, "last_id": 5000000}
        r, got, fake = run([], state)
        self.assertEqual((r["status"], state["last_id"]), ("unchanged", 5000000))


if __name__ == "__main__":
    unittest.main()
