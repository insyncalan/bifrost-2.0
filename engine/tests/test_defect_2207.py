"""Row 2207: every KVLedger.move that changes the KV stage also writes `entered` (the move's time, whole seconds) in the same guarded compare-and-set write.
Real KVLedger on a fake bucket and a fake guard; the clock is injected (no wall clock); nothing live."""
import asyncio
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import back_move, kv_ledger  # noqa: E402
import sweep_tick  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

T0, T1, T2 = 1796600000, 1796600100, 1796600200
HORIZON = 1796700000
FUTURE = HORIZON + 1


class Entry:
    def __init__(self, v, rev):
        self.value, self.revision = json.dumps(v).encode(), rev


class FakeBucket:
    def __init__(self, rows):
        self.rows = dict(rows)

    async def keys(self):
        return list(self.rows)

    async def get(self, k):
        return Entry(self.rows[k], 7)


class FakeGuard:
    def __init__(self, refuse=None):
        self.writes, self.refuse = [], refuse

    async def write(self, b, key, new, **kw):
        if self.refuse:
            raise kv_ledger.NotChecked(self.refuse)
        self.writes.append((key, new, kw))
        b.rows[key] = new
        return 8


def row(stage, **kw):
    return dict({"row": 1, "stage": stage, "stage_numbering": 2, "title": "t", "release": "", "owner": "", "pr": None, "hold": "", "ts": 5, "entered": 5}, **kw)


def kvl_of(stored, clock=T1, guard=None):
    g = guard or FakeGuard()
    k = with_fake_sender(kv_ledger.KVLedger(FakeBucket({"1": stored}), g, by="t", loop=asyncio.new_event_loop()))
    k.clock, k.horizon = (lambda: clock), (lambda: HORIZON)     # set as attributes, so on a KVLedger without the clock kwarg the tests fail on their assertions, not on a TypeError
    return k, g


