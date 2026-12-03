"""Row 2095 (AP1-AP5), FIFO group 2 part F2f: tools/release_tick.py writes its state file through a temp file (<state>.tmp). A FIFO planted as that temp name used to block open(tmp, "w") for ever
(a cron-run tool that hangs). Now the temp file is made with O_EXCL (a stale REGULAR one is removed first); a FIFO, symlink or folder there is refused: nothing is written through it.
Every run is a subprocess under a 20 second timeout (a regression fails instead of hanging CI). Valid writes are byte-identical to the old code's."""
import json
import os
import random
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
sys.path.insert(0, str(ROOT / "tools"))
import release_tick  # noqa: E402

LITERAL = '{"tried": {"g": ["t1"]}, "done": [["1", "a"]], "moved": [], "decided": [["publish", "v1"]], "owed": [], "requests_sent": [], "released_tags": {}, "cuts": {}, "tsha": {"g": {"t1": "s"}}}'
DRIVER = ("import sys; sys.path.insert(0, %r); import release_tick as r\n"
          "r.save_state(sys.argv[1], {('1', 'a')}, set(), {('publish', 'v1')}, tried={'g': {'t1'}}, tsha={'g': {'t1': 's', 'x': 'y'}})\n") % str(ROOT / "tools")
MAIN = ("import sys; sys.path.insert(0, %r); import release_tick as r\n"
        "sys.exit(r.main(['--db', sys.argv[1], '--state', sys.argv[2], '--repo', sys.argv[3], '--apply']))\n") % str(ROOT / "tools")


KV = ("import sys, os, json; sys.path.insert(0, %r); sys.path.insert(0, %r); sys.path.insert(0, %r)\n"
      "from unittest import mock\nimport test_g11_release_apply as T\nfrom bifrost import kv_ledger\nimport release_tick as r\n"
      "state, d = sys.argv[1], os.path.dirname(sys.argv[1])\n"
      "cut, send = os.path.join(d, 'cut.json'), os.path.join(d, 'send.jsonl')\n"
      "json.dump(T.CUT, open(cut, 'w'))\n"
      "b, g = T.Bucket({'1': T.row(7)}), T.Guard()\n"
      "live = kv_ledger.KVLedger(b, g, by='release-tick')\n"
      "with mock.patch.object(kv_ledger, 'open_live', lambda by, wo_dir=None: live):\n"
      "    sys.exit(r.main(['--kv', '--cut', cut, '--state', state, '--send', send, '--apply'], git=T.Git()))\n") % (str(ROOT / "tools"), str(ROOT / "engine" / "tests"), str(ROOT / "engine"))


def run(code, args):
    try:
        p = subprocess.run([sys.executable, "-c", code] + args, cwd=str(ROOT), capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        raise AssertionError("release_tick hung for 20 seconds on a non-regular <state>.tmp (open() blocked)") from None
    return p.returncode, p.stdout, p.stderr


def old_save(path, done, moved, decided, owed=(), requests_sent=(), released_tags=None, tried=None, cuts=None, tsha=None):
    """The code of origin/main, kept as it was, for the differential."""
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"tried": {t: sorted(v) for t, v in (tried or {}).items() if v}, "done": sorted(done), "moved": sorted(moved), "decided": sorted(decided), "owed": list(owed), "requests_sent": sorted(requests_sent), "released_tags": {t: sorted(v) for t, v in (released_tags or {}).items()}, "cuts": dict(cuts or {}), "tsha": {g: {t: v for t, v in d.items() if t in (tried or {}).get(g, ())} for g, d in (tsha or {}).items()}}, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.state = os.path.join(self.d.name, "state.json")
        self.tmp = self.state + ".tmp"


