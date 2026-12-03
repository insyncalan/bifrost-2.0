"""Row 2095 (AP1-AP5), FIFO group 2 part F2f: tools/release_tick.py writes its state file through a temp file (<state>.tmp). A FIFO planted as that temp name used to block open(tmp, "w") for ever
(a cron-run tool that hangs). Now the temp file is made with O_EXCL (a stale REGULAR one is removed first); a FIFO, symlink or folder there is refused: nothing is written through it.
Every run is a subprocess under a 20 second timeout (a regression fails instead of hanging CI). Valid writes are byte-identical to the old code's."""
import json
import os
import random
import subprocess
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
