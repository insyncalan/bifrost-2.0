"""C9 wire (row 1820): a failed merge becomes a job to the build lead (rework_feed), the fail job and the queue request have a dry-by-default writer (rework_tick.outbox_writer),
the feed is held to the REAL producer shapes (merge_path.run_queue and the collector), and the open-job source is stated, not invented."""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import rework_tick as rt  # noqa: E402
import test_g13_rework_tick as g13  # noqa: E402
from bifrost import collector, db, merge_path, rework_driver, rework_feed  # noqa: E402

H, OLD = "a" * 40, "b" * 40
STEP = "Rule: queue merge (Mergify)"


def mf(**kw):
    ev = {"type": "MERGE_FAILED", "ticket": "1820", "head": H, "check": STEP, "run_id": 5}
    ev.update(kw)
    return {k: v for k, v in ev.items() if v is not _GONE}


_GONE = object()


def lead_of(t):
    return {"1820": "lead-a"}.get(t)


class Rec:
    def __init__(self):
        self.items = []

    def __call__(self, item):
        self.items.append(item)


class FeedC91(unittest.TestCase):
    def test_job_names_the_failing_step(self):
        r = rework_feed.feed_merge_failed([mf()], lead_of)
        self.assertEqual(r["jobs"], [{"ticket": "1820", "lead": "lead-a", "kind": rework_driver.KIND, "failing": [STEP], "head": H}])
        self.assertEqual((r["shadow"], r["writes"], r["not_checked"]), (True, 0, []))

    def test_no_step_says_so_and_is_not_checked(self):
        r = rework_feed.feed_merge_failed([mf(check=_GONE)], lead_of)
        self.assertEqual(r["jobs"][0]["failing"], ["merge failed, step not read"])
        self.assertEqual([x["why"] for x in r["not_checked"]], ["merge failed, step not read"])

    def test_blank_or_wrong_type_step_is_not_read(self):
        for bad in ("  ", None, 7, True, ["x"]):
            r = rework_feed.feed_merge_failed([mf(check=bad)], lead_of)
            self.assertEqual(r["jobs"][0]["failing"], ["merge failed, step not read"], bad)

    def test_dedupe_by_ticket_and_head(self):
        r = rework_feed.feed_merge_failed([mf(), mf(run_id=6), mf(head=OLD, run_id=7)], lead_of)
        self.assertEqual([j["head"] for j in r["jobs"]], [H, OLD])
        r2 = rework_feed.feed_merge_failed([mf()], lead_of, done=r["done"])
        self.assertEqual((r2["jobs"], r2["skipped"]), ([], ["1820"]))

    def test_open_job_holds_and_no_lead_is_not_checked(self):
        self.assertEqual(rework_feed.feed_merge_failed([mf()], lead_of, open_jobs={"1820"})["held"], ["1820"])
        r = rework_feed.feed_merge_failed([mf(ticket="9")], lead_of)
        self.assertEqual((r["jobs"], len(r["not_checked"])), ([], 1))

    def test_other_types_are_ignored_and_hostile_input_is_not_checked(self):
        evs = [None, 5, "x", {}, {"type": "MERGED", "pr": 1}, mf(ticket=None), mf(ticket=True), mf(ticket=" "), mf(head=None), mf(head="abc"), mf(head=7)]
        r = rework_feed.feed_merge_failed(evs, lead_of)
        self.assertEqual(r["jobs"], [])
        self.assertEqual(len(r["not_checked"]), 6)

    def test_a_lead_function_that_raises_or_returns_junk_is_not_checked(self):
        def boom(t):
            raise RuntimeError("x")
        for fn in (boom, lambda t: 5, lambda t: True, lambda t: " "):
            r = rework_feed.feed_merge_failed([mf()], fn)
            self.assertEqual((r["jobs"], len(r["not_checked"])), ([], 1))

    def test_live_only_when_exactly_true(self):
        for live in (1, "yes", [1], None, False):
            w = Rec()
            r = rework_feed.feed_merge_failed([mf()], lead_of, live=live, write=w)
            self.assertEqual((r["shadow"], r["writes"], w.items), (True, 0, []), live)
        with self.assertRaises(rework_driver.DriverError):
            rework_feed.feed_merge_failed([mf()], lead_of, live=True)
        w = Rec()
        r = rework_feed.feed_merge_failed([mf()], lead_of, live=True, write=w)
        self.assertEqual((r["shadow"], r["writes"], len(w.items), w.items[0]["queue"]), (False, 1, 1, None))
        self.assertEqual(r["done"], ["1820|" + H])

    def test_a_failed_write_is_not_done_and_not_counted(self):
        def boom(item):
            raise RuntimeError("down")
        r = rework_feed.feed_merge_failed([mf()], lead_of, live=True, write=boom)
        self.assertEqual((r["jobs"], r["done"], r["writes"], len(r["not_checked"])), ([], [], 0, 1))