class T(unittest.TestCase):
    def test_every_stage_move_writes_the_stage_entry_time(self):
        for frm, to, when in ((1, "2", T0), (2, "1", T1), (2, "5", T2)):
            k, g = kvl_of(row(frm, ready_hash="a" * 64), clock=when)
            r = k.move("1", to, "t", "why", apply=True)
            self.assertTrue(r["applied"])
            self.assertEqual(len(g.writes), 1, (frm, to))
            key, new, kw = g.writes[0]
            self.assertEqual((new["stage"], new["entered"]), (int(to), when))
            self.assertEqual(kw["last"], 7)          # the same compare-and-set write
            k2 = k.move("1", to, "t", "again", apply=True)      # a second identical write changes nothing
            self.assertFalse(k2["applied"])
            self.assertEqual(len(g.writes), 1)
            self.assertEqual(g.writes[0][1]["entered"], when)
        # the back_move path goes through KVLedger.move: it carries entered too
        k, g = kvl_of(row(2), clock=T2)
        code, lines = back_move.run_kv(k, "1", "1", apply=True, event_id="e1")
        self.assertEqual(code, 0, lines)
        self.assertEqual(g.writes[0][1]["entered"], T2)
        self.assertEqual(g.writes[0][1][back_move.KEY_FIELD], back_move.move_key("1", 2, 1, "e1"))

    def test_a_failed_or_refused_move_writes_no_field(self):
        before = row(2)
        # guard refuses
        k, g = kvl_of(dict(before), clock=T2, guard=FakeGuard(refuse="NOT CHECKED: the guard refused"))
        with self.assertRaises(kv_ledger.NotChecked):
            k.move("1", "5", "t", "why", apply=True)
        self.assertEqual(k.b.rows["1"], before)
        # stale revision
        k, g = kvl_of(dict(before), clock=T2)
        with self.assertRaises(kv_ledger.NotChecked):
            k.move("1", "5", "t", "why", apply=True, if_rev=99)
        self.assertEqual((g.writes, k.b.rows["1"]), ([], before))
        # refused back move (engine stage 5 does not go to 1)
        k, g = kvl_of(row(5, entered=T0), clock=T2)
        code, _ = back_move.run_kv(k, "1", "1", apply=True)
        self.assertEqual((code, g.writes, k.b.rows["1"]["entered"]), (1, [], T0))
        # dry run, same stage: nothing
        k, g = kvl_of(dict(before), clock=T2)
        k.move("1", "5", "t", "dry")
        self.assertEqual((g.writes, k.b.rows["1"]), ([], before))

    def test_a_hostile_clock_is_not_checked_and_no_move(self):
        for bad in (None, "", FUTURE, "1796600100", 1796600100.5, True, 0):
            k, g = kvl_of(row(2), clock=bad)
            with self.assertRaises(kv_ledger.NotChecked) as c:
                k.move("1", "5", "t", "why", apply=True)
            self.assertIn("NOT CHECKED", str(c.exception))
            self.assertEqual((g.writes, k.b.rows["1"]["stage"]), ([], 2), bad)
        # a clock that raises
        k, g = kvl_of(row(2))
        k.clock = lambda: 1 / 0
        with self.assertRaises(kv_ledger.NotChecked):
            k.move("1", "5", "t", "why", apply=True)
        self.assertEqual(g.writes, [])
        # through back_move: NOT CHECKED line, nothing written
        k, g = kvl_of(row(2), clock=None)
        code, lines = back_move.run_kv(k, "1", "1", apply=True)
        self.assertEqual((code, g.writes), (2, []), lines)
        self.assertIn("NOT CHECKED", lines[0])

    def test_the_guard_is_called_as_before_and_a_rejection_is_reported(self):
        k, g = kvl_of(row(1), clock=T1)
        k.move("1", "2", "pickup", "r", apply=True, fields={"entry_head": "a" * 40})
        self.assertEqual(len(g.writes), 1)
        key, new, kw = g.writes[0]
        self.assertEqual((key, kw["cmd"], kw["mode"], kw["by"], kw["last"]), ("1", "pickup", "update", "t", 7))
        self.assertEqual((new["entry_head"], new["entered"]), ("a" * 40, 5))      # the move to Build sends fields exactly {entry_head} (Dum-E rule): entered is not sent with it, the row keeps its own until the entered op sets it
        # a guard that rejects the extra field: NOT CHECKED with the guard's words, row unchanged, no retry without the field
        k, g = kvl_of(row(1), clock=T1, guard=FakeGuard(refuse="NOT CHECKED: guard says no field entered"))
        with self.assertRaises(kv_ledger.NotChecked) as c:
            k.move("1", "2", "t", "r", apply=True)
        self.assertIn("guard says no field entered", str(c.exception))
        self.assertEqual(k.b.rows["1"]["stage"], 1)

    def test_the_field_is_read_back_and_a_same_stage_write_keeps_it(self):
        k, g = kvl_of(row(1), clock=T1)
        k.move("1", "2", "t", "r", apply=True)
        stored = k.get("1")[0]
        tk, nc = sweep_tick.tickets_from_rows({"1": stored})
        self.assertEqual(tk["1"]["entered"], T1)     # the reader's own function
        # a same-stage rewrite of other fields (set_p_rank, and a move to the same stage) leaves it unchanged
        k2 = with_fake_sender(kv_ledger.KVLedger(k.b, g, by="t", loop=asyncio.new_event_loop()))
        k2.clock, k2.horizon = (lambda: T2), (lambda: HORIZON)
        k2.set_p_rank("1", p="P1", apply=True)
        self.assertEqual(k2.get("1")[0]["entered"], T1)
        self.assertFalse(k2.move("1", "2", "t", "same", apply=True, fields={"back_move_key": "k"})["applied"])
        self.assertEqual(k2.get("1")[0]["entered"], T1)
        # a sub_state-only change keeps the stage entry too
        k3, g3 = kvl_of(row(3, sub_state="qa", entered=T0), clock=T2)
        k3.move("1", "4R", "t", "r", apply=True)
        self.assertEqual((g3.writes[0][1]["stage"], g3.writes[0][1]["entered"]), (4, T2))
        k4, g4 = kvl_of(row(4, sub_state="ready_to_merge", entered=T0), clock=T2)
        k4.move("1", "4R", "t", "r", apply=True)
        self.assertEqual((g4.writes[0][1]["sub_state"], g4.writes[0][1]["entered"]), ("rework", T0))

    def test_no_reader_is_edited_and_old_tests_pass_unedited(self):
        # stable, behaviour only (no git, no main): the modules import, a stage change writes entered, a same-stage write does not
        self.assertTrue(callable(kv_ledger.KVLedger.move) and callable(back_move.run_kv) and callable(sweep_tick.tickets_from_rows))
        k, g = kvl_of(row(2, entered=T0), clock=T2)
        k.move("1", "5", "t", "r", apply=True)
        self.assertEqual(g.writes[0][1]["entered"], T2)
        k, g = kvl_of(row(2, entered=T0), clock=T2)
        k.move("1", "2", "t", "r", apply=True, fields={"back_move_key": "k"})
        self.assertEqual(g.writes, [])
        k, g = kvl_of(row(2, entered=T0), clock=T2)
        self.assertEqual(k.set_p_rank("1", p="P1", apply=True)["applied"], True)
        self.assertEqual(g.writes[0][1]["entered"], T0)

    def test_a_dry_run_returns_the_plan_whatever_the_clock(self):
        for bad in (None, "", FUTURE, 0, True):
            k, g = kvl_of(row(2), clock=bad)
            r = k.move("1", "5", "t", "dry")
            self.assertEqual((r["frm"], r["to"], r["applied"], r["rev"]), (2, 5, False, None), bad)
            self.assertEqual((g.writes, k.b.rows["1"]["entered"]), ([], 5))
        k, g = kvl_of(row(2), clock=T2)
        k.clock = lambda: 1 / 0
        self.assertFalse(k.move("1", "5", "t", "dry")["applied"])


if __name__ == "__main__":
    unittest.main()
