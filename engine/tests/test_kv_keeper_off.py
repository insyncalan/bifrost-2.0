"""keeper_off --kv: step D checks the KV through `bifrost.cutover --kv` (the runner is injected, no shell, no bucket). Dry only: --apply/--add never reach the runner."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import kv_ledger  # noqa: E402
import keeper_off as k  # noqa: E402
import keeper_off_env as ke  # noqa: E402
import test_p6_keeper_off_adapters as ad  # noqa: E402

OKL = ["would move 1: KV stage 3 -> 0", "NOT CHECKED: title and old_merged are events, not in the KV; no row is created by this tool",
       "dry run: 3 moved, 2 already at 0, 0 not checked, 0 refused"]
KVCMD = ["python3", "-m", "bifrost.cutover", "rows.json", "--ts", "7", "--expect", "5", "--kv"]


class Runner(ad.FakeRunner):
    def __init__(self, kvcut=(0, "\n".join(OKL) + "\n"), **o):
        super().__init__(**o)
        self.kvcut = kvcut

    def __call__(self, argv, cwd=None):
        if argv[:3] == ["python3", "-m", "bifrost.cutover"] and "--kv" in argv:
            self.calls.append((list(argv), cwd))
            if self.boom == "python3":
                raise OSError("boom python3")
            return self.kvcut
        return super().__call__(argv, cwd)


def cli(argv, **o):
    r = Runner(**o)
    f = ad.FakeFs()
    env = ke.RealEnv(ad.STATE, "/repo", "/repo/engine", runner=r, fs=f, clock=lambda: __import__("datetime").datetime(2026, 12, 1, 0, 20))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = k.main(argv, env_factory=lambda n: env)
    return rc, out.getvalue(), err.getvalue(), r


RUN = ad.RUN_NOKV + ["--kv"]


class KvStepD(unittest.TestCase):
    def test_ok_exact_command_no_db(self):
        rc, out, err, r = cli(RUN)
        self.assertEqual(rc, 0, out)
        cmds = [c for c, _ in r.calls]
        self.assertIn(KVCMD, cmds)
        self.assertNotIn("--db", [a for c in cmds for a in c])
        self.assertTrue(all("--apply" not in c and "--add" not in c for c in cmds))
        self.assertIn("D: ok", out)

    def test_exit_1_is_refused_exit_2_not_checked(self):
        rc, out, err, r = cli(RUN, kvcut=(1, "NOT CHECKED: 4: no row\ndry run: 0 moved, 0 already at 0, 1 not checked, 0 refused\n"))
        self.assertEqual(rc, 1)
        self.assertIn("D: refused", out)
        rc, out, err, r = cli(RUN, kvcut=(2, "problem: the list has 4 rows, --expect says 5\n"))
        self.assertEqual(rc, 2)
        self.assertIn("D: not_checked", out)

    def test_count_must_equal_expect(self):
        rc, out, err, r = cli(RUN, kvcut=(0, "dry run: 1 moved, 1 already at 0, 0 not checked, 0 refused\n"))
        self.assertEqual(rc, 2)
        rc, out, err, r = cli(RUN, kvcut=(0, "garbage\n"))
        self.assertEqual(rc, 2)

    def test_runner_error_not_checked(self):
        rc, out, err, r = cli(RUN, boom="python3")
        self.assertEqual(rc, 2)

    def test_env_never_applies(self):
        env = ke.RealEnv(ad.STATE, "/repo", "/repo/engine", runner=Runner(), fs=ad.FakeFs())
        for bad in ("--apply", "--add"):
            with self.assertRaises(PermissionError):
                env.cutover_kv(["rows.json", "--ts", "1", bad])
        with self.assertRaises(PermissionError):
            env.cutover_kv(["rows.json", "--ts", "1", "--db", "x.sqlite"])

    def test_env_cutover_kv_runs_in_engine_dir(self):
        r = Runner()
        env = ke.RealEnv(ad.STATE, "/repo", "/repo/engine", runner=r, fs=ad.FakeFs())
        self.assertEqual(env.cutover_kv(["rows.json", "--kv"])[0], 0)
        self.assertEqual(r.calls[-1][1], "/repo/engine")


class KvRefusals(unittest.TestCase):
    def test_kv_with_db_refused_nothing_opened(self):
        with mock.patch.object(kv_ledger, "open_live", side_effect=AssertionError("opened")), \
                mock.patch.object(sqlite3, "connect", side_effect=AssertionError("sqlite")):
            rc, out, err, r = cli(RUN + ["--db", "x.sqlite"])
        self.assertEqual(rc, 2)
        self.assertEqual(err.strip(), kv_ledger.REFUSAL)
        self.assertEqual(r.calls, [])

    def test_default_without_kv_unchanged(self):
        rc, out, err, r = cli(ad.RUN_NOKV)      # row 2336 slice 8: without --kv the SQLite cutover is retired, so nothing runs
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: --kv is required", out)
        self.assertEqual(r.calls, [])

    def test_go_with_kv_still_not_built(self):
        # old intent kept (--go with --kv did not run); now it runs only with --ts and --expect and never with --db; without --kv it is refused
        for argv in (["--go", "x", "--kv", "--expect", "5"], ["--go", "x"] + RUN + ["--db", "x.sqlite"], ["--go", "x"] + ad.RUN_NOKV):
            rc, out, err, r = cli(argv)
            self.assertEqual(rc, 2, argv)
            self.assertEqual(r.calls, [], argv)


if __name__ == "__main__":
    unittest.main()
