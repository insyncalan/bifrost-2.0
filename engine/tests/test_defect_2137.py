"""Row 2137: the sweep merge_queue gather reads the Mergify queue state of the PR (AP1), a stage-4 row always gets one queue line (AP4) and an unreadable queue state is NOT CHECKED with a reason (AP5).
AP2 and AP3 use the ruled words: in the merge queue / not in the merge queue: <reason> / queue state not read: <reason>.
Decision: queued = a `Queue: merge` check run in the stored Dum-E commit-checks copy of the PR head that is not completed; a label named exactly `queue` (case-insensitive) is a second source. No gh call: the reader is injected."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "engine"))
import sweep_tick  # noqa: E402
from bifrost import sweep_readers  # noqa: E402

SHA = "a" * 40


def checks(runs, sha=SHA, **kw):
    d = {"sha": sha, "check_runs": runs, "check_total": len(runs), "complete": True}
    d.update(kw)
    return d


def run(name, status, conclusion=None):
    return {"name": name, "status": status, "conclusion": conclusion}


class FakeKV:
    def __init__(self, rows):
        self.rows = rows

    def get(self, t):
        return (self.rows[t], 1) if t in self.rows else None


def row(stage, pr=7, **kw):
    return {"stage": stage, "stage_numbering": 2, "title": "t", "gh_state": {"pr": pr, "head_sha": SHA}, **kw}


def gather(rows, reader, facts):
    return sweep_tick.default_gather(rows, facts, None, kv=FakeKV(rows), queue_read=reader)


class Defect2137(unittest.TestCase):
    def test_merge_queue_reads_the_queue_state(self):
        qs = sweep_readers.queue_state
        self.assertEqual(qs(checks([run("Queue: merge", "in_progress"), run("Bifrost CI", "completed", "success")]), SHA), (True, "check"))
        self.assertEqual(qs(checks([run("Queue: merge", "queued")]), SHA)[0], True)
        self.assertEqual(qs(checks([run("Queue: merge", "completed", "success")]), SHA)[0], False)
        self.assertEqual(qs(checks([run("Bifrost CI", "completed", "success")]), SHA), (False, "no queue check"))
        self.assertEqual(qs(checks([run("Bifrost CI", "completed")], labels=["Queue"]), SHA), (True, "label"))
        self.assertEqual(qs(checks([run("Bifrost CI", "completed")], labels=["dequeued"]), SHA)[0], False)
        self.assertEqual(qs(checks([run("Bifrost CI", "completed")], labels=["queue-me"]), SHA)[0], False)
        self.assertIsNone(qs(checks([run("Queue: merge", "queued")], sha="b" * 40, labels=["queue"]), SHA)[0])
        self.assertEqual(qs(checks([run("Bifrost CI", "completed")], labels=["queue"]), SHA), (True, "label"))
        self.assertEqual(qs(checks([run("Bifrost CI", "completed")], labels=["bug"]), SHA)[0], False)
        rows = {"1": row(4), "2": row(4, pr=8)}
        reads = []

        def reader(pr):
            reads.append(pr)
            return checks([run("Queue: merge", "in_progress")]) if pr == 7 else checks([run("Bifrost CI", "completed")])
        facts = []
        g = gather(rows, reader, facts)
        self.assertEqual(g("merge_queue", "1"), {"stage": 4, "pr": 7, "queued": True, "queue_reason": "check"})
        self.assertEqual(g("merge_queue", "2")["queued"], False)
        self.assertEqual(reads, [7, 8])
        self.assertIn("sweep gather 1 merge_queue stage=4 pr=7 queue: in the merge queue", facts)
        self.assertIn("sweep gather 2 merge_queue stage=4 pr=8 queue: not in the merge queue: no queue check", facts)

    def test_each_stage_4_row_has_a_verdict(self):
        rows = {"1": row(4), "2": row(4, sub_state="rework"), "3": {"stage": 4, "stage_numbering": 2, "title": "t"}}
        facts = []
        g = gather(rows, lambda pr: checks([run("Queue: merge", "queued")]), facts)
        for t in rows:
            self.assertIsNotNone(g("merge_queue", t))
        lines = [f for f in facts if "merge_queue" in f]
        self.assertEqual(len(lines), 3)
        for t in rows:
            self.assertEqual(len([f for f in lines if f.startswith("sweep gather %s merge_queue" % t)]), 1)
        self.assertTrue(lines[2].endswith("queue: queue state not read: no PR"))

    def test_an_unreadable_queue_is_not_checked(self):
        qs = sweep_readers.queue_state
        bad = [None, "x", [], {}, checks([run("Queue: merge", "completed")], sha="b" * 40), checks([run("Queue: merge", "completed")], complete=False),
               checks([run("Queue: merge", "completed")], check_total=3), {"sha": SHA, "check_runs": "x", "complete": True}, checks(["junk"]),
               checks([{"name": "Queue: merge"}])]
        for d in bad:
            st, why = qs(d, SHA)
            self.assertIsNone(st, d)
            self.assertTrue(isinstance(why, str) and why, d)

        def boom(pr):
            raise RuntimeError("down")
        for reader in (None, boom, lambda pr: None):
            facts = []
            data = gather({"1": row(4)}, reader, facts)("merge_queue", "1")
            self.assertIsNone(data["queued"])
            self.assertTrue(data["queue_reason"])
            self.assertTrue(facts[0].endswith("queue: queue state not read: %s" % data["queue_reason"]), facts)

    def test_a_queued_pr_gets_a_verdict(self):
        # AP2: the stage-4 rungs of engine/rules/sweep.json (hours 0, 2, 4, 6; act none; verify left_stage, hour 0 always) judge by left_stage; a queued PR is still in stage 4, so left_stage is False (fail), and the line says it is in the merge queue
        facts = []
        g = gather({"1": row(4)}, lambda pr: checks([run("Queue: merge", "in_progress")]), facts)
        data = g("merge_queue", "1")
        self.assertIs(sweep_tick.default_verify("left_stage", "1", data), False)
        self.assertEqual(facts, ["sweep gather 1 merge_queue stage=4 pr=7 queue: in the merge queue"])
        self.assertEqual(sweep_readers.queue_words(data), "queue: in the merge queue")
        rungs = [r for r in json.load(open(ROOT / "engine" / "rules" / "sweep.json"))["rungs"] if r["gather"] == "merge_queue"]
        self.assertEqual({r["act"] for r in rungs}, {"none"})
        self.assertEqual([(r["stage"], r["hour"], r["verify"]) for r in rungs if r["stage"] == 4], [(4, 0, "always"), (4, 2, "left_stage"), (4, 4, "left_stage"), (4, 6, "left_stage")])

    def test_a_pr_not_in_the_queue_gets_a_verdict(self):
        # AP3: not queued gives its own words with the reason; the stage verdict is the same left_stage
        facts = []
        g = gather({"1": row(4)}, lambda pr: checks([run("Queue: merge", "completed", "success")]), facts)
        data = g("merge_queue", "1")
        self.assertIs(sweep_tick.default_verify("left_stage", "1", data), False)
        self.assertEqual(facts, ["sweep gather 1 merge_queue stage=4 pr=7 queue: not in the merge queue: check"])
        self.assertEqual(sweep_readers.queue_words({"queued": False, "queue_reason": "no queue check"}), "queue: not in the merge queue: no queue check")

    def test_a_pr_that_left_stage_4_is_not_judged_by_the_queue(self):
        reads = []

        def reader(pr):
            reads.append(pr)
            return checks([run("Queue: merge", "in_progress")])
        facts = []
        data = gather({"1": row(5)}, reader, facts)("merge_queue", "1")
        self.assertEqual(reads, [])
        self.assertIs(sweep_tick.default_verify("left_stage", "1", data), True)
        self.assertEqual(facts, ["sweep gather 1 merge_queue stage=5 pr=7"])
        self.assertNotIn("queue:", facts[0].replace("merge_queue", ""))


if __name__ == "__main__":
    unittest.main()
