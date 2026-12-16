"""Row 1927: rework_tick --kv --apply writes the PASS move 4R -> 4 as one guarded KVLedger.move; the fail job and the queue request go to an outbox-only file (--outbox).
Fakes only: a fake KV ledger (it plans with the real kv_ledger.plan_move), a temp outbox file; no real tool, KV, wo.py, crontab or clock."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
import rework_tick as rt  # noqa: E402
import ready_fix_tick  # noqa: E402  # row 2361: open_live now gets a dume stage sender

H, OLD = "a" * 40, "b" * 40
GOOD = {"honesty": H, "named_tests": H, "affected_tests": H}
BAD = {"honesty": None, "named_tests": H, "affected_tests": H}
OLD_NUM = {"stage": 4, "sub_state": "rework", "stage_numbering": 2}
NEW_NUM = {"stage": 4, "sub_state": "rework", "stage_numbering": 2}


def facts(proofs=None, lead="lead-a"):
    return {"lead": lead, "failed_head": OLD, "fixed_head": H, "pr_files": ["a.py"], "fix_files": ["a.py"], "proofs": GOOD if proofs is None else proofs, "read_head": H}


class FakeKV:
    """rows() / failed_lines() / close() as KVLedger; move() records every call and, when it writes, changes the row the way the real plan_move says."""
    def __init__(self, rows, fail_move=False):
        self.r, self.calls, self.fail_move, self.closed = rows, [], fail_move, False

    def rows(self):
        return self.r

    def get(self, ticket):      # row 2192: the fresh row and its revision (the tick re-reads the row before it moves it)
        return (dict(self.r[ticket]), 1) if ticket in self.r else None

    def failed_lines(self):
        return []

    def close(self):
        self.closed = True

    def move(self, ticket, step, cmd, reason, apply=False, sub_state=None, fields=None, if_rev=None):
        self.calls.append(dict(ticket=ticket, step=step, apply=apply, sub_state=sub_state))
        if self.fail_move:
            raise kv_ledger.NotChecked("NOT CHECKED: the guard refused")
        p = kv_ledger.plan_move(self.r.get(ticket), ticket, step, sub_state)
        if p["changed"] and apply:
            self.r[ticket] = p["new"]
        return dict(ticket=p["ticket"], frm=p["frm"], to=p["to"], sub=p["sub"], applied=bool(p["changed"] and apply), rev=1)


def boom(*a, **k):
    raise AssertionError("opened")


class Kv(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.prs = os.path.join(self.d.name, "p.json")
        self.out = os.path.join(self.d.name, "o.db")

    def write_prs(self, d):
        with open(self.prs, "w") as f:
            json.dump(d, f)

    def main(self, kv, argv, patch_sqlite=False):
        out, err = io.StringIO(), io.StringIO()
        ctx = mock.patch.object(sqlite3, "connect", boom) if patch_sqlite else contextlib.nullcontext()
        # row 2361: fake accepts stage_sender; load_dume patched
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: kv), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *a, **k: {"status": "done"})), ctx, contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = rt.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def apply(self, kv, extra=()):
        return self.main(kv, ["--kv", "--apply", "--outbox", self.out, "--prs", self.prs] + list(extra))

    def outbox(self):
        if not os.path.exists(self.out):
            return []
        con = sqlite3.connect(self.out)
        try:
            return con.execute("SELECT ticket, kind FROM outbox ORDER BY id").fetchall()
        finally:
            con.close()

    def test_dry_writes_nothing(self):
        self.write_prs({"1": facts(), "2": facts(BAD)})
        kv = FakeKV({"1": dict(OLD_NUM), "2": dict(OLD_NUM)})
        rc, out, err = self.main(kv, ["--kv", "--outbox", self.out, "--prs", self.prs])
        self.assertEqual((rc, kv.calls, kv.r["1"], self.outbox(), os.path.exists(self.out)), (0, [], OLD_NUM, [], False))
        self.assertEqual(json.loads(out)["applied"], False)

    def test_a_pass_moves_once(self):
        self.write_prs({"1": facts(), "2": facts()})
        kv = FakeKV({"1": dict(OLD_NUM), "2": dict(NEW_NUM)})
        rc, out, err = self.apply(kv)
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([(c["ticket"], c["step"], c["apply"], c["sub_state"]) for c in kv.calls], [("1", "4", True, "ready_to_merge"), ("2", "4", True, "ready_to_merge")])
        self.assertEqual((kv.r["1"]["stage"], kv.r["1"]["sub_state"]), (4, "ready_to_merge"))
        self.assertEqual((kv.r["2"]["stage"], kv.r["2"]["sub_state"]), (4, "ready_to_merge"))
        rc, out, err = self.apply(kv)                                  # the rows are at engine 4 now: nothing to take
        self.assertEqual((rc, len(kv.calls)), (0, 2))

    def test_a_fail_keeps_4r(self):
        self.write_prs({"1": facts(BAD)})
        kv = FakeKV({"1": dict(OLD_NUM)})
        rc, out, err = self.apply(kv)
        self.assertEqual((rc, kv.calls, kv.r["1"], self.outbox()), (0, [], OLD_NUM, [("1", rt.JOB_KIND)]))
        self.apply(kv)                                                 # a rerun: the same key, still one row, no second job
        self.assertEqual(self.outbox(), [("1", rt.JOB_KIND)])
        # an open job in the KV row, and an open job row in the outbox file: held, no new row
        kv2 = FakeKV({"7": dict(OLD_NUM, rework_job={"head": H, "lead": "lead-a", "opened_at": "t", "closed_at": None})})
        self.write_prs({"7": facts(BAD)})
        rc, out, err = self.apply(kv2)
        self.assertEqual((json.loads(out)["held"], self.outbox()), (["7"], [("1", rt.JOB_KIND)]))
        con = sqlite3.connect(self.out)
        con.execute("INSERT INTO outbox (ticket, kind, payload, idem_key, created_ts, updated_ts) VALUES ('8', ?, '{\"head\": \"x\"}', 'k8', 1, 1)", (rt.JOB_KIND,))
        con.commit()
        con.close()
        self.write_prs({"8": facts(BAD)})
        rc, out, err = self.apply(FakeKV({"8": dict(OLD_NUM)}))
        self.assertEqual(json.loads(out)["held"], ["8"])
        self.assertEqual(len(self.outbox()), 2)

    def test_no_facts_or_held_never_moves(self):
        self.write_prs({"2": facts(), "3": facts()})
        kv = FakeKV({"1": dict(OLD_NUM), "2": dict(OLD_NUM, stopped={"at": "t", "reason": "r", "by": "b"}), "3": dict(OLD_NUM, work="hold")})
        rc, out, err = self.apply(kv)
        rep = json.loads(out)
        self.assertEqual((rc, kv.calls, self.outbox()), (2, [], []))
        self.assertEqual([x["ticket"] for x in rep["not_checked"]], ["1"])
        self.assertEqual(kv.r["1"], OLD_NUM)

    def test_a_failed_move_is_not_checked(self):
        self.write_prs({"1": facts()})
        kv = FakeKV({"1": dict(OLD_NUM)}, fail_move=True)
        rc, out, err = self.apply(kv)
        rep = json.loads(out)
        self.assertEqual((rc, kv.r["1"], self.outbox(), len(kv.calls)), (2, OLD_NUM, [], 1))
        self.assertTrue(rep["not_checked"] and all(x["why"].startswith("NOT CHECKED:") and x["ticket"] == "1" for x in rep["not_checked"]))
        # the move works and no queue row is written any more (row 1999): a failing writer is never reached, exit 0
        kv = FakeKV({"1": dict(OLD_NUM)})
        called = []

        def bad_writer(con, now):
            def write(item):
                called.append(item)
                raise sqlite3.OperationalError("disk")
            return write
        with mock.patch.object(rt, "outbox_writer", bad_writer):
            rc, out, err = self.apply(kv)
        rep = json.loads(out)
        self.assertEqual((rc, kv.r["1"]["sub_state"]), (0, "ready_to_merge"))
        self.assertEqual(len(rep["not_checked"]), 0)
        self.assertTrue(called == [] and self.outbox() == [])
        self.assertEqual(rep["queue"], [{"event": "MERGE_QUEUED", "ticket": "1"}])

    def test_a_move_that_is_not_applied_queues_nothing(self):
        self.write_prs({"1": facts()})
        kv = FakeKV({"1": dict(OLD_NUM)})
        kv.move = lambda ticket, step, cmd, reason, **k: dict(ticket=ticket, frm=4, to=4, sub="ready_to_merge", applied=False, rev=None)   # the row is already at the target: nothing was written
        rc, out, err = self.apply(kv)
        rep = json.loads(out)
        self.assertEqual((rc, self.outbox(), rep["queue"]), (2, [], []))
        self.assertEqual([x["ticket"] for x in rep["not_checked"]], ["1"])
        self.assertTrue(rep["not_checked"][0]["why"].startswith("NOT CHECKED:"))

    def test_refusals_stay(self):
        self.write_prs({"1": facts()})
        kv = FakeKV({"1": dict(OLD_NUM)})
        rc, out, err = self.main(kv, ["--kv", "--db", "x.db", "--apply", "--outbox", self.out, "--prs", self.prs], patch_sqlite=True)
        self.assertEqual((rc, out, err.strip(), kv.calls), (2, "", kv_ledger.REFUSAL, []))
        rc, out, err = self.main(kv, ["--kv", "--apply", "--prs", self.prs], patch_sqlite=True)      # no --outbox
        self.assertEqual((rc, out, kv.calls, kv.r["1"]), (2, "", [], OLD_NUM))
        self.assertTrue(err.startswith("NOT CHECKED:") and "--outbox" in err)
        self.assertEqual(self.outbox(), [])
        op = mock.Mock(side_effect=kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test"))     # the KV cannot be reached: exit 2, no fallback
        out_, err_ = io.StringIO(), io.StringIO()
        # row 2361: load_dume patched
        with mock.patch.object(kv_ledger, "open_live", op), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *a, **k: {"status": "done"})), mock.patch.object(sqlite3, "connect", boom), contextlib.redirect_stdout(out_), contextlib.redirect_stderr(err_):
            rc = rt.main(["--kv", "--apply", "--outbox", self.out, "--prs", self.prs])
        self.assertEqual((rc, out_.getvalue()), (2, ""))

    def test_a_pass_queues_once_after_the_move(self):
        self.write_prs({"1": facts()})
        order = []
        kv = FakeKV({"1": dict(OLD_NUM)})
        real_move, real_writer = kv.move, rt.outbox_writer

        def move(*a, **k):
            order.append("move")
            return real_move(*a, **k)

        def writer(con, now):
            put = real_writer(con, now)

            def write(item):
                order.append("row")
                return put(item)
            return write
        kv.move = move
        with mock.patch.object(rt, "outbox_writer", writer):
            rc, out, err = self.apply(kv)
        self.assertEqual((rc, order, self.outbox()), (0, ["move"], []))
        rc, out, err = self.apply(kv)                                  # a second run: the ticket is at engine 4, no new row
        self.assertEqual((rc, len(kv.calls), self.outbox()), (0, 1, []))

    def test_the_not_built_line_is_gone(self):
        self.assertFalse(hasattr(rt, "NO_APPLY_KV"))
        with open(rt.__file__) as f:
            self.assertNotIn("is not built for --kv", f.read())
        self.write_prs({"1": facts()})
        kv = FakeKV({"1": dict(OLD_NUM)})
        rc, out, err = self.main(kv, ["--kv", "--apply", "--prs", self.prs])
        self.assertNotIn("is not built for --kv", out + err)


if __name__ == "__main__":
    unittest.main()