class SaveState(Base):
    def test_1_fifo_as_tmp_is_refused_fast(self):
        os.mkfifo(self.tmp)
        rc, out, err = run(DRIVER, [self.state])
        self.assertNotEqual(rc, 0)
        self.assertIn("NotRegular", err)
        self.assertFalse(os.path.exists(self.state))

    def test_2_symlink_as_tmp_target_is_not_overwritten(self):
        target = os.path.join(self.d.name, "victim")
        Path(target).write_text("keep")
        os.symlink(target, self.tmp)
        rc, out, err = run(DRIVER, [self.state])
        self.assertNotEqual(rc, 0)
        self.assertEqual(Path(target).read_text(), "keep")
        self.assertFalse(os.path.exists(self.state))

    def test_3_folder_as_tmp_is_refused(self):
        os.mkdir(self.tmp)
        rc, out, err = run(DRIVER, [self.state])
        self.assertNotEqual(rc, 0)
        self.assertTrue(os.path.isdir(self.tmp))

    def test_4_stale_regular_tmp_is_replaced(self):
        Path(self.tmp).write_text("stale garbage")
        rc, out, err = run(DRIVER, [self.state])
        self.assertEqual(rc, 0, err)
        self.assertEqual(Path(self.state).read_text(), LITERAL)
        self.assertFalse(os.path.exists(self.tmp))

    def test_5_valid_write_literal_and_mode(self):
        rc, out, err = run(DRIVER, [self.state])
        self.assertEqual(rc, 0, err)
        self.assertEqual(Path(self.state).read_text(), LITERAL)
        um = os.umask(0)
        os.umask(um)
        self.assertEqual(os.stat(self.state).st_mode & 0o777, 0o666 & ~um)

    def test_6_differential_20_random_states(self):
        rnd = random.Random(2095)
        for i in range(20):
            names = ["t%d" % rnd.randrange(30) for _ in range(rnd.randrange(6))]
            args = dict(done={(n, "h%d" % rnd.randrange(3)) for n in names}, moved={(n, "m") for n in names[:2]}, decided={("publish", "v%d" % rnd.randrange(4))},
                        owed=[{"k": n} for n in names[:2]], requests_sent={("request", n, "g") for n in names[:3]}, released_tags={"v1": set(names)},
                        tried={"g": set(names)}, cuts={"v1": {"a": i}}, tsha={"g": {n: "s%d" % i for n in names + ["zz"]}})
            a, b = os.path.join(self.d.name, "a%d.json" % i), os.path.join(self.d.name, "b%d.json" % i)
            old_save(a, **args)
            release_tick.save_state(b, **args)
            self.assertEqual(Path(a).read_bytes(), Path(b).read_bytes())
            self.assertEqual(os.stat(a).st_mode, os.stat(b).st_mode)

    def test_7_race_tmp_swapped_to_fifo_after_the_check(self):
        real, calls = os.open, []

        def swap(path, flags, *a):
            calls.append(path)
            if len(calls) == 1:
                os.mkfifo(path)      # planted between the lstat and the open
            return real(path, flags, *a)
        os.open = swap
        try:
            with self.assertRaises(release_tick.NotRegular):
                release_tick.save_state(self.state, set(), set(), set())
        finally:
            os.open = real
        self.assertEqual(len(calls), 1)
        self.assertFalse(os.path.exists(self.state))


class MainApply(Base):
    def setUp(self):
        super().setUp()
        from bifrost import db
        self.db = os.path.join(self.d.name, "l.db")
        db.migrate(db.connect(self.db)).close()

    def test_8_main_end_of_run_fifo_tmp_prints_the_approved_line(self):
        os.mkfifo(self.tmp)
        rc, out, err = run(MAIN, [self.db, self.state, self.d.name])
        self.assertEqual(rc, 2, err)
        self.assertIn("NOT CHECKED: state.json.tmp is not a regular file\n", out)
        self.assertNotIn("Traceback", err)

    def test_9_main_end_of_run_symlink_tmp_not_overwritten(self):
        target = os.path.join(self.d.name, "victim")
        Path(target).write_text("keep")
        os.symlink(target, self.tmp)
        rc, out, err = run(MAIN, [self.db, self.state, self.d.name])
        self.assertEqual(rc, 2, err)
        self.assertEqual(Path(target).read_text(), "keep")

    def test_10_main_end_of_run_valid_and_stale_tmp(self):
        Path(self.tmp).write_text("stale")
        rc, out, err = run(MAIN, [self.db, self.state, self.d.name])
        self.assertEqual(Path(self.state).read_text(), '{"done": [], "moved": []}', (rc, out, err))
        self.assertFalse(os.path.exists(self.tmp))


