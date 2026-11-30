"""audit_ready --kv: the stage now comes from the KV, the ready events are NOT CHECKED (the KV holds no event bodies)."""
import asyncio
import io
import json
import os
import sys
import unittest
from unittest import mock
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tower-ref"))
import fake_kv  # noqa: E402
import ledger_guard  # noqa: E402
from bifrost import kv_ledger  # noqa: E402


def make_kvl(stages):
    b = fake_kv.FakeKV()
    loop = asyncio.new_event_loop()
    for k, s in stages.items():
        loop.run_until_complete(b.put(k, json.dumps({"row": int(k), "stage": s}).encode()))
    loop.close()
    return kv_ledger.KVLedger(b, ledger_guard, by="t")


def snapshot(kvl):
    return {t: dict(r) for t, r in kvl.rows().items()}


from bifrost import audit_ready  # noqa: E402

NC = "NOT CHECKED: the KV holds no event bodies"


class KvAudit(unittest.TestCase):
    def setUp(self):
        self.kvl = make_kvl({"1": 7, "2": 8, "3": 4, "4": 1})

    def test_stage_by_name_kv7_is_5_and_kv8_is_6(self):
        lines, _n, _rc = audit_ready.run_kv(self.kvl)
        self.assertIn("now at stage 5", [x for x in lines if x.startswith("1 ")][0])
        self.assertIn("now at stage 6", [x for x in lines if x.startswith("2 ")][0])

    def test_provisional_stage_says_provisional(self):
        lines, _n, _rc = audit_ready.run_kv(self.kvl)
        l3 = [x for x in lines if x.startswith("3 ")][0]
        self.assertIn("stage 3", l3)
        self.assertIn("provisional", l3)
        self.assertNotIn("provisional", [x for x in lines if x.startswith("4 ")][0])

    def test_every_ticket_is_not_checked_never_a_pass(self):
        lines, n, rc = audit_ready.run_kv(self.kvl)
        self.assertEqual((n, rc), (4, 2))
        self.assertEqual(len([x for x in lines if NC in x]), 4)
        self.assertFalse(any("without a body_hash" in x and x.startswith("0 ") for x in lines))

    def test_missing_row_is_not_checked(self):
        lines, n, rc = audit_ready.run_kv(self.kvl, tickets=["99"])
        self.assertEqual((n, rc), (1, 2))
        self.assertIn("no row in the KV", lines[0])

    def test_empty_kv_is_not_a_pass_it_has_nothing_read(self):
        lines, n, rc = audit_ready.run_kv(make_kvl({}))
        self.assertEqual((n, rc), (0, 2))
        self.assertIn("no tickets read", " ".join(lines))

    def test_it_never_writes_the_kv(self):
        before = snapshot(self.kvl)
        audit_ready.run_kv(self.kvl)
        self.assertEqual(snapshot(self.kvl), before)

    def test_cli_kv_says_live_kv_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), redirect_stdout(out), redirect_stderr(err):
            rc = audit_ready.main(["--kv"])
        self.assertEqual(rc, 2)
        self.assertEqual(err.getvalue().strip(), "NOT CHECKED: live KV not reachable: x")
        self.assertEqual(out.getvalue(), "")

    def test_sqlite_mode_still_needs_db(self):
        self.assertEqual(audit_ready.main([]), 2)


if __name__ == "__main__":
    unittest.main()
