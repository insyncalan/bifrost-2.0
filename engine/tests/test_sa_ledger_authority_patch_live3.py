"""Row 2041 F1 (own hostile read): in the patched 03-12 write() a failed read of the old row (store error, bad JSON in the stored row) must REFUSE the write
(mode put or update, stage-less or new stage 0). Only key-not-found (a create) may go on with no old row. Run on the REAL patched 03-12 fixture."""
import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_sa_ledger_authority as base  # noqa: E402
import test_sa_ledger_authority_patch_live as live  # noqa: E402


class Raw(base.FakeRaw):
    """FakeRaw plus put and create, so an accepted write really lands in `wrote`"""

    async def put(self, key, data):
        return await self.update(key, data)

    async def create(self, key, data):
        return await self.update(key, data)


class FailingGet(Raw):
    """a KV whose get raises `exc` (a transient store error)"""

    def __init__(self, rows, exc):
        super().__init__(rows)
        self.exc = exc

    async def get(self, key):
        raise self.exc


class OldRowReadFails(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.dir = tempfile.mkdtemp()
        shutil.copy(live.FIX, os.path.join(c.dir, "ledger_guard.py"))
        subprocess.run(["patch", "-s", "-p1"], cwd=c.dir, stdin=open(live.PATCH), check=True)
        c.g = live.load(c.dir, "lg_live3")

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.dir, True)

    def go(self, raw, key, new, mode):
        b = self.g.GuardedKV(raw)
        kw = {"last": 1} if mode == "update" else {}
        try:
            asyncio.run(self.g.write(b, key, new, by="t", cmd="t", mode=mode, log_path=os.path.join(self.dir, "fix.log"), **kw))
            return None
        except Exception as e:
            return e

    def refused(self, err):
        self.assertIsInstance(err, (self.g.StageGateRefused, self.g.DirectWriteRefused), err)

    def test_a_get_raises_stageless_put_is_refused(self):
        raw = FailingGet({"10": {"stage": 3}}, RuntimeError("nats timeout"))
        self.refused(self.go(raw, "10", {"title": "x"}, "put"))
        self.assertEqual(raw.wrote, [])

    def test_b_get_raises_stageless_update_is_refused(self):
        raw = FailingGet({"10": {"stage": 3}}, RuntimeError("nats timeout"))
        self.refused(self.go(raw, "10", {"title": "x"}, "update"))
        self.assertEqual(raw.wrote, [])

    def test_c_get_raises_new_stage_0_is_refused(self):
        for mode in ("put", "update"):
            raw = FailingGet({"10": {"stage": 3}}, RuntimeError("nats timeout"))
            self.refused(self.go(raw, "10", {"stage": 0, "title": "x"}, mode))
            self.assertEqual(raw.wrote, [], mode)

    def test_d_bad_json_in_stored_row_stageless_write_is_refused(self):
        for mode in ("put", "update"):
            raw = Raw({})
            raw.rows["10"] = b"{not json"
            self.refused(self.go(raw, "10", {"title": "x"}, mode))
            self.assertEqual(raw.wrote, [], mode)

    def test_e_key_not_found_create_is_still_accepted(self):
        raw = Raw({})           # get raises KeyError: no such row
        self.assertIsNone(self.go(raw, "11", {"title": "x"}, "create"))
        self.assertEqual(raw.wrote, [("11", {"title": "x"})])