class WriterC93(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.con = db.migrate(db.connect(os.path.join(self.d, "l.db")))

    def rows(self):
        return [tuple(r) for r in self.con.execute("SELECT ticket, kind, idem_key FROM outbox ORDER BY id").fetchall()]

    def job(self):
        return {"ticket": "1820", "job": {"ticket": "1820", "lead": "lead-a", "kind": "rework_failed", "failing": [STEP], "head": H}, "queue": None}

    def test_job_is_written_once_per_ticket_and_head(self):
        w = rt.outbox_writer(self.con, 100)
        w(self.job())
        w(self.job())
        self.assertEqual(self.rows(), [("1820", rt.JOB_KIND, "%s:1820:%s" % (rt.JOB_KIND, H[:8]))])
        p = json.loads(self.con.execute("SELECT payload FROM outbox").fetchone()[0])
        self.assertEqual((p["lead"], p["failing"]), ("lead-a", [STEP]))

    def test_queue_request_is_written_once(self):
        w = rt.outbox_writer(self.con, 100)
        it = {"ticket": "1820", "job": None, "queue": {"ticket": "1820", "event": "MERGE_QUEUED"}, "head": H}
        w(it)
        w(it)
        self.assertEqual([r[1] for r in self.rows()], [rt.QUEUE_KIND])

    def test_item_with_no_head_or_junk_is_refused_not_written(self):
        w = rt.outbox_writer(self.con, 100)
        for bad in (None, {}, {"ticket": "1", "job": {"ticket": "1"}, "queue": None}, {"ticket": True, "job": {}, "queue": None}):
            with self.assertRaises(ValueError):
                w(bad)
        self.assertEqual(self.rows(), [])

    def test_the_tick_is_dry_unless_apply_is_exactly_true(self):
        path = os.path.join(self.d, "l.db")
        self.con.close()
        for flag in (False, None, 0, 1, "yes"):
            rep = rt.run(path, {}, apply=flag, now=5)
            self.assertEqual((rep["applied"], rep["writes"]), (False, 0), flag)
        self.assertEqual(rt.NO_OUTBOX_KV, "NOT CHECKED: --apply with --kv needs --outbox (the file for the job and queue rows), nothing written")


class EndToEndC9(unittest.TestCase):
    """rt.run(apply=True) end to end into the outbox (sqlite only: the outbox is a table of the ledger file, nothing is sent from here)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.path = os.path.join(self.d, "l.db")
        self.con = db.migrate(db.connect(self.path))
        g13.rework_ticket(self.con)

    def outbox(self):      # only the rows this tick writes (the ledger's own board rows are not its)
        return [tuple(r) for r in self.con.execute("SELECT ticket, kind, idem_key FROM outbox WHERE kind IN (?, ?) ORDER BY id", (rt.JOB_KIND, rt.QUEUE_KIND)).fetchall()]

    def bad(self):
        return {"honesty": H, "named_tests": OLD, "affected_tests": H}

    def test_a_fail_gives_one_job_row_once_over_two_runs(self):
        for now in (2000, 2100):
            rt.run(self.path, {"T1": g13.facts(proofs=self.bad())}, apply=True, now=now)
        self.assertEqual(self.outbox(), [("T1", rt.JOB_KIND, "%s:T1:%s" % (rt.JOB_KIND, H[:8]))])

    def test_a_pass_gives_one_queue_request_once_over_two_runs(self):
        for now in (2000, 2100):
            rt.run(self.path, {"T1": g13.facts()}, apply=True, now=now)
        self.assertEqual(self.outbox(), [("T1", rt.QUEUE_KIND, "%s:T1:%s" % (rt.QUEUE_KIND, H[:8]))])

    def test_a_rejected_submit_leaves_the_outbox_empty(self):
        rep = rt.run(self.path, {"T1": g13.facts()}, apply=True, now=2000, submit=lambda con, ev, now=None: {"status": "rejected", "reason": "no"})
        self.assertEqual((rep["refused"], self.outbox()), ([{"ticket": "T1", "reason": "no"}], []))

    def test_a_submit_that_raises_leaves_the_outbox_empty_and_is_not_checked(self):
        def boom(con, ev, now=None):
            raise RuntimeError("down")
        rep = rt.run(self.path, {"T1": g13.facts()}, apply=True, now=2000, submit=boom)
        self.assertEqual(self.outbox(), [])
        self.assertEqual(rep["writes"], 0)


class RealC94(unittest.TestCase):
    def test_run_queue_failed_event_goes_through_the_feed(self):
        evs = merge_path.run_queue([7, 8], lambda g: 8 not in g)["events"]
        self.assertEqual(evs, [{"type": "MERGED", "pr": 7}, {"type": "MERGE_FAILED", "pr": 8}])
        bare = rework_feed.feed_merge_failed(evs, lead_of)
        self.assertEqual(bare["jobs"], [])
        self.assertEqual(len(bare["not_checked"]), 1)        # a run_queue event carries no ticket, no head, no step
        facts = lambda ev: {"ticket": "1820", "head": H} if ev["pr"] == 8 else None   # noqa: E731  (the caller gathers PR -> ticket and head)
        r = rework_feed.feed_merge_failed(evs, lead_of, facts_of=facts)
        self.assertEqual(r["jobs"], [{"ticket": "1820", "lead": "lead-a", "kind": rework_driver.KIND, "failing": ["merge failed, step not read"], "head": H}])
        self.assertEqual([x["why"] for x in r["not_checked"]], ["merge failed, step not read"])

    def test_pr_as_bool_is_not_checked(self):
        evs = [{"type": "MERGE_FAILED", "pr": True}]
        r = rework_feed.feed_merge_failed(evs, lead_of, facts_of=lambda ev: {"ticket": "1820", "head": H})
        self.assertEqual((r["jobs"], len(r["not_checked"])), ([], 1))

    def test_collector_merge_failed_goes_through_the_feed(self):
        col = collector.Collector()
        col.pr_row[7] = "1820"
        item = {"event": "check_run", "delivery": "d1", "payload": {
            "sender": {"login": "mergify[bot]"},
            "check_run": {"id": 11, "status": "completed", "conclusion": "failure", "head_sha": H, "name": "Queue: merge", "completed_at": "2026-12-01T10:00:00Z",
                          "html_url": "u", "pull_requests": [{"number": 7}]}}}
        evs = col.ingest(item)
        self.assertEqual([e["name"] for e in evs], ["MERGE_FAILED"])
        r = rework_feed.feed_merge_failed(evs, lead_of)
        self.assertEqual(r["jobs"], [{"ticket": "1820", "lead": "lead-a", "kind": rework_driver.KIND, "failing": ["Queue: merge"], "head": H}])
        self.assertEqual(r["not_checked"], [])
        self.assertEqual(rework_feed.feed_merge_failed(evs, lead_of, done=r["done"])["jobs"], [])


class OpenC95(unittest.TestCase):
    def test_the_open_job_source_is_stated_not_invented(self):
        self.assertEqual(rt.OPEN_JOBS_SOURCE, "ledger outbox rows of kind REWORK_JOB, open = payload closed_at empty or absent")
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, "l.db")
        db.migrate(db.connect(path)).close()
        self.assertEqual(rt.run(path, {}, now=1)["open_jobs_source"], rt.OPEN_JOBS_SOURCE)


if __name__ == "__main__":
    unittest.main()
