"""Row 2041, hostile read of the 03-12 tower patch (part B): F1 a numeric-key write whose new dict drops the stage of an old row that has one; F2 an old row with a
non-int stage; F3 marker_file_trusted with a hardlinked marker or a folder chain with a group/world writable ancestor. Run on the REAL patched 03-12 fixture."""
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


class Patched(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        c.dir = tempfile.mkdtemp()
        shutil.copy(live.FIX, os.path.join(c.dir, "ledger_guard.py"))
        subprocess.run(["patch", "-s", "-p1"], cwd=c.dir, stdin=open(live.PATCH), check=True)
        c.g = live.load(c.dir, "lg_live2")

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.dir, True)

    def write(self, rows, key, new):
        raw = base.FakeRaw(rows)
        b = self.g.GuardedKV(raw)
        try:
            asyncio.run(self.g.write(b, key, new, by="t", cmd="t", mode="update", last=1, log_path=os.path.join(self.dir, "fix.log")))
            return raw, None
        except Exception as e:
            return raw, e


class StageDrop(Patched):
    def test_f1_new_dict_without_stage_over_old_with_stage_is_refused(self):
        raw, err = self.write({"10": {"stage": 0}}, "10", {"title": "x"})
        self.assertIsInstance(err, (self.g.StageGateRefused, self.g.DirectWriteRefused), err)
        self.assertEqual(raw.wrote, [])

    def test_f1_the_second_step_cannot_happen(self):
        raw, err = self.write({"10": {"stage": 0}}, "10", {"title": "x"})
        raw, err2 = self.write(raw.rows and {k: __import__("json").loads(v) for k, v in raw.rows.items()}, "10", {"stage": 5})
        self.assertIsNotNone(err2)
        self.assertEqual(__import__("json").loads(raw.rows["10"]).get("stage"), 0)

    def test_f1_unchanged_cases_still_write(self):
        raw, err = self.write({"10": {"stage": 0}}, "10", {"stage": 0, "title": "x"})
        self.assertIsNone(err, err)
        raw, err = self.write({"10": {"title": "a"}}, "10", {"title": "x"})     # no old stage: nothing to drop
        self.assertIsNone(err, err)

    def test_f2_old_text_stage_moving_to_5_is_refused(self):
        raw, err = self.write({"10": {"stage": "0"}}, "10", {"stage": 5})
        self.assertIsInstance(err, self.g.StageGateRefused, err)
        self.assertEqual(raw.wrote, [])

    def test_f2_other_non_int_old_stages_are_refused(self):
        for bad in ("0", True, 9, -1, 1.0, None):
            raw, err = self.write({"10": {"stage": bad}}, "10", {"stage": 0})
            self.assertIsInstance(err, self.g.StageGateRefused, repr(bad))


class Marker(Patched):
    def mk(self, mode_dir=0o755, mode_file=0o644):
        top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, top, True)
        return top

    def test_f3_hardlinked_marker_is_refused(self):
        top = self.mk()
        f = os.path.join(top, "m.md")
        open(f, "w").write("x")
        os.chmod(f, 0o644)
        os.link(f, os.path.join(top, "m2.md"))
        ok, why = self.g.marker_file_trusted(f)
        self.assertFalse(ok)
        self.assertIn("link", why)

    def test_f3_755_folder_under_777_grandparent_is_refused(self):
        top = self.mk()
        gp = os.path.join(top, "gp")
        fo = os.path.join(gp, "fo")
        os.makedirs(fo)
        os.chmod(fo, 0o755)
        os.chmod(gp, 0o777)
        f = os.path.join(fo, "m.md")
        open(f, "w").write("x")
        os.chmod(f, 0o644)
        ok, why = self.g.marker_file_trusted(f)
        self.assertFalse(ok)
        self.assertIn("writable", why)

    def test_f3_sticky_1777_marker_folder_itself_is_refused(self):
        top = self.mk()
        fo = os.path.join(top, "fo")
        os.mkdir(fo)
        os.chmod(fo, 0o1777)
        f = os.path.join(fo, "m.md")
        open(f, "w").write("x")
        os.chmod(f, 0o644)
        ok, why = self.g.marker_file_trusted(f)
        self.assertFalse(ok)
        self.assertIn("writable", why)

    def test_f3_good_chain_and_sticky_ancestor_are_trusted(self):
        top = self.mk()                      # lives under /tmp (sticky 1777 ancestor, root owned /)
        fo = os.path.join(top, "a", "b")
        os.makedirs(fo)
        for p in (os.path.join(top, "a"), fo):
            os.chmod(p, 0o755)
        f = os.path.join(fo, "m.md")
        open(f, "w").write("x")
        os.chmod(f, 0o644)
        self.assertEqual(self.g.marker_file_trusted(f), (True, ""))


if __name__ == "__main__":
    unittest.main()
