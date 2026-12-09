"""No shadow: merge_event writes the KV, never sqlite; the live tick runs live=True; drift_daily --apply writes the KV. Fake bucket under the real KVLedger and guard.write; nothing real is opened."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import db, kv_ledger, merge_event as me  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import drift_daily as dd  # noqa: E402
import merge_tick  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

SHA = "a" * 40
HEAD = "c" * 40
TIME = "2026-12-01T10:00:00+00:00"


def col(ticket="1", pr=7, sha=SHA, by="mergify[bot]", outside=False):
    return {"event_id": "m%d" % pr, "source": "github", "source_id": "pr:%d:merged:%s" % (pr, sha), "name": "MERGED", "ticket": ticket, "pr": pr, "evidence": sha, "actor": by, "time": TIME, "head_sha": HEAD, "result": "pass", "outside_pipeline": outside}


def krow(stage=4, sub="ready_to_merge", pr=7, **k):
    r = dict(row=1, stage=stage, pr=pr, title="t", owner="o", stage_numbering=2)
    if sub:
        r["sub_state"] = sub
    return dict(r, **k)


def boom(*a, **k):
    raise AssertionError("sqlite touched")


class KvWrite(unittest.TestCase):
    def test_a_merge_is_one_compare_and_set_write_of_stage_7_and_gh_state_and_sqlite_is_never_opened(self):
        k = fk.kvl({"1": krow()})
        with mock.patch.object(sqlite3, "connect", boom):
            rep = me.kv_merge_tick(k, [col()])
        r = k.bucket.row("1")
        self.assertEqual((rep["writes"], rep["not_checked"], rep["shadow"]), (1, [], False))
        self.assertEqual((r["stage"], "sub_state" in r, k.bucket.updates), (5, False, ["1"]))
        self.assertEqual((r["gh_state"]["pr_state"], r["gh_state"]["merge_sha"], r["gh_state"]["pr"]), ("merged", SHA, 7))

    def test_the_same_merge_twice_writes_once_by_the_row_and_by_done(self):
        k = fk.kvl({"1": krow()})
        me.kv_merge_tick(k, [col()])
        rev = k.bucket.rev
        again = me.kv_merge_tick(k, [col()])
        self.assertEqual((again["writes"], again["not_checked"], k.bucket.rev, again["events"], again["checked"]), (0, [], rev, [], []))
        self.assertEqual(me.kv_done(k.rows()), {("1", SHA), ("1", 7, "2026-12-01T10:00:00Z", SHA)})      # the old pair plus the merge_event marker of the row
        # the writer alone: a merged row is a no-op, applied False, not counted as a write
        w = me.kv_writer(k)
        env = me.drive_collector_merges([col()])["events"][0]
        self.assertEqual(w(env)["applied"], False)
        self.assertEqual(k.bucket.rev, rev)

    def test_a_numbering_2_row_is_refused_listed_not_raised_and_not_written(self):
        k = fk.kvl({"1": krow(stage=4, stage_numbering=2)})
        rep = me.kv_merge_tick(k, [col()])
        # row 1965: the temporary refusal is gone; the same merge of a numbering 2 row at 4 is now written to stage 5 (the evidence gate is the guard's merge_gate)
        self.assertEqual((rep["writes"], len(rep["not_checked"]), k.bucket.updates, k.bucket.row("1")["stage"]), (1, 0, ["1"], 5))
        self.assertEqual(k.bucket.row("1")["stage_numbering"], 2)
        self.assertEqual(rep["checked"], [("1", SHA)])         # in done: not retried

    def test_a_stage_the_table_cannot_take_is_refused_and_a_hand_merge_from_2_is_taken(self):
        k = fk.kvl({"1": krow(stage=2, sub=None), "2": krow(stage=2, sub=None, pr=8), "3": krow(stage=0, sub=None, pr=9)})
        rep = me.kv_merge_tick(k, [col("1"), col("2", pr=8, sha="b" * 40, by="human", outside=True), col("3", pr=9, sha="d" * 40, by="human", outside=True)])
        self.assertEqual((rep["writes"], len(rep["not_checked"])), (1, 2))
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("2")["stage"], k.bucket.row("3")["stage"]), (2, 5, 0))

    def test_a_pr_that_is_not_the_rows_and_a_missing_row_are_listed(self):
        k = fk.kvl({"1": krow(pr=99)})
        rep = me.kv_merge_tick(k, [col("1"), col("5", pr=8, sha="b" * 40)])
        self.assertEqual((rep["writes"], len(rep["not_checked"]), k.bucket.updates), (0, 2, []))
        self.assertTrue(any("does not name this row" in x["why"] for x in rep["not_checked"]))
        self.assertTrue(any("no row" in x["why"] for x in rep["not_checked"]))

    def test_a_row_that_changes_between_read_and_write_is_listed_not_overwritten(self):
        k = fk.kvl({"1": krow()})
        def other(key):
            k.bucket.d[key] = (json.dumps(dict(krow(), owner="someone else")).encode(), k.bucket.d[key][1] + 50)
        k.bucket.before_update = other
        rep = me.kv_merge_tick(k, [col()])
        self.assertEqual((rep["writes"], len(rep["not_checked"]), k.bucket.updates), (0, 1, []))
        self.assertEqual((k.bucket.row("1")["owner"], k.bucket.row("1")["stage"]), ("someone else", 4))
        self.assertIn("WrongLast", rep["not_checked"][0]["why"])

    def test_a_guard_refusal_is_listed_not_raised(self):
        k = fk.kvl({"1": krow()})
        async def refuse(*a, **kw):
            raise fk.ledger_guard.Stage7GateRefused("the stage 7 gate is not met")
        k.guard = mock.Mock(write=refuse)
        rep = me.kv_merge_tick(k, [col()])
        self.assertEqual((rep["writes"], len(rep["not_checked"])), (0, 1))
        self.assertIn("Stage7GateRefused", rep["not_checked"][0]["why"])

    def test_live_with_no_writer_is_refused_and_shadow_is_the_test_hook_only(self):
        with self.assertRaises(me.DriverError):
            me.kv_merge_tick(None, [col()])
        k = fk.kvl({"1": krow()})
        sh = me.kv_merge_tick(k, [col()], shadow=True)
        self.assertEqual((sh["shadow"], sh["writes"], len(sh["events"]), k.bucket.updates), (True, 0, 1, []))
        for bad in ("true", 1, None, False):      # only exactly True is shadow: anything else writes
            k2 = fk.kvl({"1": krow()})
            self.assertEqual((me.kv_merge_tick(k2, [col()], shadow=bad)["writes"], k2.bucket.updates), (1, ["1"]))

    def test_a_writer_that_says_applied_false_is_not_counted_as_a_write(self):
        r = me.drive_merge_events([{"pr": 7, "sha": SHA, "merged_by": "b", "ts": 5, "outside_pipeline": False, "title": None}], lambda e: {"ticket": "1"}, live=True, write=lambda env: {"applied": False})
        self.assertEqual((r["writes"], len(r["checked"])), (0, 1))

    def test_the_writer_never_uses_put_or_create(self):
        src = Path(me.__file__).read_text()
        body = src[src.index("def kv_writer"):src.index("def kv_done")]
        self.assertNotIn("mode=\"put\"", body)
        self.assertNotIn(".put(", body)
        self.assertIn("kvl.send_stage(", body)      # row 2276: the write is one Dum-E request (if_rev = the revision read), no guard.write
        self.assertIn(", rev, cmd,", body)


class MergeMarker(unittest.TestCase):
    """Row 1886 marker A: the top-level KV field merge_event {pr, merged_at, sha}, written in the SAME guarded write as the move to Merged, never cleared.
    The fake bucket runs the real tower-ref ledger_guard.write, which has NO field whitelist (any top-level key passes), like the live guard: a fake that rejects unknown keys is NOT used here."""

    AT = "2026-12-01T10:00:00Z"

    def send_back(self, k, t="1", stage=2):
        r = k.bucket.row(t)
        r["stage"] = stage      # by hand: a numbering-1 stage, every other key kept (as kv_ledger.plan_move keeps them)
        r.pop("sub_state", None)
        k.bucket.d[t] = (json.dumps(r).encode(), k.bucket.rev + 1)
        k.bucket.rev += 1

    def test_the_marker_is_written_with_the_move_pr_merged_at_sha(self):
        k = fk.kvl({"1": krow()})
        me.kv_merge_tick(k, [col()])
        r = k.bucket.row("1")
        self.assertEqual((r["stage"], r["merge_event"]), (5, {"pr": 7, "merged_at": self.AT, "sha": SHA}))
        self.assertEqual(k.bucket.updates, ["1"])      # one write: the move and the marker together

    def test_a_hand_merge_with_no_sha_on_the_row_writes_the_marker_too(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})      # no gh_state.merge_sha on the row
        rep = me.kv_merge_tick(k, [col(by="human", outside=True)])
        r = k.bucket.row("1")
        self.assertEqual((rep["writes"], r["stage"], r["merge_event"]["pr"], r["merge_event"]["merged_at"]), (1, 5, 7, self.AT))
        self.assertEqual(r["merge_event"]["sha"], SHA)

    def test_a_row_merged_then_sent_back_to_2_keeps_the_marker_and_a_second_offer_writes_nothing(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})
        me.kv_merge_tick(k, [col(by="human", outside=True)])
        self.send_back(k)
        before, rev = k.bucket.row("1"), k.bucket.rev
        self.assertEqual((before["stage"], before["merge_event"]["pr"]), (2, 7))      # never cleared
        again = me.kv_merge_tick(k, [col(by="human", outside=True)])
        self.assertEqual((again["writes"], again["not_checked"], again["events"], k.bucket.rev, k.bucket.row("1")), (0, [], [], rev, before))
        env = me.drive_collector_merges([col(by="human", outside=True)])["events"][0]
        self.assertEqual(me.kv_plan(before, env, me.back_move.load_rules()), (None, ["already recorded: no change"]))
        self.assertEqual(me.kv_writer(k)(env), {"applied": False, "rev": None, "notes": ["already recorded: no change"]})
        self.assertEqual(k.bucket.rev, rev)

    def test_the_real_plan_move_send_back_keeps_the_marker(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})
        me.kv_merge_tick(k, [col(by="human", outside=True)])
        mv = kv_ledger.plan_move(k.bucket.row("1"), "1", "2")      # the ledger's own send-back step
        self.assertEqual((mv["changed"], mv["new"]["stage"], mv["new"]["merge_event"]), (True, 2, {"pr": 7, "merged_at": self.AT, "sha": SHA}))

    def test_a_rework_merge_with_a_new_pr_after_the_send_back_still_writes_and_replaces_the_marker(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})
        me.kv_merge_tick(k, [col(by="human", outside=True)])
        self.send_back(k)
        later = "2026-12-01T11:00:00+00:00"
        ev = dict(col(pr=8, sha="b" * 40, by="human", outside=True), time=later)
        k.bucket.d["1"] = (json.dumps(dict(k.bucket.row("1"), pr=8)).encode(), k.bucket.rev + 1)      # the row now names the rework PR
        k.bucket.rev += 1
        rep = me.kv_merge_tick(k, [ev])
        r = k.bucket.row("1")
        self.assertEqual((rep["writes"], rep["not_checked"], r["stage"]), (1, [], 5))
        self.assertEqual(r["merge_event"], {"pr": 8, "merged_at": "2026-12-01T11:00:00Z", "sha": "b" * 40})

    def test_same_ticket_and_pr_with_a_different_merged_at_is_a_new_identity(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})
        me.kv_merge_tick(k, [col(by="human", outside=True)])
        self.send_back(k)
        ev = dict(col(by="human", outside=True), time="2026-12-01T12:00:00+00:00")
        rep = me.kv_merge_tick(k, [ev])
        self.assertEqual((rep["writes"], k.bucket.row("1")["merge_event"]["merged_at"]), (1, "2026-12-01T12:00:00Z"))

    def test_same_pr_and_merged_at_with_a_different_sha_is_a_new_identity(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})
        me.kv_merge_tick(k, [col(by="human", outside=True)])
        self.send_back(k)
        rep = me.kv_merge_tick(k, [col(sha="b" * 40, by="human", outside=True)])
        self.assertEqual((rep["writes"], k.bucket.row("1")["merge_event"]["sha"]), (1, "b" * 40))

    def test_a_marker_or_event_with_no_sha_matches_on_pr_and_merged_at(self):
        self.assertTrue(me.same_identity((7, "t", None), (7, "t", SHA)))
        self.assertTrue(me.same_identity((7, "t", SHA), (7, "t", None)))
        self.assertFalse(me.same_identity((7, "t", SHA), (7, "t", "b" * 40)))
        self.assertFalse(me.same_identity((7, "t", None), (8, "t", None)))
        self.assertFalse(me.same_identity((7, "t", None), (7, "u", None)))

    def test_kv_done_reads_the_marker_at_any_stage_and_a_row_with_no_marker_is_as_before(self):
        rows = {"1": krow(stage=2, sub=None, merge_event={"pr": 7, "merged_at": self.AT, "sha": None}), "2": krow(stage=4), "3": krow(stage=5, sub=None, gh_state={"merge_sha": SHA})}
        self.assertEqual(me.kv_done(rows), {("1", 7, self.AT, None), ("3", SHA)})
        self.assertTrue(me.marker_recorded(me.kv_done(rows), "1", 7, self.AT, SHA))
        self.assertFalse(me.marker_recorded(me.kv_done(rows), "1", 8, self.AT, SHA))
        self.assertFalse(me.marker_recorded(me.kv_done(rows), "2", 7, self.AT, SHA))

    def test_a_row_with_no_marker_is_written_as_before_when_the_offer_is_new(self):
        k = fk.kvl({"1": krow(stage=2, sub=None)})
        rep = me.kv_merge_tick(k, [col(by="human", outside=True)])
        self.assertEqual(rep["writes"], 1)
        self.assertNotIn("merge_event", krow())


class Stage7Gate(unittest.TestCase):
    """The tower stage 7 gate is live only when the bucket is wrapped in ledger_guard.GuardedKV (a plain Bucket skips it)."""

    def kvl(self, row):
        b = fk.Bucket({"1": row})
        k = with_fake_sender(kv_ledger.KVLedger(fk.ledger_guard.GuardedKV(b), fk.ledger_guard, by="t"))
        k.bucket = b
        return k

    def run_tick(self, k, reads):
        with tempfile.TemporaryDirectory() as d:
            ks = os.path.join(d, "keeper.json")
            Path(ks).write_text(json.dumps({"reads": {"by_cid": reads}, "closed_prs": {}}))
            with mock.patch.object(fk.ledger_guard, "KEEPER_STATE", ks), mock.patch.object(fk.ledger_guard, "wo_reads", lambda pr, path=None: []), mock.patch.object(fk.ledger_guard, "LOG", os.path.join(d, "l.log")), mock.patch.object(fk.ledger_guard, "KEYLOG", os.path.join(d, "k.log")):
                return me.kv_merge_tick(k, [col()])

    def test_a_merge_without_tests_and_read_evidence_writes_nothing_and_with_it_writes_once(self):
        bare = krow()      # engine stage 4 (Ready to Merge), numbering 2 = KV 4 + ready_to_merge
        k = self.kvl(dict(bare))
        rep = self.run_tick(k, {})
        self.assertEqual((rep["writes"], len(rep["not_checked"]), k.bucket.updates, k.bucket.row("1")), (0, 1, [], bare))
        self.assertIn("Stage7GateRefused", rep["not_checked"][0]["why"])
        full = dict(bare, gh_state=dict(pr=7, head_sha=HEAD, checks={"runs": [["Tests passed", "success", 1]]}))
        k = self.kvl(full)
        rep = self.run_tick(k, {"3": [[7, HEAD[:8], "APPROVE"]]})
        self.assertEqual((rep["writes"], rep["not_checked"], k.bucket.updates), (1, [], ["1"]))
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("1")["gh_state"]["pr_state"]), (5, "merged"))


class DriftApply(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db = os.path.join(self.d.name, "l.db")
        db.migrate(db.connect(self.db)).close()
        self.board = os.path.join(self.d.name, "b.json")
        Path(self.board).write_text("[]")
        self.merged = os.path.join(self.d.name, "m.json")
        Path(self.merged).write_text(json.dumps([{"ticket": "1", "pr": 7, "sha": SHA, "merged_by": "mergify[bot]", "ts": 1_800_000_000, "title": None, "approvals": {}}]))
        self.k = fk.kvl({"1": krow()})

    def go(self, *a, opener=None):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(kv_ledger, "open_live", opener or (lambda by, wo_dir=None: with_fake_sender(kv_ledger.KVLedger(self.k.bucket, self.k.guard, by=by)))):
            code = dd.main(["--db", self.db, "--day", "2026-11-30", "--board-json", self.board, "--merged-json", self.merged, *a])
        return code, out.getvalue()

    def test_apply_writes_the_kv_and_not_sqlite_and_a_second_apply_writes_0(self):
        pre = Path(self.db).read_bytes()
        code, line = self.go()
        self.assertEqual((code, self.k.bucket.updates), (0, []))
        self.assertIn("merged=1 merge_written=0", line)
        code, line = self.go("--apply")
        self.assertIn("merged=1 merge_written=1", line)
        self.assertEqual(self.k.bucket.row("1")["stage"], 5)
        con = db.connect(self.db)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE kind IN ('MERGED','MERGED_EXTERNAL')").fetchone()[0], 0)
        con.close()
        code, line = self.go("--apply")
        self.assertIn("merged=0 merge_written=0", line)
        self.assertEqual(self.k.bucket.updates, ["1"])

    def test_apply_with_no_kv_is_one_line_exit_2_and_nothing_written(self):
        pre = Path(self.db).read_bytes()
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, line = self.go("--apply", opener=mock.Mock(side_effect=kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test")))
        self.assertEqual((code, line, Path(self.db).read_bytes() == pre, self.k.bucket.updates), (2, "", True, []))
        self.assertIn("live KV not reachable", err.getvalue())

    def test_merge_step_apply_without_a_kv_is_refused(self):
        con = db.migrate(db.connect())
        with self.assertRaises(me.DriverError):
            dd.merge_step(con, [{"ticket": "1", "pr": 7, "sha": SHA, "merged_by": "x", "ts": 5}], True, 1)

    def test_the_apply_path_has_no_sqlite_merge_writer(self):
        src = Path(dd.__file__).read_text()
        self.assertNotIn("ledger_writer", src)


class Tick(unittest.TestCase):
    def test_the_tool_writes_live_and_lists_a_refusal_and_exits_2(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = os.path.join(d.name, "e.json")
        Path(f).write_text(json.dumps([col("1"), col("2", pr=8, sha="b" * 40), col("3", pr=9, sha="d" * 40, by="human", outside=True)]))      # row 1965: the third is a hand merge of a row at stage 0, still refused, so the refusal list and exit 2 stay covered
        k = fk.kvl({"1": krow(), "2": krow(stage=4, stage_numbering=2, pr=8), "3": krow(stage=0, sub=None, pr=9)})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(sqlite3, "connect", boom):
            rc = merge_tick.main(["--kv", "--events", f], opener=lambda by: k)
        self.assertEqual(rc, 2)
        # row 1965: the numbering 2 row is written to stage 5 (no longer a refusal); the only refusal left is the stage 0 hand merge
        self.assertEqual(out.getvalue().splitlines()[0], "merge tick written=2 checked=2 ignored=0 not_checked=1")
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("2")["stage"], k.bucket.row("3")["stage"]), (5, 5, 0))

    def test_no_kv_and_db_with_kv_are_refused_without_a_write(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(merge_tick.main(["--kv", "--events", "x"], opener=lambda by: None), 2)
            self.assertEqual(merge_tick.main(["--kv", "--db", "x", "--events", "x"]), 2)
            self.assertEqual(merge_tick.main(["--events", "x"]), 2)


if __name__ == "__main__":
    unittest.main()
