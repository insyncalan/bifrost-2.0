"""Bifrost Defect: pickup's move to Build (ledger.correct) sent payload.fields {entry_head, entered}; the Dum-E rule (tower-patch/dume_correct_entry_head.patch, dume_queue.py:222) accepts
ONLY {entry_head: a full 40-hex sha}, so the move ended 'ledger.correct payload.fields is only {entry_head: a full 40-hex sha}'. Cause: kv_ledger.py move (line 658-659) added fields["entered"] to every sent stage change, entry_head included. Fix is in kv_ledger (tools/pickup_path.py is pinned by sha and untouched).
Made-up data, a fake sender, no network, no KV."""
import os, re, sys, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools")); sys.path.insert(0, HERE)
import pickup_path as pp  # noqa: E402
from test_tick_stage_via_dume import led, row  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402

SHA = "9aa7764a0e604a0991dce0ae777db4eaf509f799"


def dume_accepts(fields):      # the exact Dum-E rule, restated
    return isinstance(fields, dict) and set(fields) == {"entry_head"} and re.fullmatch(r"[0-9a-f]{40}", str(fields["entry_head"])) is not None


class PickupFields(unittest.TestCase):
    def run_pick(self, ticket, repo_row):
        rec = FakeStageSender(); k = led({ticket: repo_row}, rec)
        with mock.patch.object(pp, "kv_run", side_effect=lambda *a, **kw: a[12](ticket, 2, "pickup-path", "why", fields={"entry_head": SHA})):      # the default mover of run_kv
            pp.run_kv(k, [ticket], SHA, "q", {}, gate_writer=None)
        return rec.requests

    def test_move_to_build_sends_only_entry_head(self):
        for t in ("1366", "1415", "1710"):      # old clark rows (made-up bodies)
            reqs = self.run_pick(t, row(1, row=int(t), ready_hash=SHA))
            self.assertEqual(len(reqs), 1)
            f = reqs[0]["payload"]["fields"]
            self.assertEqual(f, {"entry_head": SHA}); self.assertTrue(dume_accepts(f))

    def test_default_move_still_carries_entered(self):      # other ticks are unchanged
        rec = FakeStageSender(); k = led({"1": row(2)}, rec)
        k.move("1", "3", "cmd", "why", apply=True)
        self.assertEqual(set(rec.requests[0]["payload"]["fields"]), {"entered"})
        self.assertFalse(dume_accepts(rec.requests[0]["payload"]["fields"]))

    def test_move_without_entry_head_keeps_entered(self):
        rec = FakeStageSender(); k = led({"1": row(2)}, rec)
        k.move("1", "3", "cmd", "why", apply=True)
        self.assertEqual(rec.requests[0]["payload"]["fields"], {"entered": rec.requests[0]["payload"]["fields"]["entered"]})


if __name__ == "__main__":
    unittest.main()
