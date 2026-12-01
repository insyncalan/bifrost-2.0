"""rework_job_field.patch applied to a temp copy of tower-ref/ledger.py (alone, and on top of ledger_kv_fields.patch): only a doc line is added, naming the optional field rework_job; no write path; the shape matches the engine reader."""
import os, shutil, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__)); REF = os.path.join(HERE, "..", "tower-ref"); PATCH = os.path.join(HERE, "rework_job_field.patch")
def patched(*patches):
    d = tempfile.mkdtemp(); f = os.path.join(d, "ledger.py"); shutil.copy(os.path.join(REF, "ledger.py"), f)
    for p in patches: subprocess.run(["patch", "-s", f, p], check=True)
    return d, f
class T(unittest.TestCase):
    def test_patch_applies_cleanly_dry_run(self):
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True); f = os.path.join(d, "ledger.py"); shutil.copy(os.path.join(REF, "ledger.py"), f)
        self.assertEqual(subprocess.run(["patch", "--dry-run", "-p1", f, "-i", PATCH], capture_output=True).returncode, 0)
    def test_adds_one_doc_line_naming_the_field_and_nothing_else(self):
        d, f = patched(PATCH); self.addCleanup(shutil.rmtree, d, True)
        a = open(os.path.join(REF, "ledger.py")).read().splitlines(); b = open(f).read().splitlines()
        added = [x for x in b if x not in a]; self.assertFalse([x for x in a if x not in b]); self.assertEqual(len(added), 1)
        for w in ("rework_job", "head", "lead", "opened_at", "closed_at", "absent = default", "never required"): self.assertIn(w, added[0])
        for w in ("ledger_guard.write(", ".put(", ".update(", ".create(", "def "): self.assertNotIn(w, added[0])
    def test_the_module_still_imports_and_the_field_is_in_the_docstring(self):
        d, f = patched(PATCH); self.addCleanup(shutil.rmtree, d, True)
        src = open(f).read(); compile(src, f, "exec"); self.assertIn("rework_job None", src.split('"""')[1])
    def test_applies_on_top_of_the_kv_fields_patch(self):
        d, f = patched(os.path.join(HERE, "ledger_kv_fields.patch"), PATCH); self.addCleanup(shutil.rmtree, d, True)
        src = open(f).read(); self.assertIn("rework_job None", src); self.assertIn("sub_state None", src)
    def test_the_engine_reader_reads_the_shape_the_patch_names(self):
        sys.path.insert(0, os.path.join(HERE, "..", "tools")); sys.path.insert(0, os.path.join(HERE, "..", "engine"))
        try:
            import rework_tick
        finally:
            sys.path.pop(0); sys.path.pop(0)
        j = {"head": "a" * 8, "lead": "L", "opened_at": "t", "closed_at": None}
        self.assertEqual(rework_tick.open_jobs_kv({"1": {"rework_job": j}, "2": {"rework_job": dict(j, closed_at="t2")}, "3": {}}), ({"1"}, {}))
if __name__ == "__main__": unittest.main()
