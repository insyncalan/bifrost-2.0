"""Defect (17-12): the code feed cursor was the max event id seen. GitHub event ids are NOT monotonic across event types, so one outlier PushEvent id lifted last_id above every real event and the READY_FOR_QA event of a real PR was never handed on. A state with a "seen" list takes every event of the window whose id is not in it; an outlier id cannot hide a real event. No network."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from bifrost import poller  # noqa: E402
from test_w9_4b_poller import Fake, ev, PLAN  # noqa: E402

OUTLIER, REAL = 30449183913, 23858799554


def push(i):
    return ev(i, "PushEvent", {"ref": "refs/heads/main", "before": "a" * 40, "head": "b" * 40})


def run(events, state, **k):
    got = []
    r = poller.poll_once(Fake(events, per_page=2), PLAN, state, got.append, **k)
    return r, got


class SeenSet(unittest.TestCase):
    def test_an_outlier_id_first_then_lower_real_ids_are_all_handed_on(self):
        state = {"etag": None, "seen": []}
        r, got = run([push(23858799560), push(OUTLIER), push(REAL), push(23858799000)], state)
        self.assertEqual((r["status"], r["new"], r["mapped"]), ("ok", 4, 4))
        self.assertEqual([g["delivery"] for g in got], ["23858799000", str(REAL), str(OUTLIER), "23858799560"])      # oldest first = the list reversed
        self.assertEqual(sorted(state["seen"]), sorted([23858799560, OUTLIER, REAL, 23858799000]))

    def test_the_outlier_in_seen_does_not_hide_a_later_lower_id(self):
        state = {"etag": None, "seen": []}
        run([push(OUTLIER), push(23858799000)], state)
        state["etag"] = None      # the list changed, so GitHub's etag changed
        r, got = run([push(REAL), push(OUTLIER), push(23858799000)], state)      # a new real event with an id far below the outlier
        self.assertEqual((r["new"], [g["delivery"] for g in got]), (1, [str(REAL)]))

    def test_a_second_poll_of_the_same_window_hands_nothing_on(self):
        state = {"etag": None, "seen": []}
        events = [push(OUTLIER), push(REAL), push(23858799000)]
        run(events, state)
        state["etag"] = None      # read the pages again, not a 304
        r, got = run(events, state)
        self.assertEqual((r["new"], got), (0, []))

    def test_the_seen_list_is_capped_at_the_newest_2000(self):
        state = {"etag": None, "seen": list(range(1, 2001))}
        run([push(5000), push(5001)], state)
        self.assertEqual((len(state["seen"]), state["seen"][-2:], state["seen"][0]), (2000, [5001, 5000], 3))

    def test_a_bad_seen_list_is_not_checked_and_nothing_is_handed_on(self):
        state = {"etag": None, "seen": ["x"]}
        r, got = run([push(5000)], state)
        self.assertEqual((r["status"], got), ("not_checked", []))

    def test_a_primed_new_state_starts_in_seen_mode(self):
        state = {}
        r, got = run([push(OUTLIER), push(REAL)], state)
        self.assertEqual((r["status"], got, sorted(state["seen"])), ("primed", [], [REAL, OUTLIER]))

    def test_a_full_window_never_fully_seen_is_a_named_gap(self):
        events = [push(1000 + n) for n in range(300)]
        state = {"etag": None, "seen": [1]}
        r, got = run(events, state, max_pages=10)
        self.assertEqual((r["status"], got), ("gap", []))

    def test_the_reset_logs_the_old_cursor_not_the_new_one(self):      # Hawkeye probe: old 777, newest 1299
        events = [push(1299 - n) for n in range(300)]
        state = {"etag": None, "seen": [1], "last_id": 777}
        r, got = run(events, state, max_pages=10, reset=True)
        self.assertEqual((r["status"], r["old_id"], r["newest_id"], state["last_id"]), ("reset", 777, 1299, 1299))
        r2, _ = run(events, {"etag": None, "seen": [1], "last_id": 777}, max_pages=10)
        self.assertEqual((r2["status"], r2["old_id"]), ("gap", 777))


if __name__ == "__main__":
    unittest.main()
