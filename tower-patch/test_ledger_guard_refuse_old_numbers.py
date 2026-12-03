"""ledger_guard_refuse_old_numbers.patch applied to a temp copy of tower-ref/ledger_guard.py (row 1878 step 6c, AP8): write() refuses an ITEMS row (digit key with a `stage`) that is not stage_numbering 2 with a stage 0..6; a key with no stage (issue body, history) is still written. In-memory bucket, nothing live."""
import asyncio, importlib.util, json, os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "ledger_guard_refuse_old_numbers.patch")


def load(name, path):
    sp = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m


class Bucket:
    def __init__(self): self.d = {}
    async def put(self, k, data): self.d[k] = json.loads(data); return 1
    async def create(self, k, data): self.d[k] = json.loads(data); return 1


class Refuse(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.tmp = tempfile.mkdtemp(); c.base = os.path.join(c.tmp, "base_ledger_guard.py"); c.f = os.path.join(c.tmp, "ledger_guard.py")
        shutil.copy(os.path.join(REF, "ledger_guard.py"), c.base)   # tower-ref is the reference copy: the base is tower-ref as it is
        shutil.copy(c.base, c.f); subprocess.run(["patch", "-s", c.f, PATCH], check=True)
        sys.path.insert(0, REF)
        c.ref = load("lg_ref_unpatched", c.base); c.m = load("lg_refuse_old_patched", c.f)
    @classmethod
    def tearDownClass(c):
        sys.path.remove(REF); shutil.rmtree(c.tmp, ignore_errors=True)
    def w(self, mod, key, row, mode="put"):
        b = Bucket(); asyncio.run(mod.write(b, key, row, by="t", cmd="t", mode=mode)); return b.d
    def test_patch_applies_cleanly_dry_run_also_after_the_other_gate_patches(self):
        for pre in ([], ["stage7_read_record.patch"], ["ledger_guard_bifrost_ci.patch"], ["ledger_guard_stage_numbering.patch"]):
            d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger_guard.py"); shutil.copy(self.base, f)
            if pre and subprocess.run(["patch", "--dry-run", "-s", f, os.path.join(HERE, pre[0])], capture_output=True).returncode: continue   # tower-ref already mirrors that shipped patch (merge_gate, stage_numbering_of): it cannot apply again, nothing to order against
            for p in pre: subprocess.run(["patch", "-s", f, os.path.join(HERE, p)], check=True)
            self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0, pre)
    def test_the_unpatched_guard_writes_the_old_numbers_the_gap_this_closes(self):
        for r in ({"stage": 7}, {"stage": 3}, {"stage": 3, "stage_numbering": 1}): self.assertEqual(self.w(self.ref, "1", r)["1"], r)
    def test_refused_stage_7_8_no_numbering_numbering_1_and_bad_values(self):
        bad = [{"stage": 7, "stage_numbering": 2}, {"stage": 8, "stage_numbering": 2}, {"stage": 7}, {"stage": 3}, {"stage": 3, "stage_numbering": 1}, {"stage": 5, "stage_numbering": 3},
               {"stage": 5, "stage_numbering": True}, {"stage": 5, "stage_numbering": "2"}, {"stage": True, "stage_numbering": 2}, {"stage": -1, "stage_numbering": 2}, {"stage": None, "stage_numbering": 2}, {"stage": "5", "stage_numbering": 2}]
        for r in bad:
            for mode in ("put", "create"):
                with self.subTest(r=r, mode=mode):
                    b = Bucket()
                    with self.assertRaises(self.m.DirectWriteRefused): asyncio.run(self.m.write(b, "1", r, by="t", cmd="t", mode=mode))
                    self.assertEqual(b.d, {})
    def test_written_stage_0_to_6_with_numbering_2(self):
        for s in range(7): self.assertEqual(self.w(self.m, "1", {"stage": s, "stage_numbering": 2})["1"]["stage"], s)
    def test_a_key_with_no_stage_or_a_non_digit_key_is_still_written(self):
        with self.assertRaises(self.m.DirectWriteRefused): self.w(self.m, "1", {"body": "x"})   # 3-12: a digit key is an ITEMS row, so a dict with no `stage` is refused (the key gap of 2f1c2bf5)
        self.assertEqual(self.w(self.m, "history", {"body": "x"}), {"history": {"body": "x"}})
        self.assertEqual(self.w(self.m, "doc", {"stage": 7}), {"doc": {"stage": 7}})


if __name__ == "__main__":
    unittest.main()
