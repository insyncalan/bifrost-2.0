"""Row 2137: the sweep merge_queue gather reads the Mergify queue state of the PR (AP1), a stage-4 row always gets one queue line (AP4) and an unreadable queue state is NOT CHECKED with a reason (AP5).
AP2 and AP3 (the person-facing verdict words) are NOT built: the wording is not ruled yet.
Decision: queued = a `Queue: merge` check run in the stored Dum-E commit-checks copy of the PR head that is not completed; a label named exactly `queue` (case-insensitive) is a second source. No gh call: the reader is injected."""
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
        self.assertIn("sweep gather 1 merge_queue stage=4 pr=7 queue=queued", facts)
        self.assertIn("sweep gather 2 merge_queue stage=4 pr=8 queue=not queued", facts)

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
        self.assertTrue(lines[2].endswith("queue=not read (no PR)"))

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
            self.assertTrue(facts[0].endswith("queue=not read (%s)" % data["queue_reason"]), facts)


if __name__ == "__main__":
    unittest.main()
