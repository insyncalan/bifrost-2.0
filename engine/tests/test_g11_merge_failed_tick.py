"""G11 row 1888: tools/merge_failed_tick.py. A MERGE_FAILED event moves a KV row at engine stage 4 to 4R and sets rework_job in the same guarded write. Fake bucket under the real KVLedger and guard.write; nothing real is opened."""
import ast
import asyncio
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import collector, kv_ledger  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import merge_failed_tick as mft  # noqa: E402

HEAD = "c" * 40
NOW = 1796000000


def ev(ticket="1", head=HEAD, pr=7, run_id=55, check="Merge queue: checks", key="name", at=NOW, **more):
    """A MERGE_FAILED event as the REAL collector emits it (Collector.ingest of a Mergify queue check_run, `time` = Dubai ISO of completed_at); head, pr and ticket are then set as the case needs."""
    col = collector.Collector()
    if ticket is not None:
        col.pr_row[7] = ticket
    d = col.ingest({"event": "check_run", "delivery": "d%s" % run_id, "payload": {
        "sender": {"login": "mergify[bot]"},
        "check_run": {"id": run_id, "status": "completed", "conclusion": "failure", "head_sha": "c" * 40, "name": check, "completed_at": at, "html_url": "u", "pull_requests": [{"number": 7}]}}})[0]
    d.update(head_sha=head, pr=pr, **more)
    if ticket is None:
        d["ticket"] = None
    if key != "name":
        d[key] = d.pop("name")
    return d


def row4(**k):
    r = dict(row=1, stage=4, stage_numbering=2, sub_state="ready_to_merge", pr=7, title="t", owner="dev-a", builder="dev-a", gh_state={"pr": 7, "head_sha": HEAD})
    r.update(k)
    return r


class CountingGuard:
    """The real guard, with every write counted and its new row kept."""
    def __init__(self):
        from tests.kvfake_merge import ledger_guard
        self.real, self.calls = ledger_guard, []

    async def write(self, b, key, new, **kw):
        self.calls.append((key, dict(new), kw))
        return await self.real.write(b, key, new, **kw)


def kvl(rows):
    k = fk.kvl(rows)
    k.guard = CountingGuard()
    return k


def tick(k, events, *a):
    if k.loop.is_closed():      # main() closes the KV it was given; a second run on the same fake needs a new loop
        k.loop = asyncio.new_event_loop()
    d = tempfile.TemporaryDirectory()
    f = os.path.join(d.name, "e.json")
    Path(f).write_text(json.dumps(events))
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = mft.main(["--kv", "--events", f, *a], opener=lambda by: k, clock=lambda: NOW)
    d.cleanup()
    return rc, out.getvalue().splitlines()


