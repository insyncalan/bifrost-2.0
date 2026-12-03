"""Row 2041 part C: marker_file_trusted on the REAL patched 03-12 fixture, with fake lstat results.
F3: the file mode mask is 0o7022 (setuid, setgid, sticky, group or world write refused).
F2: the folder and every ancestor in the chain must be owned by root or the current user."""
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_sa_ledger_authority_patch_live as live  # noqa: E402

ME = 4242
OTHER = 5151
F = "/srv/a/b/m.md"


class FakeSt:
    def __init__(self, mode, uid=ME, nlink=1):
        self.st_mode, self.st_uid, self.st_nlink = mode, uid, nlink


def reg(mode=0o100644, uid=ME):
    return FakeSt(mode, uid)


def d(mode=0o040755, uid=ME):
    return FakeSt(mode, uid)


ROOT = os.path.dirname(os.path.dirname(HERE))


class FakeStat(unittest.TestCase):
    __test__ = True
    FIX = live.FIX
    PATCH = live.PATCH
    TAG = "lg_f2f3"

    @classmethod
    def setUpClass(c):
        c.dir = tempfile.mkdtemp()
        shutil.copy(c.FIX, os.path.join(c.dir, "ledger_guard.py"))
        subprocess.run(["patch", "-s", "-p1"], cwd=c.dir, stdin=open(c.PATCH), check=True)
        c.g = live.load(c.dir, c.TAG)

    @classmethod
    def tearDownClass(c):
        shutil.rmtree(c.dir, True)

    def run_with(self, table):
        def fake_lstat(p):
            if p not in table:
                raise OSError(p)
            return table[p]
        with mock.patch.object(self.g.os, "lstat", fake_lstat), \
                mock.patch.object(self.g.os, "getuid", lambda: ME), \
                mock.patch.object(self.g.os.path, "realpath", lambda p: p):
            return self.g.marker_file_trusted(F)

    def table(self, f=None, b=None, a=None, root=None):
        return {F: f or reg(), "/srv/a/b": b or d(), "/srv/a": a or d(),
                "/srv": d(uid=0), "/": root or d(uid=0)}

    def test_baseline_own_uid_accepted(self):
        self.assertEqual(self.run_with(self.table()), (True, ""))

    def test_root_owned_folders_accepted(self):
        t = self.table(b=d(uid=0), a=d(uid=0))
        self.assertEqual(self.run_with(t), (True, ""))

    def test_f3_setuid_refused(self):
        self.assertFalse(self.run_with(self.table(f=reg(0o104644)))[0])

    def test_f3_setgid_refused(self):
        self.assertFalse(self.run_with(self.table(f=reg(0o102644)))[0])

    def test_f3_sticky_refused(self):
        self.assertFalse(self.run_with(self.table(f=reg(0o101644)))[0])

    def test_f3_group_write_refused(self):
        self.assertFalse(self.run_with(self.table(f=reg(0o100664)))[0])

    def test_f2_folder_owned_by_other_uid_refused(self):
        self.assertFalse(self.run_with(self.table(b=d(uid=OTHER)))[0])

    def test_f2_ancestor_owned_by_other_uid_refused(self):
        self.assertFalse(self.run_with(self.table(a=d(uid=OTHER)))[0])


class FakeStatNonLive(FakeStat):
    """The same 8 cases on the non-live patch and its own 01-12 base fixture."""
    FIX = os.path.join(ROOT, "tower-patch", "fixtures", "ledger_guard.live-01-12.py")
    PATCH = os.path.join(ROOT, "tower-patch", "ledger_guard_2041_authority.patch")
    TAG = "lg_f2f3_nonlive"


if __name__ == "__main__":
    unittest.main()
