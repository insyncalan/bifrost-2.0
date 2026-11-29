"""Poller: a 413 ('page too large for one reply') makes the poller ask the SAME events again at per_page 10, 5, 1 (restart page (N-1)*old/new+1), never skipping an event."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from bifrost import poller  # noqa: E402

PLAN = "org/plan"


def ev(i):
    return {"id": str(i), "type": "IssuesEvent", "created_at": "2026-11-28T08:00:00Z", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "opened", "issue": {"number": 1}}}


class Fake:
    """Newest-first events; page numbers count at the asked per_page (30 when per_page is not sent). Sizes in `too_big` answer 413."""
    def __init__(self, n, too_big=(), only_page=None, overlap=0):
        self.events, self.too_big, self.only_page, self.overlap, self.calls, self.etags = [ev(i) for i in range(n, 0, -1)], set(too_big), only_page, overlap, [], []

    def __call__(self, repo, etag, page, per_page=None):
        p = per_page or 30
        self.calls.append((page, per_page))
        self.etags.append(etag)
        if p in self.too_big and (self.only_page is None or page == self.only_page or per_page):
            return {"status": 413, "text": "page too large for one reply (over 600000 bytes)"}
        lo = max(0, (page - 1) * p - (self.overlap if per_page else 0))
        chunk = self.events[lo: page * p]
        return {"status": 200, "etag": "e1", "poll_interval": 60, "items": chunk, "per_page": p, "next_page": page + 1 if page * p < len(self.events) else None}


def run(fake, state=None, **kw):
    got = []
    st = {} if state is None else state
    r = poller.poll_once(fake, PLAN, st, lambda item: got.append(item["delivery"]), prime=False, **kw)
    return r, got, st


class Poller413(unittest.TestCase):
    def test_413_at_30_and_10_ok_at_5_every_event_once_in_order(self):
        fake = Fake(60, too_big=(30, 10))
        r, got, st = run(fake)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(got, [str(i) for i in range(1, 61)])
        self.assertEqual(fake.calls[:3], [(1, None), (1, 10), (1, 5)])
        self.assertEqual(fake.calls[3:6], [(2, 5), (3, 5), (4, 5)])      # keeps stepping at 5, never back to 30
        self.assertEqual(len(fake.calls), 3 + 11)
        self.assertEqual(st["last_id"], 60)

    def test_413_at_30_only_ok_at_10(self):
        fake = Fake(25, too_big=(30,))
        r, got, st = run(fake)
        self.assertEqual(got, [str(i) for i in range(1, 26)])
        self.assertEqual(fake.calls, [(1, None), (1, 10), (2, 10), (3, 10)])

    def test_413_at_every_size_is_not_checked_nothing_ingested_state_unchanged(self):
        fake = Fake(60, too_big=(30, 10, 5, 1))
        st = {"etag": "old", "last_id": 3}
        r, got, st = run(fake, st)
        self.assertEqual(r["status"], "not_checked")
        self.assertIn("page too large at per_page 1", r["why"])
        self.assertEqual(got, [])
        self.assertEqual(st, {"etag": "old", "last_id": 3})
        self.assertEqual(fake.calls, [(1, None), (1, 10), (1, 5), (1, 1)])

    def test_413_on_page_3_restarts_only_that_page_at_the_smaller_size(self):
        fake = Fake(100, too_big=(30,), only_page=3)
        r, got, st = run(fake)
        self.assertEqual(got, [str(i) for i in range(1, 101)])
        self.assertEqual(fake.calls[:5], [(1, None), (2, None), (3, None), (7, 10), (8, 10)])      # 3 -> (3-1)*30/10+1 = 7
        self.assertEqual(fake.calls[-1], (10, 10))

    def test_413_at_10_on_page_2_restarts_at_5_on_page_3(self):
        class F(Fake):
            def __call__(self, repo, etag, page, per_page=None):
                if per_page == 10 and page == 2:
                    self.calls.append((page, per_page))
                    return {"status": 413}
                return Fake.__call__(self, repo, etag, page, per_page)
        fake = F(60, too_big=(30,))
        r, got, st = run(fake)
        self.assertEqual(got, [str(i) for i in range(1, 61)])
        self.assertEqual(fake.calls[:5], [(1, None), (1, 10), (2, 10), (3, 5), (4, 5)])      # (2-1)*10/5+1 = 3

    def test_duplicates_across_the_size_change_are_ingested_once(self):
        fake = Fake(60, too_big=(30,), overlap=4)
        r, got, st = run(fake)
        self.assertEqual(got, [str(i) for i in range(1, 61)])
        self.assertEqual(len(got), len(set(got)))

    def test_etag_is_sent_on_page_1_only_also_on_the_retry(self):
        fake = Fake(60, too_big=(30,))
        run(fake, {"etag": "old"})
        self.assertEqual(fake.etags[:3], ["old", "old", None])

    def test_no_413_the_calls_are_the_same_as_before(self):
        fake = Fake(70)
        r, got, st = run(fake)
        self.assertEqual(fake.calls, [(1, None), (2, None), (3, None)])
        self.assertEqual(got, [str(i) for i in range(1, 71)])

    def test_early_stop_still_works_after_a_413(self):
        fake = Fake(60, too_big=(30,))
        r, got, st = run(fake, {"last_id": 57})
        self.assertEqual(got, ["58", "59", "60"])      # newest-first: ids 60..51 read at page 1 (10), 57 reached
        self.assertEqual(fake.calls, [(1, None), (1, 10)])

    def test_events_window_is_not_smaller_at_a_smaller_size(self):
        fake = Fake(1000, too_big=(30,))
        r, got, st = run(fake)
        self.assertEqual(len(got), 300)      # MAX_PAGES x 30 events, now 30 pages of 10
        self.assertEqual(fake.calls[-1], (30, 10))


if __name__ == "__main__":
    unittest.main()
