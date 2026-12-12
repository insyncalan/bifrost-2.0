"""Row 2186: kv_ledger.move defects (AP1 to AP5). The guard is the pinned fixture tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py on a plain in-memory bucket (no NATS, no tower files); the real live guard is NOT CHECKED."""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

from bifrost import kv_ledger
from tests.fake_stage_sender import FakeStageSender, with_fake_sender  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "..", "..", "tower-patch", "fixtures", "ledger_guard.live-03-12-3c76e6df.py")
ROW = {"row": 12, "stage": 3, "stage_numbering": 2, "sub_state": "qa", "pr": 7, "owner": "Owner-x"}      # a row at engine stage 3; a move to "4" is stage 4 ready_to_merge


def load_guard():
    sp = importlib.util.spec_from_file_location("ledger_guard_fixture_2186", FIXTURE)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


class Entry:
    def __init__(self, value, revision):
        self.value, self.revision = value, revision


class FakeBucket:
    """The bucket calls the KVLedger and the guard make: get, keys, update (compare-and-set)."""
    def __init__(self, rows):
        self.d = {k: (json.dumps(v).encode(), 5) for k, v in rows.items()}
        self.updates = 0

    async def get(self, key):
        v, r = self.d[key]
        return Entry(v, r)

    async def keys(self):
        return list(self.d)

    async def update(self, key, data, last=None):
        if self.d[key][1] != last:
            raise RuntimeError("wrong last sequence")
        self.updates += 1
        self.d[key] = (data, last + 1)
        return last + 1

    def row(self, key="12"):
        return json.loads(self.d[key][0])


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.log = os.path.join(self.tmp, "moves.log")
        self.guard = load_guard()
        self.b = FakeBucket({"12": ROW})
        self.k = with_fake_sender(kv_ledger.KVLedger(self.b, self.guard, by="tester", log_path=self.log))
        self.addCleanup(self.k.loop.close)

    def lines(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def refused(self, **kw):
        kw.setdefault("cmd", "test-cmd")
        kw.setdefault("reason", "a reason")
        with self.assertRaises(kv_ledger.Refused, msg=repr(kw)):
            self.k.move(12, "4", apply=True, **kw)
        self.assertEqual((self.b.updates, self.b.row(), self.lines()), (0, ROW, []), repr(kw))      # nothing written, nothing logged


class Defect2186(Base):
    def test_move_validates_the_final_row_and_whitelists_fields(self):
        for v in ("5", 5.0, 6.0, True, 0.0):      # the 5 stage values that skipped the stage checks
            self.refused(fields={"stage": v})
        for key, v in (("stage_numbering", 1), ("sub_state", "rework"), ("owner", "Other"), ("rev", 1), ("hold", False), ("gate7", {"forged": 1}), ("pr", 9), ("surprise", 1)):      # key classes, one unknown
            self.refused(fields={key: v})
        self.refused(fields={"stopped": {"at": 1}})      # stopped only as None (re-entry clears it)
        self.refused(fields={"entry_head": 5})
        # the four real callers' dicts still pass (pickup_path.py, merge_failed_tick.py, reentry_tick.py, back_move.py)
        callers = [("2", {"entry_head": "a" * 40}), ("4R", {"rework_job": {"lead": "x"}}), ("4R", {"merge_failed_seen": {"at": "t"}}), ("1", {"stopped": None}), ("1", {"back_move_key": "k1"})]
        for step, fields in callers:
            b = FakeBucket({"12": dict(ROW, ready_hash="a" * 64, stage=3 if step == "4R" else (1 if step == "2" else 2), **({"stopped": {"at": 1}} if "stopped" in fields else {}))})
            k = with_fake_sender(kv_ledger.KVLedger(b, self.guard, by="tester", log_path=self.log, loop=self.k.loop))
            r = k.move(12, step, cmd="c", reason="caller reason", apply=True, fields=fields, if_rev=5)
            self.assertTrue(r["applied"], (step, fields))
            for fk, fv in fields.items():
                self.assertEqual(b.row().get(fk), fv, (step, fields))

    def test_if_rev_must_be_an_int(self):
        for v in (None, 5.0, True):
            self.refused(if_rev=v)
        r = self.k.move(12, "4", cmd="c", reason="r", apply=True, if_rev=5)
        self.assertTrue(r["applied"])

    def test_move_refuses_an_empty_or_bad_reason_or_cmd(self):
        for bad in ("", "   ", None, 5, "a\nb", "x\ty\r"):      # 6 bad values (the tab one has a carriage return)
            self.refused(reason=bad)
            self.refused(cmd=bad)
        for reason in ("re-entry of a stopped ticket", "MERGE_FAILED run 77", "BUILD_EXIT_CHECKED pass head abcd1234", "cutover to 0 Backlog"):      # reasons the callers send
            b = FakeBucket({"12": ROW})
            with_fake_sender(kv_ledger.KVLedger(b, self.guard, by="tester", log_path=self.log, loop=self.k.loop)).move(12, "4", cmd="c", reason=reason, apply=True)
            self.assertEqual(b.updates, 1, reason)

    def test_move_refuses_a_control_char_in_reason_cmd_and_a_bad_entry_head(self):
        for bad in ("c\trev\t99", "a\u2028b", "a\x0bb", "a\x0cb", "a\x85b"):
            self.refused(reason=bad)
            self.refused(cmd=bad)
        for h in ("", "  ", "a\nb", "a\tb"):
            self.refused(fields={"entry_head": h})

    def test_open_issuebody_moves_are_logged_or_refused(self):
        wo = os.path.join(self.tmp, "wo")
        os.makedirs(wo)
        shutil.copy(FIXTURE, os.path.join(wo, "ledger_guard.py"))
        with open(os.path.join(wo, "dume_store.py"), "w") as f:
            f.write("BUCKET = None\nasync def open_bucket():\n    return None, BUCKET\n")
        saved = {n: sys.modules.pop(n, None) for n in ("dume_store", "ledger_guard")}
        self.addCleanup(lambda: [sys.modules.__setitem__(n, m) if m is not None else sys.modules.pop(n, None) for n, m in saved.items()])
        self.addCleanup(lambda: sys.path.remove(wo) if wo in sys.path else None)
        sys.path.insert(0, wo)
        import dume_store
        dume_store.BUCKET = FakeBucket({"12": ROW})
        sender = FakeStageSender()
        k = kv_ledger.open_issuebody("tester", wo_dir=wo, stage_sender=sender)
        sender.bind(k)
        self.addCleanup(k.loop.close)
        r = k.move(12, "4", cmd="issuebody-test", reason="raw bucket move", apply=True, if_rev=5)
        self.assertTrue(r["applied"])
        with open(os.path.join(wo, kv_ledger.ISSUEBODY_MOVE_LOG)) as f:
            logged = f.read().splitlines()
        self.assertEqual(len(logged), 1)
        self.assertIn("issuebody-test", logged[0])
        self.assertIn("reason: raw bucket move", logged[0])

    def test_a_normal_move_is_applied_and_logged_as_today(self):
        r = self.k.move(12, "4", cmd="normal-cmd", reason="normal reason", apply=True, fields={"back_move_key": "k"}, if_rev=5)
        self.assertEqual((r["applied"], r["frm"], r["to"], r["sub"], r["rev"]), (True, 3, 4, "ready_to_merge", None))
        got = dict(self.b.row()); self.assertIsInstance(got.pop("entered"), int)   # row 2207: a stage move stamps `entered`
        self.assertEqual(got, dict(ROW, stage=4, sub_state="ready_to_merge", back_move_key="k"))
        ls = self.lines()
        self.assertEqual(len(ls), 1)
        self.assertIn("normal-cmd", ls[0])
        self.assertIn("reason: normal reason", ls[0])
        self.assertTrue(ls[0].endswith("rev 6"))

    def test_exit_tick_writer_with_no_revision_is_refused_before_any_write(self):
        """tools/exit_tick_kv.py kv_writer passes if_rev=revs.get(t): a ticket missing from revs gives None, which is now Refused (it was: no check). exit_driver.py :57 catches Exception per item, so the tick lists that one ticket as not written and goes on; kv_tickets always sets revs[t] for every ticket it returns."""
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import exit_tick_kv
        w = exit_tick_kv.kv_writer(self.k, {}, lambda item: None)
        item = {"ticket": "12", "event": {"result": "pass", "head": "a" * 40}, "job": None}
        with self.assertRaises(kv_ledger.Refused):
            w(item)
        self.assertEqual((self.b.updates, self.b.row(), self.lines()), (0, ROW, []))

    def test_the_exit_driver_lists_a_refused_write_as_not_checked_and_does_not_crash(self):
        """end to end through exit_driver.drive_exit (the tick's driver): kv_writer with no revision raises Refused, the driver turns it into a NOT CHECKED line for the ticket, writes 0, nothing is written."""
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import exit_tick_kv
        from unittest import mock
        from bifrost import exit_driver, exit_check
        head = "a" * 40
        w = exit_tick_kv.kv_writer(self.k, {}, lambda item: None)
        with mock.patch.object(exit_check, "exit_check", lambda f: {"result": "pass", "failing": []}), \
                mock.patch.object(exit_check, "build_event", lambda got: {"result": "pass", "head": head}):
            rep = exit_driver.drive_exit({"12": {"stage": exit_driver.STAGE, "builder": "x", "ready_for_qa": {"head": head}}}, lambda t: {"head": head, "ticket": "12"}, live=True, write=w)
        self.assertEqual(rep["writes"], 0, rep)
        self.assertEqual([(x["ticket"], x["why"][:35]) for x in rep["not_checked"]], [("12", "the event was not written: Refused:")], rep)
        self.assertEqual((self.b.updates, self.b.row(), self.lines()), (0, ROW, []))


if __name__ == "__main__":
    unittest.main()