KV_LINE = "NOT CHECKED: the --state file was not written: a rerun may repeat the send file items"
KINDS = ("fifo", "folder", "symlink", "dangling")


class Layout(Base):
    """The state file in a folder where <state>.tmp is a FIFO, a folder, a symlink to a regular file or a dangling symlink: refused through save_state, the non-KV end-of-run write and the KV --apply write."""
    def plant(self, kind):
        self.target = os.path.join(self.d.name, "victim")
        if kind == "fifo":
            os.mkfifo(self.tmp)
        elif kind == "folder":
            os.mkdir(self.tmp)
        elif kind == "symlink":
            Path(self.target).write_text("keep")
            os.symlink(self.target, self.tmp)
        else:
            os.symlink(self.target, self.tmp)      # target does not exist

    def untouched(self, kind):
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual(os.path.islink(self.tmp), kind in ("symlink", "dangling"))
        if kind == "fifo":
            self.assertTrue(stat.S_ISFIFO(os.lstat(self.tmp).st_mode))
        elif kind == "folder":
            self.assertTrue(os.path.isdir(self.tmp) and not os.listdir(self.tmp))
        elif kind == "symlink":
            self.assertEqual(Path(self.target).read_text(), "keep")
        else:
            self.assertFalse(os.path.exists(self.target))

    def test_11_save_state_refuses_each_kind(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                for n in os.listdir(self.d.name):
                    p = os.path.join(self.d.name, n)
                    os.rmdir(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
                self.plant(kind)
                t0 = time.monotonic()
                rc, out, err = run(DRIVER, [self.state])
                self.assertLess(time.monotonic() - t0, 5)
                self.assertNotEqual(rc, 0)
                self.assertIn("NotRegular", err)
                self.untouched(kind)

    def test_12_non_kv_end_of_run_refuses_each_kind(self):
        from bifrost import db
        dbp = os.path.join(self.d.name, "l.db")
        db.migrate(db.connect(dbp)).close()
        for kind in KINDS:
            with self.subTest(kind=kind):
                for n in os.listdir(self.d.name):
                    if n != "l.db":
                        p = os.path.join(self.d.name, n)
                        os.rmdir(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
                self.plant(kind)
                t0 = time.monotonic()
                rc, out, err = run(MAIN, [dbp, self.state, self.d.name])
                self.assertLess(time.monotonic() - t0, 5)
                self.assertEqual(rc, 2, err)
                self.assertIn("NOT CHECKED: state.json.tmp is not a regular file\n", out)
                self.assertNotIn("Traceback", err)
                self.untouched(kind)

    def test_13_kv_apply_refuses_each_kind_with_the_existing_line(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                for n in os.listdir(self.d.name):
                    p = os.path.join(self.d.name, n)
                    os.rmdir(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
                self.plant(kind)
                t0 = time.monotonic()
                rc, out, err = run(KV, [self.state])
                self.assertLess(time.monotonic() - t0, 5)
                self.assertEqual(rc, 2, (out, err))
                self.assertIn(KV_LINE, out + err)
                self.assertNotIn("Traceback", err)
                self.untouched(kind)


class KvFifo(Base):
    def test_14_kv_apply_fifo_tmp_does_not_hang_and_prints_the_existing_line(self):
        os.mkfifo(self.tmp)
        t0 = time.monotonic()
        rc, out, err = run(KV, [self.state])
        self.assertLess(time.monotonic() - t0, 5)
        self.assertEqual(rc, 2, (out, err))
        self.assertEqual(out.count(KV_LINE), 1, (out, err))
        self.assertNotIn("Traceback", err)
        self.assertFalse(os.path.exists(self.state))
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.tmp).st_mode))

    def test_15_kv_apply_symlink_tmp_target_not_overwritten(self):
        target = os.path.join(self.d.name, "victim")
        Path(target).write_text("keep")
        os.symlink(target, self.tmp)
        rc, out, err = run(KV, [self.state])
        self.assertEqual(rc, 2, (out, err))
        self.assertIn(KV_LINE, out + err)
        self.assertEqual(Path(target).read_text(), "keep")
        self.assertFalse(os.path.exists(self.state))


if __name__ == "__main__":
    unittest.main()
