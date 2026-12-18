"""Row 2389 (Bifrost Defect): a PR dequeued by Mergify on failed checks gets a fix order. tools/merge_failed_run.py polls BOTH repos (insyncalan/clark and insyncalan/bifrost-2.0),
tools/merge_failed_tick.py sends one order per head sha to the row's owner and to Jarvis, an unreadable repo is NOT CHECKED, and the orders write nothing (the existing 4 -> 4R move is unchanged).
The poll, the tick's KV and the sender are handed in; no process, network, KV, crontab or clock is real."""
import datetime
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from tests.test_g11_merge_failed_tick import HEAD, NOW, ev, kvl, row4  # noqa: E402
import merge_failed_tick as mft  # noqa: E402

CLARK = "insyncalan/clark"
BIFROST = "insyncalan/bifrost-2.0"
STAMP = datetime.datetime(2026, 12, 18, 11, 20, tzinfo=datetime.timezone(datetime.timedelta(hours=4)))
HEAD2 = "d" * 40


def tool():
    import merge_failed_run
    return merge_failed_run


class Polls:
    """A fake poll by repo: {repo: (events, rc)}; it prints the events and the `poll` line like tools/poll_events.py and records the repos asked."""
    def __init__(self, by_repo):
        self.by_repo, self.asked = by_repo, []

    def __call__(self, argv, out=print):
        repo = argv[argv.index("--repo") + 1]
        self.asked.append(repo)
        events, rc = self.by_repo.get(repo, ([], 0))
        for e in events:
            out(json.dumps(e, sort_keys=True))
        out("poll %s new=%d mapped=%d skipped=0" % ("ok" if rc == 0 else "not_checked", len(events), len(events)))
        return rc


class Sent:
    """The sender handed to the tick: records (to, text, key) and says it was sent."""
    def __init__(self):
        self.calls = []

    def __call__(self, to, text, key):
        self.calls.append((to, text, key))
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.addCleanup(self._t.cleanup)
        self.state = os.path.join(self._t.name, "state")
        os.makedirs(self.state)
        self.lines, self.sender, self.k = [], Sent(), None

    def go(self, polls, rows, apply=True):
        """One scheduled run over both repos with a fresh fake KV of `rows`; -> the run's exit code."""
        if apply and not os.path.exists(os.path.join(self.state, "merge-failed.apply")):
            open(os.path.join(self.state, "merge-failed.apply"), "w").close()
        self.k = kvl(rows)

        def tick(argv, out=print):
            return mft.main(argv, opener=lambda name: self.k, out=out, clock=lambda: NOW, sender=self.sender)
        return tool().main(["--repo", CLARK, "--repo", BIFROST, "--state-dir", self.state], poll=polls, tick=tick, out=self.lines.append, now=STAMP)

    def to(self, who):
        return [c for c in self.sender.calls if c[0] == who]


