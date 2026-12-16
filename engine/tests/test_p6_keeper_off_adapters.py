"""P6 (row 1825): the real adapters of tools/keeper_off_env.py for steps A to D, driven with a fake runner and a fake fs: no crontab, no network, no disk."""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import keeper_off as k  # noqa: E402
import keeper_off_env as ke  # noqa: E402

STATE = "/state"
LOG = "\n".join(f"abc{i} Row {i}: {t}" for i, t in enumerate(["W9-4a daily_cut", "W9-4b poller", "W9-4c intake", "W9-4i board writer"]))
KEEPER = ["#PAUSED-23-11-x * * * * * cd ~/wo && keeper.py once", "#PAUSED-21-11-x */10 * * * * cd ~/wo && keeper.py dry3"]
FEEDS = ["3-58/5 * * * * flock -n f.lock ~/bifrost-shadow-v2/run-feed.sh >>~/bifrost-shadow-v2/logs/feed.out 2>&1",
         "3-58/5 * * * * sleep 30; flock -n g.lock ~/bifrost-shadow-v2/run-feed-clark.sh >>~/bifrost-shadow-v2/logs/feed-clark.out 2>&1"]
CRON = "\n".join(KEEPER + FEEDS)
BODY = "\n".join(KEEPER)
MD5 = lambda t: hashlib.md5(t.encode()).hexdigest()  # noqa: E731
BASE = f"{STATE}/keeper-cron-7"


class FakeFs:
    def __init__(self, files=None):
        self.files, self.writes, self.appends, self.replaces = dict(files or {}), [], [], []

    def exists(self, p): return p in self.files
    def read(self, p): return self.files[p]

    def write_new(self, p, t):
        if p in self.files:
            raise FileExistsError(p)
        if not p.startswith(STATE + "/"):
            raise PermissionError(p)
        self.files[p] = t
        self.writes.append(p)


    def append(self, p, t):
        if not p.startswith(STATE + "/"):
            raise PermissionError(p)
        self.files[p] = self.files.get(p, "") + t
        self.appends.append(p)

    def rename(self, a, b):
        if b in self.files or a not in self.files or not (a.startswith(STATE + "/") and b.startswith(STATE + "/")):
            raise PermissionError(a)
        self.files[b] = self.files.pop(a)

    def replace(self, p, t):
        if p not in self.files or not p.startswith(STATE + "/"):
            raise PermissionError(p)
        self.files[p] = t
        self.replaces.append(p)


class FakeRunner:
    def __init__(self, git=(0, LOG), cron=(0, CRON), tails=None, cut=None, boom=None):
        self.calls, self.git, self.cron = [], git, cron
        self.tails = tails if tails is not None else {"feed.out": (0, "x\nrun done exit 0\n"), "feed-clark.out": (0, "run done exit 0\n")}
        self.cut, self.boom = cut or (0, "dry run: 5 moved, 0 already at 0, 0 not checked, 0 refused"), boom      # row 2336 slice 8: the KV cutover text (was the SQLite JSON)

    def __call__(self, argv, cwd=None):
        self.calls.append((list(argv), cwd))
        if self.boom and argv[0] == self.boom:
            raise OSError("boom " + argv[0])
        if argv[0] == "git":
            return self.git
        if argv[0] == "crontab":
            return self.cron
        if argv[0] == "tail":
            return self.tails[argv[-1].rsplit("/", 1)[1]]
        if argv[:3] == ["python3", "-m", "bifrost.cutover"]:
            return self.cut
        raise AssertionError("unexpected command " + " ".join(argv))


def make(fs=None, **o):
    r = FakeRunner(**o)
    f = fs or FakeFs()
    return ke.RealEnv(STATE, "/repo", "/repo/engine", runner=r, fs=f, clock=lambda: __import__("datetime").datetime(2026, 12, 1, 0, 20)), r, f


def go(env, **kw):
    return k.run(env, STATE, 5, 7, rows="rows.json", kv=True, cron_base="keeper-cron-7", **kw)