class Move(unittest.TestCase):
    def test_stage_4_row_moves_to_4R_with_one_guarded_write(self):
        k = kvl({"1": row4()})
        rc, lines = tick(k, [ev(run_id=55)], "--apply")
        self.assertEqual(rc, 0)
        r = k.bucket.row("1")
        self.assertEqual((r["stage"], r["sub_state"]), (4, "rework"))      # KV stage kept, sub_state rework = engine 4R
        self.assertEqual(kv_ledger.row_engine_stage(r, "1")[0], 4)
        self.assertEqual(len(k.guard.calls), 1)
        key, new, kw = k.guard.calls[0]
        self.assertEqual((key, kw["cmd"], kw["reason"], kw["mode"]), ("1", "merge-failed-tick", "MERGE_FAILED run 55", "update"))
        self.assertEqual(k.bucket.updates, ["1"])
        self.assertIn("moved ticket 1 4 -> 4R (job to dev-a, head cccccccc)", lines)

    def test_second_run_with_the_same_event_writes_zero(self):
        k = kvl({"1": row4()})
        tick(k, [ev()], "--apply")
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual((len(k.guard.calls), k.bucket.updates), (1, ["1"]))
        self.assertTrue(lines[0].startswith("merge failed tick moves=0 applied=0 already=1 "), lines[0])
        k2 = kvl({"1": row4()})      # the same event twice in one file: also one write
        tick(k2, [ev(), ev()], "--apply")
        self.assertEqual(len(k2.guard.calls), 1)

    def test_other_stage_no_ticket_and_no_head_make_no_move(self):
        rows = {"1": {"stage": 2, "stage_numbering": 2, "title": "t", "builder": "B"}, "2": row4(), "3": row4(), "4": row4(), "5": row4()}
        k = kvl(rows)
        rc, lines = tick(k, [ev("1"), ev(None), ev("3", head="abc"), ev("4", pr="x"), ev("9")], "--apply")
        self.assertEqual(rc, 2)
        self.assertEqual(k.guard.calls, [])
        self.assertEqual(k.bucket.updates, [])
        self.assertTrue(any(x.startswith("outside stage 4: ticket 1 ") for x in lines), lines)
        self.assertTrue(any(x.startswith("NOT CHECKED: MERGE_FAILED has no ticket") for x in lines), lines)
        self.assertTrue(any("ticket 3: MERGE_FAILED has no full-sha head" in x for x in lines), lines)
        self.assertTrue(any("ticket 4: MERGE_FAILED has a pr that is not a number" in x for x in lines), lines)
        self.assertTrue(any("ticket 9: MERGE_FAILED has no KV row" in x for x in lines), lines)
        k2 = kvl({"1": {"stage": 2, "stage_numbering": 2, "builder": "B"}})      # a stage other than 4 alone is not an error: exit 0
        self.assertEqual(tick(k2, [ev("1")], "--apply")[0], 0)

    def test_dry_run_writes_nothing(self):
        k = kvl({"1": row4()})
        before = dict(k.bucket.d)
        rc, lines = tick(k, [ev()])
        self.assertEqual(rc, 0)
        self.assertEqual((k.guard.calls, k.bucket.updates, dict(k.bucket.d)), ([], [], before))
        self.assertIn("would move 1 4 -> 4R (job to dev-a, head cccccccc)", lines)
        self.assertTrue(lines[0].endswith(" dry-run"), lines[0])

    def test_tool_does_not_import_merge_driver(self):
        src = Path(mft.__file__).read_text()
        names = set()
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.Import):
                names |= {a.name for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                names |= {n.module} | {a.name for a in n.names}
        self.assertFalse([x for x in names if "merge_driver" in (x or "")])
        self.assertIn("rework_feed", names)      # the walk saw the imports
        used = {n.id for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Attribute)}
        self.assertEqual(used & {"merge_driver", "drive_halving", "drive_merge_failed"}, set())

    def test_a_lost_write_is_listed_exit_1_and_the_row_stays(self):
        k = kvl({"1": row4()})
        k.bucket.before_update = lambda key: k.bucket.d.__setitem__(key, (k.bucket.d[key][0], 99))      # the row changed under us: wrong last
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 1)
        self.assertEqual(k.bucket.row("1")["sub_state"], "ready_to_merge")
        self.assertTrue(any(x.startswith("write of ticket 1 failed: WrongLast") for x in lines), lines)
        self.assertIn("NOT moved ticket 1 4 -> 4R (job to dev-a, head cccccccc)", lines)

    def test_no_kv_db_with_kv_and_missing_events_are_refused(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mft.main(["--kv", "--events", "x"], opener=lambda by: None), 2)      # unreadable events
            self.assertEqual(mft.main(["--kv", "--db", "x", "--events", "x"]), 2)
            self.assertEqual(mft.main(["--events", "x"]), 2)
            self.assertEqual(mft.main(["--kv"]), 2)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = os.path.join(d.name, "e.json")
        Path(f).write_text("[]")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(mft.main(["--kv", "--events", f], opener=lambda by: None), 2)      # no KV: exit 2, no fallback


