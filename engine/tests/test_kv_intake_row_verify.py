"""Row 2115 gap: the stage 0 row the live intake writes (kv_intake.new_row, and feed_events --kv --apply) satisfies ledger verify I1 and I2.
AP1 row is an int, AP2 ts is whole seconds, AP3 release/owner/pr/hold are empty, AP4 a feed_events --kv --apply row has 0 violations in I1 and I2.
Fakes only (stub guard, stub KV, fake events fetch and send); the verifier is the kept live copy tower-patch/fixtures/ledger_verify.live-b6dfbd5c.py with tower-patch/ledger_verify_numbering2.patch applied in a temp dir."""
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from bifrost import kv_intake  # noqa: E402
import test_g11_feed_intake as base  # noqa: E402

TP = os.path.join(HERE, "..", "..", "tower-patch")
FIXTURE = os.path.join(TP, "fixtures", "ledger_verify.live-b6dfbd5c.py")
PATCH = os.path.join(TP, "ledger_verify_numbering2.patch")
BASE_SHA = "b6dfbd5c715348318a0ad9dd1797acec8102f791cd34e4945a48b9aa1e7fcd88"
NOW = 1796450000
KEYS = {"_keeper_prs": {"open": []}, "_keeper_rel": {"releases": []}, "_keeper_meta": {"last_ok": NOW}}

def load_verify(tmp):
    f = os.path.join(tmp, "ledger_verify.py")
    shutil.copy(FIXTURE, f)
    r = subprocess.run(["patch", "-p1", "-i", PATCH], cwd=tmp, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    sp = importlib.util.spec_from_file_location("ledger_verify_row2115_gap", f)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m

class NewRow(unittest.TestCase):
    def test_new_row_carries_the_row_number_as_an_int(self):
        row = kv_intake.new_row(base.tc("7"), "T")
        self.assertIs(type(row["row"]), int)
        self.assertEqual(row["row"], 7)
    def test_new_row_ts_is_whole_seconds_from_the_event_time(self):
        row = kv_intake.new_row(base.tc("7", time="2026-12-01T08:00:00+04:00"), "T")
        self.assertIs(type(row["ts"]), int)
        self.assertEqual(row["ts"], 1796097600)      # 2026-12-01T04:00:00Z
        self.assertEqual(kv_intake.new_row(base.tc("7", time="2026-12-01T04:00:00"), "T")["ts"], 1796097600)      # no offset: UTC
    def test_new_row_holds_release_owner_pr_hold_empty(self):
        row = kv_intake.new_row(base.tc("7"), "T")
        self.assertEqual((row["release"], row["owner"], row["pr"], row["hold"]), ("", "", None, ""))
        for k in ("release", "owner", "pr", "hold"):
            self.assertIn(k, row)

class Verified(base.Env):
    def test_a_row_made_by_feed_events_passes_ledger_verify(self):
        self.assertEqual(hashlib.sha256(open(FIXTURE, "rb").read()).hexdigest(), BASE_SHA)      # the kept live copy, unchanged
        self.assertTrue(shutil.which("patch"), "the patch binary is needed")
        rc, out, err = self.apply([base.opened(2, 7)])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(list(self.store), ["7"])
        with tempfile.TemporaryDirectory() as tmp:
            lv = load_verify(tmp)
        res = lv.check({k: v for k, v in self.store.items()}, KEYS, NOW, scope="all")
        self.assertEqual(res["total"], 1)
        self.assertEqual((res["viol"]["I1"], res["viol"]["I2"]), ([], []))

if __name__ == "__main__":
    unittest.main()