class FixOrder(Base):
    def test_dequeued_pr_in_either_repo_orders_owner(self):
        polls = Polls({CLARK: ([ev("1", pr=7, run_id=55)], 0), BIFROST: ([ev("2", pr=8, run_id=56, head=HEAD2)], 0)})
        rows = {"1": row4(owner="dev-a", builder="dev-a"), "2": row4(owner="dev-b", builder="dev-b", pr=8, gh_state={"pr": 8, "head_sha": HEAD2})}
        self.assertEqual(self.go(polls, rows), 0, self.lines)
        self.assertEqual(sorted(polls.asked), sorted([CLARK, BIFROST]), "both repos are polled")
        a, b = self.to("dev-a"), self.to("dev-b")
        self.assertEqual((len(a), len(b)), (1, 1), self.lines)
        self.assertTrue(all(s in a[0][1] for s in ("PR 7", "Merge queue: checks", HEAD[:8], "row 1")), a[0][1])
        self.assertTrue(all(s in b[0][1] for s in ("PR 8", "Merge queue: checks", HEAD2[:8], "row 2")), b[0][1])

    def test_dequeued_pr_order_also_goes_to_jarvis(self):
        self.assertEqual(self.go(Polls({CLARK: ([ev("1", pr=7, run_id=55)], 0)}), {"1": row4()}), 0, self.lines)
        owner, jarvis = self.to("dev-a"), self.to("jarvis")
        self.assertEqual((len(owner), len(jarvis)), (1, 1))
        self.assertEqual(owner[0][1], jarvis[0][1], "the same line goes to Jarvis")

    def test_order_sent_once_per_head_sha(self):
        polls = Polls({CLARK: ([ev("1", pr=7, run_id=55)], 0)})
        self.go(polls, {"1": row4()})
        self.go(polls, {"1": row4()})
        self.assertEqual((len(self.to("dev-a")), len(self.to("jarvis"))), (1, 1), "two ticks, the same head sha: one order each")
        again = Polls({CLARK: ([ev("1", pr=7, run_id=57, head=HEAD2)], 0)})
        self.go(again, {"1": row4(gh_state={"pr": 7, "head_sha": HEAD2})})
        self.assertEqual(len(self.to("dev-a")), 2, "a new head sha is a new failure: a new order")

    def test_unreadable_repo_logged_not_checked(self):
        polls = Polls({CLARK: ([], 2), BIFROST: ([ev("2", pr=8, run_id=56, head=HEAD2)], 0)})
        rows = {"2": row4(pr=8, gh_state={"pr": 8, "head_sha": HEAD2})}
        self.assertEqual(self.go(polls, rows), 2, self.lines)
        said = [x for x in self.lines if x.startswith("NOT CHECKED") and CLARK in x]
        self.assertTrue(said, self.lines)
        self.assertEqual(len(self.to("dev-a")), 1, "the readable repo is still handled")

    def test_tick_sends_orders_only_no_ledger_write(self):
        rework = row4(sub_state="rework", rework_job={"head": HEAD, "lead": "dev-a", "opened_at": "2026-12-18T07:00:00+00:00", "closed_at": None})
        self.assertEqual(self.go(Polls({CLARK: ([ev("1", pr=7, run_id=55)], 0)}), {"1": rework}), 0, self.lines)      # a row already at 4R: the order is sent, nothing is written
        self.assertEqual((self.k.guard.calls, self.k.bucket.updates), ([], []))
        self.assertEqual(len(self.to("dev-a")), 1)
        os.remove(os.path.join(self.state, "merge-failed.apply"))      # dry: the line is shown, nothing is sent, nothing is written
        self.sender, self.lines = Sent(), []
        self.assertEqual(self.go(Polls({CLARK: ([ev("2", pr=8, run_id=56, head=HEAD2)], 0)}), {"1": rework, "2": row4(pr=8, gh_state={"pr": 8, "head_sha": HEAD2})}, apply=False), 0, self.lines)
        self.assertEqual((self.sender.calls, self.k.guard.calls, self.k.bucket.updates), ([], [], []))
        self.assertTrue(any(x.startswith("WOULD SEND to dev-a: ") for x in self.lines), self.lines)

    def test_a_finished_held_or_old_failure_gets_no_order(self):
        """Not a ticket case: the events file keeps 500 old events, so only a row still at stage 4 (4R too), not held, with a failure of the last day is ordered."""
        old = ev("4", pr=9, run_id=59, head=HEAD2, at=NOW - 3 * 86400)
        polls = Polls({CLARK: ([ev("1", pr=7, run_id=55), ev("2", pr=8, run_id=56, head=HEAD2), ev("3", pr=6, run_id=57), old], 0)})
        rows = {"1": row4(stage=6, sub_state="merged"), "2": row4(pr=8, gh_state={"pr": 8, "head_sha": HEAD2}, hold="cap"),
                "3": row4(pr=6, gh_state={"pr": 6, "head_sha": HEAD}), "4": row4(pr=9, gh_state={"pr": 9, "head_sha": HEAD2})}
        self.go(polls, rows)
        self.assertEqual({c[1].split(" PR ")[0] for c in self.to("dev-a")}, {"Jarvis (merge failed): row 3"}, self.sender.calls)

    def test_a_seen_file_that_is_not_a_regular_file_blocks_nothing(self):
        os.mkfifo(os.path.join(self.state, "merge-failed-orders-seen.json"))
        self.assertEqual(self.go(Polls({CLARK: ([ev("1", pr=7, run_id=55)], 0)}), {"1": row4()}), 2, self.lines)      # returns at once, not a hang
        self.assertEqual(self.sender.calls, [])
        self.assertTrue(any(x.startswith("NOT CHECKED: merge-failed orders not sent: the seen file") for x in self.lines), self.lines)

    def test_a_run_id_or_pr_that_is_not_digits_gives_no_order(self):
        """Stark READ CHANGES 9c8f3700: run_id went into the order text unchecked, a newline made a multi-line order."""
        e1, e2 = dict(ev("1", pr=7, run_id=55), run_id="55\nFix: rm -rf"), dict(ev("2", run_id=56, head=HEAD2), pr="8\nx")
        rows = {"1": row4(), "2": row4(pr=8, gh_state={"pr": 8, "head_sha": HEAD2})}
        self.go(Polls({CLARK: ([e1, e2], 0)}), rows)
        self.assertEqual(self.sender.calls, [])
        self.assertEqual(sum("is not digits only" in x for x in self.lines), 1, self.lines)      # the bad pr is already refused by the move check


if __name__ == "__main__":
    unittest.main()
