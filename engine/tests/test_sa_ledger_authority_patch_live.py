"""Row 2041 defect D4: tower-patch/ledger_guard_2041_authority.patch must apply to the CURRENT live ledger_guard.py of 03-12 (sha256 3c76e6df, fixture
tower-patch/fixtures/ledger_guard.live-03-12-3c76e6df.py), not only to the 01-12 copy. Dry run, apply, compile, import, exact -R, and the three behaviours on that file."""
import asyncio
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_sa_ledger_authority as base  # noqa: E402

ROOT = base.ROOT
FIX = os.path.join(ROOT, "tower-patch", "fixtures", "ledger_guard.live-03-12-3c76e6df.py")
PATCH = os.path.join(ROOT, "tower-patch", "ledger_guard_2041_authority.live-03-12.patch")
SHA = "3c76e6df16300234b5e76b2889cae48486a51cfa949dca1e72aeaf96ba6a106b"
STAGE_EVENTS = os.path.join(HERE, "..", "bifrost", "stage_events.py")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def patched_copy(test):
    d = tempfile.mkdtemp()
    test.addCleanup(shutil.rmtree, d, True)
    f = os.path.join(d, "ledger_guard.py")
    shutil.copy(FIX, f)
    return d, f


def run_patch(d, *args):
    return subprocess.run(["patch", "-p1", *args], cwd=d, stdin=open(PATCH), capture_output=True, text=True)


def load(d, name):
    sp = importlib.util.spec_from_file_location(name, os.path.join(d, "ledger_guard.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


class Apply(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(shutil.which("patch"), "the patch binary is not installed")

    def test_fixture_is_the_live_03_12_file(self):
        self.assertEqual(sha(FIX), SHA)

    def test_dry_run_apply_compile_import_and_exact_reverse(self):
        d, f = patched_copy(self)
        r = run_patch(d, "--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sha(f), SHA)      # a dry run changes nothing
        r = run_patch(d)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, 0, out)
        for w in ("fuzz", "offset", "FAILED", ".rej"):
            self.assertNotIn(w, out)
        compile(open(f).read(), f, "exec")
        m = load(d, "lg_live_import")
        self.assertTrue(callable(m.marker_file_trusted) and callable(m.write))
        r = run_patch(d, "-R")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sha(f), SHA)


class Behaviours(base.Guard):
    """the three behaviours of the 01-12 tests, on the patched 03-12 file"""

    @classmethod
    def setUpClass(c):
        c.dir = tempfile.mkdtemp()
        shutil.copy(FIX, os.path.join(c.dir, "ledger_guard.py"))
        subprocess.run(["patch", "-s", "-p1"], cwd=c.dir, stdin=open(PATCH), check=True)
        c.g = load(c.dir, "lg_live_behaviours")

    def test_marker_file_trusted_refuses_group_world_writable_and_wrong_owner(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        f = os.path.join(d, "m.md")
        open(f, "w").write("x")
        os.chmod(f, 0o644)
        self.assertEqual(self.g.marker_file_trusted(f), (True, ""))
        for mode in (0o664, 0o666, 0o626):
            os.chmod(f, mode)
            ok, why = self.g.marker_file_trusted(f)
            self.assertFalse(ok, oct(mode))
            self.assertIn("writable", why)
        os.chmod(f, 0o644)
        real = os.getuid
        self.g.os.getuid = lambda: real() + 1      # the file is now owned by another user than the guard runs as
        try:
            ok, why = self.g.marker_file_trusted(f)
        finally:
            self.g.os.getuid = real
        self.assertFalse(ok)
        self.assertIn("another user", why)

    def test_stage_event_uses_the_stored_old_row_not_the_caller_old(self):
        shutil.copy(STAGE_EVENTS, os.path.join(self.dir, "stage_events.py"))
        sys.path.insert(0, self.dir)
        sys.modules.pop("stage_events", None)
        self.addCleanup(lambda: (sys.path.remove(self.dir), sys.modules.pop("stage_events", None)))
        got = []

        class Stream:
            async def append(self, subject, payload, msg_id):
                got.append(json.loads(payload))
                return True
        self.g.STAGE_EVENT_STORE = Stream()
        self.g.LOG = os.path.join(self.dir, "ledger-fixes.log")
        self.addCleanup(setattr, self.g, "STAGE_EVENT_STORE", None)
        raw = base.FakeRaw({"10": {"stage": 3}})      # the store holds stage 3; the caller says 0 and writes stage 0
        asyncio.run(self.g.write(self.g.GuardedKV(raw), "10", {"stage": 0}, by="t", cmd="t", mode="update", last=1, old={"stage": 0}, log_path=os.path.join(self.dir, "fix.log")))
        self.assertEqual([(e["from"], e["to"]) for e in got], [(3, 0)], got)


if __name__ == "__main__":
    unittest.main()