def cli(argv, **o):
    env, r, f = make(**o)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = k.main(argv, env_factory=lambda n: env)
    return rc, buf.getvalue(), r, f


RUN_NOKV = ["--run", "--expect", "5", "--ts", "7", "--state-dir", STATE]
RUN = RUN_NOKV + ["--kv"]      # row 2336 slice 8: a run needs --kv


class Adapters(unittest.TestCase):
    def test_a_to_d_ok_exact_commands_and_one_save(self):
        rc, out, r, f = cli(RUN)
        self.assertEqual(rc, 0, out)
        cmds = [c for c, _ in r.calls]
        self.assertIn(["git", "log", "origin/main", "--oneline"], cmds)
        self.assertIn(["crontab", "-l"], cmds)
        self.assertIn(["python3", "-m", "bifrost.cutover", "rows.json", "--ts", "7", "--expect", "5", "--kv"], cmds)
        self.assertEqual(sorted(f.writes), [BASE + ".txt", BASE + ".txt.md5"])
        self.assertEqual(f.files[BASE + ".txt"], BODY)
        self.assertIn(MD5(BODY), f.files[BASE + ".txt.md5"])
        for c in cmds:
            self.assertNotIn("--apply", c)

    def test_a_missing_blocker_exit_1(self):
        rc, out, r, f = cli(RUN, git=(0, LOG.replace("W9-4c", "other")))
        self.assertEqual(rc, 1)
        self.assertIn("W9-4c", out)
        self.assertEqual(f.writes, [])

    def test_b_missing_keeper_line_not_checked(self):
        rc, out, r, f = cli(RUN, cron=(0, "\n".join(FEEDS)))
        self.assertEqual(rc, 2)
        self.assertEqual(f.writes, [])

    def test_c_missing_feed_line_not_checked(self):
        rc, out, r, f = cli(RUN, cron=(0, "\n".join(KEEPER + FEEDS[:1])))
        self.assertEqual(rc, 2)
        self.assertIn("run-feed-clark.sh", out)

    def test_c_feed_log_last_line_nonzero_exit(self):
        rc, out, r, f = cli(RUN, tails={"feed.out": (0, "run done exit 0\n"), "feed-clark.out": (0, "run done exit 1\n")})
        self.assertEqual(rc, 2)
        self.assertIn("exit 1", out)

    def test_c_empty_or_unreadable_log_not_checked(self):
        self.assertEqual(cli(RUN, tails={"feed.out": (0, ""), "feed-clark.out": (0, "exit 0")})[0], 2)
        self.assertEqual(cli(RUN, tails={"feed.out": (1, ""), "feed-clark.out": (0, "exit 0")})[0], 2)

    def test_d_expect_mismatch_not_checked(self):
        rc, out, r, f = cli(RUN, cut=(2, "the list has 4 rows, --expect says 5"))
        self.assertEqual(rc, 2)
        rc, out, r, f = cli(RUN, cut=(0, "dry run: 4 moved, 0 already at 0, 0 not checked, 0 refused"))
        self.assertEqual(rc, 2)

    def test_b_existing_save_file_refused_never_overwritten(self):
        fs = FakeFs({BASE + ".txt": "old", BASE + ".txt.md5": "deadbeef  x"})
        env, r, f = make(fs=fs)
        res = go(env)
        self.assertEqual(res["stopped_at"], "B")
        self.assertEqual(res["record"]["B"]["status"], "not_checked")
        self.assertEqual(fs.files[BASE + ".txt"], "old")
        self.assertEqual(fs.writes, [])
        with self.assertRaises(FileExistsError):
            env.write_file(BASE + ".txt", "x")  # the adapter itself refuses too

    def test_b_existing_save_with_matching_md5_is_ok_no_write(self):
        fs = FakeFs({BASE + ".txt": BODY, BASE + ".txt.md5": MD5(BODY) + "  p\n"})
        env, r, f = make(fs=fs)
        self.assertEqual(go(env)["stopped_at"], "E")
        self.assertEqual(fs.writes, [])

    def test_go_and_rollback_still_exit_2_and_run_nothing(self):
        # the old intent kept: --go and --rollback without what they need still exit 2 and run nothing (now: --kv is needed, --db refused, --ts and --expect needed)
        for argv in (["--go", "Alan: go"] + RUN_NOKV, ["--go", "Alan: go", "--db", "x.sqlite"] + RUN_NOKV, ["--go", "Alan: go", "--kv", "--db", "x.sqlite"] + RUN_NOKV, ["--rollback", "--go", "x"],
                     ["--rollback", "--go", "x", "--ts", "7"], ["--rollback", "--go", "x", "--ts", "7", "--db", "x.sqlite"], ["--go", "Alan: go"], ["--go", "Alan: go", "--expect", "5"], ["--go", "  ", "--kv"] + RUN, ["--rollback", "--ts", "7"]):
            rc, out, r, f = cli(argv)
            self.assertEqual(rc, 2, argv)
            self.assertEqual(r.calls, [], argv)
            self.assertEqual(f.writes, [], argv)
        self.assertEqual(cli(["--run"])[0], 2)  # no --expect/--ts

    def test_real_fs_write_new_never_overwrites_an_existing_file(self):
        # Romanoff 01:08 (open(path, "x") changed to "w" passed all tests): the real RealFs, a real temp dir, no fake.
        with tempfile.TemporaryDirectory() as d:
            fs = ke.RealFs(d)
            path = d + "/keeper-cron-1.txt"
            fs.write_new(path, "first")
            with self.assertRaises(FileExistsError):
                fs.write_new(path, "second")
            self.assertEqual(Path(path).read_text(), "first")

    def test_no_write_outside_state_dir_and_no_apply(self):
        env, r, f = make()
        with self.assertRaises(PermissionError):
            ke.RealFs(STATE).write_new("/etc/x", "t")
        with self.assertRaises(PermissionError):
            ke.RealFs(STATE).write_new(STATE + "/../x", "t")
        with self.assertRaises(PermissionError):
            env.cutover_kv(["rows.json", "--ts", "1", "--kv", "--apply"])
        go(env)
        self.assertTrue(all(p.startswith(STATE + "/") for p in f.writes))

    def test_runner_error_is_not_checked_never_ok(self):
        for boom in ("git", "crontab", "tail", "python3"):
            env, r, f = make(boom=boom)
            res = go(env)
            self.assertIsNotNone(res["stopped_at"], boom)
            bad = [s for s, v in res["record"].items() if v["status"] != "ok"]
            self.assertEqual(res["record"][bad[0]]["status"], "not_checked", boom)
        rc, out, r, f = cli(RUN, boom="crontab")
        self.assertEqual(rc, 2)

    def test_nonzero_crontab_not_checked(self):
        self.assertEqual(cli(RUN, cron=(1, ""))[0], 2)

    def test_e_to_i_not_built(self):
        # old intent kept (steps E to I cannot act without --go); the adapters ARE built now, so the pin is: without allow_apply nothing past D acts
        env, r, f = make()
        with self.assertRaises(PermissionError):
            env.cutover_kv(["rows.json", "--ts", "1", "--kv", "--apply"])
        with self.assertRaises(PermissionError):
            env.cutover_kv(["rows.json", "--ts", "1", "--kv", "--apply"])
        self.assertEqual(env.move_test_ticket(), {"not_checked": "no test ticket given"})
        env.test_ticket = "9001"
        self.assertEqual(env.move_test_ticket(), {"not_checked": "moving the test ticket needs --go"})
        self.assertEqual(env.stop_board_writes()["status"], "not_checked")  # the default crontab has no board line
        self.assertEqual((f.writes, r.calls), ([], [(["crontab", "-l"], None)]))


if __name__ == "__main__":
    unittest.main()
