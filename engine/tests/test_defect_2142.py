"""Row 2142: back_move.run_kv (--kv, to 1) refuses a row whose engine stage is not 2 (T10), carries an idempotency key and passes if_rev. Fake bucket under the real KVLedger and guard.write; nothing real is opened."""
import json
import unittest

from bifrost import back_move as bm
from tests import kvfake_merge as fk


def krow(stage, sub=None, **k):
    r = dict(row=1, stage=stage, pr=7, title="t", owner="o", stage_numbering=2)
    if sub:
        r["sub_state"] = sub
    return dict(r, **k)


class RunKvT10(unittest.TestCase):
    def test_run_kv_refuses_engine_3(self):
        k = fk.kvl({"1": krow(3, "qa")})
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", lines[0])
        self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 3))

    def test_run_kv_refuses_engine_4_and_4r(self):
        k = fk.kvl({"1": krow(4, "ready_to_merge"), "2": krow(4, "rework", row=2)})
        res = [bm.run_kv(k, t, "1", apply=True)[0] for t in ("1", "2")]
        self.assertEqual(res, [1, 1])
        self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"], k.bucket.row("2")["stage"]), ([], 4, 4))

    def test_run_kv_moves_engine_2_once_and_a_rerun_is_a_duplicate(self):
        k = fk.kvl({"1": krow(2)})
        code, lines = bm.run_kv(k, "1", "1", apply=True, event_id="e9")
        self.assertEqual((code, lines), (0, ["applied 1: KV stage 2 -> 1"]))
        self.assertEqual((k.bucket.row("1")["stage"], k.bucket.row("1")["back_move_key"]), (1, "1:2>1:e9"))
        rev = k.bucket.rev
        code, lines = bm.run_kv(k, "1", "1", apply=True, event_id="e9")
        self.assertEqual(code, 0)
        self.assertIn("duplicate", lines[0])
        self.assertEqual((k.bucket.rev, k.bucket.updates), (rev, ["1"]))

    def test_run_kv_refuses_a_stale_if_rev(self):
        k = fk.kvl({"1": krow(2)})
        real = k.get
        calls = []

        def get(t):
            got = real(t)
            if not calls:      # another writer changes the row after run_kv's read
                calls.append(1)
                k.bucket.rev += 1
                k.bucket.d["1"] = (json.dumps(dict(got[0], title="other")).encode(), k.bucket.rev)
            return got
        k.get = get
        code, lines = bm.run_kv(k, "1", "1", apply=True)
        self.assertEqual(code, 2)
        self.assertIn("changed since the read", lines[0])
        self.assertEqual((k.bucket.updates, k.bucket.row("1")["stage"]), ([], 2))

    def test_run_kv_keeps_pr_and_owner(self):
        k = fk.kvl({"1": krow(2)})
        self.assertEqual(bm.run_kv(k, "1", "1", apply=True)[0], 0)
        r = k.bucket.row("1")
        self.assertEqual((r["stage"], r["pr"], r["owner"]), (1, 7, "o"))

    def test_the_guard_accepts_the_back_move_key_field(self):      # the guard is tower-ref/ledger_guard.py (the reference copy of the live tower, plus the two stage_numbering patches), not the live file
        k = fk.kvl({"1": krow(2)})
        self.assertIn("tower_ref_n2_", k.guard.__file__)
        self.assertEqual(bm.run_kv(k, "1", "1", apply=True, event_id="e1")[0], 0)
        self.assertEqual((k.bucket.updates, k.bucket.row("1")["back_move_key"]), (["1"], "1:2>1:e1"))


if __name__ == "__main__":
    unittest.main()
