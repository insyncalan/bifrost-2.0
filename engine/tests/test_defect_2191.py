"""Row 2191 (Bifrost 2.0 defect): back_move never skips its done-check gate and moves one stage at a time, a failed read is NOT CHECKED for that ticket only, merge_failed_tick checks time, hold, owner and tokens,
reentry_tick reads a bad stop time as a bad row, cutover and seed_stage write on the revision they read. Fake bucket and guard only; nothing real is opened. LIMIT: pickup_path (pinned) and rework_tick (row 2192) are not changed here."""
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import back_move as bm  # noqa: E402
from bifrost import cutover, kv_ledger, seed_stage  # noqa: E402
import reentry_tick  # noqa: E402
from tests.test_g11_merge_failed_tick import ev, kvl, tick  # noqa: E402
from tests.test_g11_merge_failed_tick import row4 as _row4  # noqa: E402


def row4(**kw):
    """the shared fixture with owner == builder (row 2191 AP3 enforces it; the shared fixture has owner "o", builder "dev-a")"""
    return _row4(**dict({"owner": "dev-a"}, **kw))


def row(stage, **kw):
    return dict({"row": 1, "stage": stage, "stage_numbering": 2, "title": "t"}, **kw)


class BackMove(unittest.TestCase):
    def test_back_move_forward_needs_a_done_check_one_stage_at_a_time(self):
        bogus = row(3, sub_state="bogus")
        p = bm.plan_kv("12", bogus, "6")
        self.assertEqual((p["code"], p["move"]), (2, None))
        self.assertIn("cannot be read", p["lines"][0])
        p = bm.plan_kv("12", bogus, "6", done_check="x")
        self.assertEqual((p["code"], p["move"]), (2, None))
        p = bm.plan_kv("12", row(2), "6", done_check="x")      # a skip with a text is refused
        self.assertEqual((p["code"], p["move"]), (2, None))
        self.assertIn("one stage at a time", p["lines"][0])
        p = bm.plan_kv("12", row(2), "5", done_check="x")
        self.assertEqual((p["code"], p["move"]), (2, None))
        p = bm.plan_kv("12", row(2), "3", done_check="real check c1")
        self.assertEqual((p["code"], p["move"]["to"]), (0, 3))
        for bad in ("a\nb", "a\tb", "a\x1bb", "a b"):
            p = bm.plan_kv("12", row(2), "3", done_check=bad)
            self.assertEqual((p["code"], p["move"]), (2, None), repr(bad))
            self.assertIn("one line", p["lines"][0])

    def test_a_failed_read_is_not_checked_for_that_ticket_only(self):
        class K:
            guard = object()

            def get(self, t):
                if t == "12":
                    raise kv_ledger.NotChecked("NOT CHECKED: read of ticket 12 failed: ConnectionError")
                if t == "14":
                    return ["x"], 3      # a stored row that is a list
                return row(2), 5

            def close(self):
                pass
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "cli_open", lambda name: K()), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = bm.main(["--kv", "--ticket", "12,14,13", "--to", "1"])
        self.assertEqual(rc, 2)
        self.assertIn("12", err.getvalue())
        self.assertIn("14", err.getvalue())
        self.assertIn("13", out.getvalue())      # ticket 13 is still handled (dry run line)
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(bm.plan_kv("14", ["x"], "1")["code"], 2)      # plan_kv itself never raises on a non-dict row
        self.assertEqual(bm.plan_kv("14", 5, "1")["code"], 2)