class Job(unittest.TestCase):
    def test_one_job_per_ticket_and_head_to_the_builder(self):
        res = mft.plan({"1": row4(), "2": row4(owner="dev-b", builder="dev-b", gh_state={"pr": 7, "head_sha": "d" * 40})}, [ev("1"), ev("1"), ev("2", head="d" * 40, check="queue")], NOW)
        self.assertEqual([(m["ticket"], m["lead"], m["head"]) for m in res["moves"]], [("1", "dev-a", HEAD), ("2", "dev-b", "d" * 40)])
        self.assertEqual(res["already"], 1)      # the second event of ticket 1 finds the working copy at 4R: no second job
        # the job itself is feed_merge_failed's: {ticket, lead, kind, failing = the event's check, head}
        from bifrost import rework_feed
        rep = rework_feed.feed_merge_failed([ev("1")], lambda t: "dev-a")
        self.assertEqual(rep["jobs"][0]["failing"], ["Merge queue: checks"])
        self.assertEqual(set(rep["jobs"][0]), {"ticket", "lead", "kind", "failing", "head"})
        self.assertEqual(rep["done"], ["1|" + HEAD])
        # a ticket with no builder: owner==builder NOT CHECKED, no move
        res = mft.plan({"3": row4(builder=None)}, [ev("3")], NOW)
        self.assertEqual(len(res["moves"]), 0)
        self.assertEqual(res["moves"], [])      # no move, so no rework job record for ticket 3 either
        self.assertEqual(res["not_checked"], ["NOT CHECKED: ticket 3: the row has no owner or no builder field, owner==builder NOT CHECKED, no move"])
        # an open job already on the row is kept: the move happens, no second record
        old = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW - 7200), "closed_at": None}
        res = mft.plan({"4": row4(rework_job=old)}, [ev("4")], NOW)
        self.assertEqual((len(res["moves"]), res["moves"][0]["job"], res["not_checked"]), (1, None, []))

    def test_move_and_rework_job_are_one_write(self):
        k = kvl({"1": row4(), "2": row4(builder=None, gh_state={"pr": 7, "head_sha": "d" * 40})})
        rc, _ = tick(k, [ev("1"), ev("2", head="d" * 40)], "--apply")
        self.assertEqual(rc, 2)      # ticket 2 has no builder: NOT CHECKED
        self.assertEqual(len(k.guard.calls), 1)      # only ticket 1 moves; ticket 2 has no builder
        _, new, _ = k.guard.calls[0]
        self.assertEqual((new["stage"], new["sub_state"]), (4, "rework"))
        self.assertEqual(new["rework_job"], {"head": HEAD, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": None})
        self.assertEqual(k.bucket.row("1"), new)      # the stored row is that one write: stage, sub_state and rework_job together
        self.assertEqual(k.bucket.updates, ["1"])      # one write per row, no second write for the job
        self.assertNotIn("rework_job", k.bucket.row("2"))
        self.assertEqual(k.bucket.row("2")["sub_state"], "ready_to_merge")      # ticket 2 has no builder: not moved
        import rework_tick      # the reader of the field sees the job as open
        self.assertEqual(rework_tick.open_jobs_kv({"1": k.bucket.row("1")}), ({"1"}, {}))

    def test_move_fields_never_make_a_write_by_themselves(self):
        k = kvl({"1": row4(sub_state="rework")})
        res = k.move("1", "4R", "c", "r", apply=True, fields={"rework_job": {}})
        self.assertEqual((res["applied"], k.guard.calls), (False, []))


def change_after_rows(k, ticket, **changes):
    """The row changes in the bucket right after the one rows() read: the plan sees the old row, the write time sees the new one."""
    orig = k.rows

    def rows():
        r = orig()
        row = dict(k.bucket.row(ticket), **changes)
        k.bucket.d[ticket] = (json.dumps(row).encode(), k.bucket.d[ticket][1] + 1)
        return r
    k.rows = rows


class WriteTime(unittest.TestCase):
    def test_a_row_changed_between_read_and_write_is_not_moved(self):
        k = kvl({"1": row4()})
        change_after_rows(k, "1", sub_state="qa")
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual((rc, k.guard.calls, k.bucket.updates), (2, [], []))
        self.assertEqual(k.bucket.row("1")["sub_state"], "qa")
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: row changed since the read, nothing written") for x in lines), lines)
        self.assertTrue(any(" moved=0 " in x for x in lines), lines)
        # a changed rework_job alone is a change too
        k = kvl({"1": row4()})
        change_after_rows(k, "1", rework_job={"head": "e" * 40, "lead": "x", "opened_at": mft._iso(NOW - 7200), "closed_at": None})
        rc, _ = tick(k, [ev()], "--apply")
        self.assertEqual((rc, k.guard.calls), (2, []))
        # the compare-and-set itself: a stale revision is refused, nothing written
        k = kvl({"1": row4()})
        with self.assertRaises(kv_ledger.NotChecked):
            k.move("1", "4R", "c", "r", apply=True, if_rev=99)
        self.assertEqual(k.guard.calls, [])
        self.assertEqual(k.move("1", "4R", "c", "r", apply=True, if_rev=1)["applied"], True)

    def test_an_open_rework_job_is_never_overwritten(self):
        old = {"head": "e" * 40, "lead": "dev-z", "opened_at": mft._iso(NOW - 7200), "closed_at": None}
        k = kvl({"1": row4(rework_job=old)})
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 0)
        r = k.bucket.row("1")
        self.assertEqual((r["sub_state"], r["rework_job"]), ("rework", old))
        self.assertTrue(any("open rework_job" in x for x in lines), lines)
        # the plan saw no job, the row got an open one before the write: the write is refused as changed
        k = kvl({"1": row4()})
        change_after_rows(k, "1", rework_job=old)
        tick(k, [ev()], "--apply")
        self.assertEqual(k.bucket.row("1")["rework_job"], old)
        self.assertEqual(k.bucket.row("1")["sub_state"], "ready_to_merge")

    def test_the_same_head_never_opens_a_second_job(self):
        done = {"head": HEAD, "lead": "dev-a", "opened_at": mft._iso(NOW - 7200), "closed_at": "y"}
        k = kvl({"1": row4(rework_job=done)})
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual(k.bucket.row("1")["rework_job"], done)      # not replaced by a second job for the head
        self.assertEqual(k.bucket.row("1")["sub_state"], "ready_to_merge")      # the same head was handled: no move
        self.assertEqual(k.bucket.updates, [])
        self.assertTrue(any(x.startswith("already handled: ticket 1: closed rework job for head " + HEAD) for x in lines), lines)
        # a closed job of ANOTHER head is replaced by a job for the new head
        old = dict(done, head="e" * 40)
        k = kvl({"1": row4(rework_job=old)})
        tick(k, [ev()], "--apply")
        self.assertEqual(k.bucket.row("1")["rework_job"]["head"], HEAD)
        self.assertIsNone(k.bucket.row("1")["rework_job"]["closed_at"])

    def test_moved_counts_only_applied_writes(self):
        k = kvl({"1": row4()})
        k.move = lambda *a, **kw: dict(applied=False)
        out = mft.run(k, [ev()], True, NOW)
        self.assertEqual((out["applied"], len(out["not_checked"])), ([], 1))
        # a row that changed: moved=0 on the summary line and exit 2
        k = kvl({"1": row4()})
        change_after_rows(k, "1", stage=3)
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 2)
        self.assertTrue(any(" moved=0 " in x for x in lines), lines)
        self.assertTrue(any(x.startswith("NOT moved ticket 1") for x in lines), lines)
        k = kvl({"1": row4()})
        rc, lines = tick(k, [ev()], "--apply")
        self.assertTrue(any(" moved=1 " in x for x in lines), lines)

    def test_a_reassigned_builder_is_not_moved_to_the_old_lead(self):
        k = kvl({"1": row4()})
        change_after_rows(k, "1", builder="dev-b")
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual((rc, k.guard.calls), (2, []))
        self.assertEqual(k.bucket.row("1")["sub_state"], "ready_to_merge")
        self.assertIn("NOT CHECKED: ticket 1: builder changed since the read, nothing written", lines)

    def test_a_replaced_pr_is_not_moved(self):
        k = kvl({"1": row4()})
        change_after_rows(k, "1", pr=8)
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual((rc, k.guard.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 1: pr changed since the read, nothing written", lines)

    def test_a_replayed_event_after_the_job_closed_moves_nothing(self):
        k = kvl({"1": row4()})
        self.assertEqual(tick(k, [ev()], "--apply")[0], 0)
        r = k.bucket.row("1")
        r["rework_job"]["closed_at"] = "z"
        r["sub_state"] = "ready_to_merge"      # the lead closed the job and the row went back to stage 4
        k.bucket.d["1"] = (json.dumps(r).encode(), k.bucket.d["1"][1] + 1)
        n = len(k.guard.calls)
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual((rc, len(k.guard.calls)), (0, n))
        self.assertEqual(k.bucket.row("1")["sub_state"], "ready_to_merge")
        self.assertTrue(any(x.startswith("already handled: ticket 1: closed rework job for head") for x in lines), lines)
        # the write-time re-read refuses it too
        k = kvl({"1": row4()})
        out = mft.run(k, [ev()], True, NOW)
        self.assertEqual(out["applied"], ["1"])

    def test_a_closed_job_for_another_head_still_moves(self):
        old = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW - 7200), "closed_at": "y"}
        k = kvl({"1": row4(rework_job=old)})
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 0)
        r = k.bucket.row("1")
        self.assertEqual((r["sub_state"], r["rework_job"]["head"], r["rework_job"]["closed_at"]), ("rework", HEAD, None))
        self.assertIn("moved ticket 1 4 -> 4R (job to dev-a, head cccccccc)", lines)

    def test_an_open_job_for_the_head_still_moves_the_row_and_keeps_the_job(self):
        job = {"head": HEAD, "lead": "dev-a", "opened_at": mft._iso(NOW - 7200), "closed_at": None}
        k = kvl({"1": row4(rework_job=job)})
        rc, lines = tick(k, [ev()], "--apply")
        self.assertEqual(rc, 0)
        r = k.bucket.row("1")
        self.assertEqual((r["sub_state"], r["rework_job"]), ("rework", job))      # moved, the job as it was
        self.assertEqual(k.bucket.updates, ["1"])
        self.assertIn("moved ticket 1 4 -> 4R (no job record)", lines)

    def test_an_event_older_than_the_rework_job_moves_nothing(self):
        job = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": "y"}
        k = kvl({"1": row4(rework_job=job)})
        rc, lines = tick(k, [ev(at=NOW - 50)], "--apply")
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertEqual(k.bucket.row("1")["sub_state"], "ready_to_merge")
        self.assertIn("ticket 1: event older than the rework job, no move", lines)
        k = kvl({"1": row4(rework_job=dict(job, closed_at=None))})      # an open job of another head holds the same
        tick(k, [ev(at=NOW - 50)], "--apply")
        self.assertEqual(k.bucket.updates, [])

    def test_two_failures_after_both_jobs_closed_the_older_one_never_moves_the_row(self):
        A, B = "a" * 40, "b" * 40
        last = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": "y"}
        evs = [ev(head=B, run_id=2, at=NOW + 100), ev(head=A, run_id=1, at=NOW - 100)]      # file order B, A
        k = kvl({"1": row4(rework_job=last, gh_state={"pr": 7, "head_sha": B})})
        rc, lines = tick(k, evs, "--apply")
        self.assertEqual(rc, 0)
        self.assertEqual([c[2]["reason"] for c in k.guard.calls], ["MERGE_FAILED run 2"])      # only B writes, A never does
        self.assertEqual(k.bucket.row("1")["rework_job"]["head"], B)
        self.assertIn("ticket 1: event older than the rework job, no move", lines)
        # both jobs closed, the row back at stage 4: neither event moves it again
        r = k.bucket.row("1")
        r["rework_job"]["closed_at"], r["sub_state"] = "z", "ready_to_merge"
        k.bucket.d["1"] = (json.dumps(r).encode(), k.bucket.d["1"][1] + 1)
        n = len(k.guard.calls)
        tick(k, evs, "--apply")
        self.assertEqual(len(k.guard.calls), n)

    def test_a_newer_event_for_another_head_still_moves(self):
        old = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": "y"}
        k = kvl({"1": row4(rework_job=old)})
        rc, _ = tick(k, [ev(at=NOW + 50)], "--apply")
        r = k.bucket.row("1")
        self.assertEqual((rc, r["sub_state"], r["rework_job"]["head"], r["rework_job"]["closed_at"]), (0, "rework", HEAD, None))

    def test_a_real_collector_event_older_than_the_job_moves_nothing(self):
        job = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": "y"}
        k = kvl({"1": row4(rework_job=job)})
        e = ev(at=NOW - 3600)
        self.assertIn("+04:00", e["time"])      # the collector's own field, Dubai ISO
        self.assertNotIn("completed_at", e)
        rc, lines = tick(k, [e], "--apply")
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["sub_state"]), (0, [], "ready_to_merge"))
        self.assertIn("ticket 1: event older than the rework job, no move", lines)

    def test_a_missing_time_or_an_unreadable_opened_at_is_not_checked_and_not_moved(self):
        job = {"head": "e" * 40, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": "y"}
        k = kvl({"1": row4(rework_job=job)})
        e = ev(at=NOW + 60)
        del e["time"]
        rc, lines = tick(k, [e], "--apply")
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") and "missing or unreadable" in x for x in lines), lines)
        k = kvl({"1": row4(rework_job=dict(job, opened_at="not a time"))})
        rc, lines = tick(k, [ev(at=NOW + 60)], "--apply")
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any(x.startswith("NOT CHECKED: ticket 1: ") for x in lines), lines)
        e = ev(at=NOW + 60)
        e["time"] = "garbage"
        k = kvl({"1": row4(rework_job=job)})
        self.assertEqual((tick(k, [e], "--apply")[0], k.bucket.updates), (2, []))

    def test_a_closed_at_empty_string_is_an_open_job(self):
        job = {"head": HEAD, "lead": "dev-a", "opened_at": mft._iso(NOW), "closed_at": ""}
        k = kvl({"1": row4(rework_job=job)})
        rc, _ = tick(k, [ev()], "--apply")
        r = k.bucket.row("1")
        self.assertEqual((rc, r["sub_state"], r["rework_job"]), (0, "rework", job))      # open, same head: the row moves, the job is kept


if __name__ == "__main__":
    unittest.main()