class MergeFailed(unittest.TestCase):
    def run_one(self, r, e):
        k = kvl({"1": r})
        rc, lines = tick(k, [e], "--apply")
        return rc, lines, k

    def test_merge_failed_tick_checks_time_owner_and_tokens(self):
        e = ev()
        no_time = dict(e)
        del no_time["time"]
        rc, lines, k = self.run_one(row4(), no_time)
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any("event time is missing or unreadable" in x for x in lines), lines)
        for held in (dict(hold=True), dict(stopped={"at": 1, "reason": "r", "by": "b"}), dict(work="hold")):
            rc, lines, k = self.run_one(row4(**held), ev())
            self.assertEqual((rc, k.bucket.updates), (2, []), held)
            self.assertTrue(any("held or stopped" in x for x in lines), lines)
        rc, lines, k = self.run_one(row4(owner=["o"]), ev())
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any("owner is not a name" in x for x in lines), lines)
        for rid in ("r\nREFUSED x", {"a": 1}, "", True, None, "a\tb"):
            rc, lines, k = self.run_one(row4(), ev(run_id=7, **{}) | {"run_id": rid})
            self.assertEqual((rc, k.bucket.updates), (2, []), repr(rid))
            self.assertTrue(any("run_id" in x for x in lines), lines)

    def test_merge_failed_tick_enforces_owner_equals_builder(self):
        rc, lines, k = self.run_one(row4(), ev())      # owner == builder: moves
        self.assertEqual((rc, k.bucket.updates), (0, ["1"]))
        rc, lines, k = self.run_one(row4(owner="o"), ev())      # owner is not the builder: refused
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any("is not its builder" in x for x in lines), lines)
        r = row4()
        del r["owner"]      # no owner field: NOT CHECKED, never applied
        rc, lines, k = self.run_one(r, ev())
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any("owner==builder NOT CHECKED" in x for x in lines), lines)
        r = row4()
        del r["builder"]      # no builder field: NOT CHECKED, never applied
        rc, lines, k = self.run_one(r, ev())
        self.assertEqual((rc, k.bucket.updates), (2, []))
        self.assertTrue(any("owner==builder NOT CHECKED" in x for x in lines), lines)
        for blank in ("", " ", None):
            rc, lines, k = self.run_one(row4(builder=blank), ev())
            self.assertEqual((rc, k.bucket.updates), (2, []), repr(blank))

    def test_reentry_tick_reads_a_bad_stop_time_as_a_bad_row(self):
        def stop(at):
            return {"1": {"row": 1, "stage": 1, "stage_numbering": 2, "stopped": {"at": at, "reason": "r", "by": "b"}}}
        for at in (json.loads("1e400"), float("nan"), "5", True, None, [1]):
            stops, lines = reentry_tick.stops_of_rows(stop(at))
            self.assertEqual((stops, len(lines)), ([], 1), repr(at))
        self.assertEqual(reentry_tick.stops_of_rows(stop(5))[0], [("1", 5)])


class FakeKv:
    """rows(), get(), move(): records the if_rev of every move; the row can be changed between the plan read and the write."""
    guard = object()

    def __init__(self, rows, change=None):
        self.r, self.revs, self.moves, self.change = dict(rows), {t: 7 for t in rows}, [], change

    def rows(self):
        return {t: dict(v) for t, v in self.r.items()}

    def get(self, t):
        return (dict(self.r[t], title="changed") if self.change else dict(self.r[t])), self.revs[t]

    def move(self, t, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=None, allow_hashless=False):
        self.moves.append((t, step, if_rev))
        return dict(ticket=t, frm=0, to=step, sub=None, applied=True, rev=9)


class Callers(unittest.TestCase):
    def test_callers_pass_the_if_rev_they_read(self):
        kv = {"1": {"row": 1, "stage": 2, "stage_numbering": 2}}
        k = FakeKv(kv)
        code, lines = cutover.run_kv(k, [{"ticket": "1", "title": "a"}], apply=True)
        self.assertEqual(k.moves, [("1", 0, 7)], lines)
        items = seed_stage.load_items([{"type": "Issue", "status": "2 Build", "content": {"repository": seed_stage.PLAN_REPO, "number": 1}}])
        k = FakeKv({"1": {"row": 1, "stage": 0, "stage_numbering": 2}})
        code, out = seed_stage.run_kv(k, items, apply=True)
        self.assertEqual(k.moves, [("1", 2, 7)], out)
        # a row that changed between the plan read and the write is NOT CHECKED and is not written
        k = FakeKv(kv, change=True)
        code, lines = cutover.run_kv(k, [{"ticket": "1", "title": "a"}], apply=True)
        self.assertEqual(k.moves, [])
        self.assertTrue(any("changed since the read" in x for x in lines), lines)
        k = FakeKv({"1": {"row": 1, "stage": 0, "stage_numbering": 2}}, change=True)
        code, out = seed_stage.run_kv(k, items, apply=True)
        self.assertEqual(k.moves, [])
        self.assertEqual(out["not_checked"][0][0], "1")


class Normal(unittest.TestCase):
    def test_normal_moves_still_apply_2191(self):
        p = bm.plan_kv("12", row(2), "3", done_check="c1")
        self.assertEqual((p["code"], p["move"]["to"], p["move"]["changed"]), (0, 3, True))
        self.assertIn("c1", p["move"]["reason"])
        self.assertEqual(bm.plan_kv("12", row(5), "2")["code"], 0)      # a back move needs no done-check
        k = kvl({"1": row4()})
        rc, lines = tick(k, [ev(run_id=55)], "--apply")
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["sub_state"]), (0, ["1"], "rework"))
        self.assertEqual(reentry_tick.stops_of_rows({"1": {"row": 1, "stage": 1, "stage_numbering": 2, "stopped": {"at": 5, "reason": "r", "by": "b"}}})[0], [("1", 5)])


if __name__ == "__main__":
    unittest.main()
