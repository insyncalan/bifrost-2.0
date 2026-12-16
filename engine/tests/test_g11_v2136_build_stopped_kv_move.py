"""Row 2136b (G11): tools/build_progress_tick.py --apply, after red_marker.send_back answers accepted or duplicate for a stop, runs the bundle (gate_fail_orders.plan_bundle argv)
and ONLY when it succeeded moves the KV row 2 -> 1 through back_move.run_kv (never a direct KV write). Fakes for the runner, the bundle command and the KV; a temp sqlite ledger; no network.
Interface these tests pin: main(..., runner=fn(argv)->int, kv_open=fn()->kvl); the results entry carries `branch`; --bundle-dir DIR names the state folder;
the tool calls back_move.run_kv(kvl, ticket, "1", apply=<bool>) as a module attribute. The once-key is <t>:BUILD_STOPPED:<since>. No test is skipped."""
import datetime
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_progress_tick  # noqa: E402
import exit_tick_run  # noqa: E402
from bifrost import back_move  # noqa: E402

REAL_BRANCH_IN_MIRROR = build_progress_tick.branch_in_mirror
REAL_FETCH_BRANCH = build_progress_tick.fetch_branch      # the setUp patches the module's name; this keeps the real read for its own test
NAMED = ["tests/t.py::A", "tests/t.py::B", "tests/t.py::C", "tests/t.py::D"]
ROWS = {"10": {"stage": 2, "stage_numbering": 2}}
SINCE = 1_700_000_000
NOW = 1_700_050_000


def entry(hour=5, branch=None, since=SINCE):      # row 2362: no `branch` key = row-<ticket>
    e = {"named": NAMED, "results": {t: "pass" for t in NAMED[:3]}, "hour": hour, "history": [3], "since": since}
    if branch is not None:
        e["branch"] = branch
    return e


class Boom(Exception):
    pass


class FakeGuard:
    def __getattr__(self, name):
        def refuse(*a, **k):
            raise Boom("guard write " + name)
        return refuse


class FakeKV:
    """get/move are the only doors; put and every guard write raise."""
    def __init__(self):
        self.moves, self.closed = [], 0
        self.guard = FakeGuard()
        self.row = {"stage": 2, "stage_numbering": 2}

    def get(self, t):
        return (dict(self.row), 1) if self.row is not None else None

    def move(self, *a, **k):
        self.moves.append((a, k))

    def put(self, *a, **k):
        raise Boom("direct put")

    def update(self, *a, **k):
        raise Boom("direct update")

    def close(self):
        self.closed += 1


class Base(unittest.TestCase):
    def setUp(self):
        _p1 = mock.patch.object(build_progress_tick, "fetch_branch", lambda b: 0)      # row 2363: no Dum-E and no mirror in these tests; the fetch answers 0 and the mirror holds row-<t>
        _p2 = mock.patch.object(build_progress_tick, "branch_in_mirror", lambda b, mirror=None: True)
        _p1.start(), _p2.start()
        self.addCleanup(_p1.stop), self.addCleanup(_p2.stop)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = d.name
        self.lines, self.ran, self.opened = [], [], []
        self.switch = os.path.join(self.dir, "stop.switch")
        with open(self.switch, "w") as f:
            f.write("on\n")
        self.kv = FakeKV()
        self.bundle_rc = 0
        self.runlog = os.path.join(self.dir, "run.jsonl")      # row 2336 slice 7: --kv --apply needs 3 clean dry runs in the run log (row 2342); the old --db path had no such gate
        self.fresh_log()

    def fresh_log(self):
        with open(self.runlog, "w") as f:
            for m in (3, 2, 1):
                f.write(json.dumps({"ts": datetime.datetime.fromtimestamp(NOW - 60 * m, exit_tick_run.DUBAI).strftime(exit_tick_run.TS_FORMAT), "mode": "dry", "rc": 0}) + "\n")

    def runner(self, argv):
        self.ran.append(list(argv))
        return self.bundle_rc

    def kv_open(self):
        self.opened.append(1)
        return self.kv

    def results(self, obj):
        p = os.path.join(self.dir, "results.json")
        with open(p, "w") as f:
            json.dump(obj, f)
        return p

    def run_main(self, ent, extra=("--apply",), dbargs=True, runner=True, kv=True):
        self.fresh_log()      # every run starts from 3 clean dry runs (a run appends its own line)
        argv = ["--results", self.results({"10": ent}), "--bundle-dir", os.path.join(self.dir, "state")]
        argv += list(extra)
        if dbargs and "--apply" in extra:
            argv += ["--kv", "--runlog", self.runlog, "--switch", self.switch]
        kw = {}
        if runner:
            kw["runner"] = self.runner
        if kv:
            kw["kv_open"] = self.kv_open
        return build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, **kw)

    def spy(self, code=0, lines=("applied 10: KV stage 2 -> 1",)):
        return mock.patch.object(back_move, "run_kv", create=True, return_value=(code, list(lines)))

    def text(self):
        return "\n".join(self.lines)


class BuildStoppedKvMove(Base):
    def test_dry_prints_would_lines_and_writes_nothing(self):
        with self.spy() as rk:
            rc = self.run_main(entry(), extra=())
        self.assertEqual(rc, 0, self.lines)
        self.assertIn("would write: ticket 10 BUILD_STOPPED hour 5", self.lines)
        self.assertTrue(any(l.startswith("would") and "bundle" in l for l in self.lines), self.lines)
        self.assertTrue(any(l.startswith("would") and "KV" in l and "2" in l and "1" in l for l in self.lines), self.lines)
        self.assertEqual((self.ran, self.kv.moves, rk.call_count, self.opened), ([], [], 0, []))

    def test_bundle_ok_then_run_kv_called_once(self):
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(self.ran[0][3:5], ["bundle", "create"])
        self.assertEqual(self.ran[0][-1], "refs/mirror/heads/row-10")
        self.assertEqual(self.ran[0][5], "--")      # row 2136b review: the path and the branch follow `--`
        self.assertIn("build-stop-10-%d.bundle" % SINCE, self.ran[0][-2])
        self.assertEqual(rk.call_count, 1)
        a, k = rk.call_args
        self.assertIs(getattr(a[0], "kv", a[0]), self.kv)      # row 2136b review: the guarded move is pinned to the revision read (a thin wrapper of the same KV)
        self.assertEqual(tuple(a[1:3]), ("10", "1"))
        self.assertTrue(k.get("apply") is True or (len(a) > 3 and a[3] is True), rk.call_args)
        self.assertIn("applied 10: KV stage 2 -> 1", self.text())

    def test_bundle_is_made_before_the_move_order_pinned(self):
        # row 2136 AP2: ORDER. One shared log: the bundle command must come first, the file must exist when run_kv runs, and the real KV move comes after both.
        log = []

        def runner(argv):
            log.append("bundle")
            with open(argv[-2], "w") as f:      # row 2363: argv = git --git-dir <mirror> bundle create -- <path> <ref>
                f.write("bundle")
            return 0

        def run_kv(kvl, t, to, **k):
            log.append("run_kv")
            log.append("bundle file exists" if os.path.exists(os.path.join(self.dir, "state", "build-stop-10-%d.bundle" % SINCE)) else "bundle file missing")
            return 0, ["applied 10: KV stage 2 -> 1"]

        with mock.patch.object(back_move, "run_kv", create=True, side_effect=run_kv):
            self.runner = runner
            rc = self.run_main(entry())
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(log, ["bundle", "run_kv", "bundle file exists"])

    def test_failed_bundle_never_reaches_the_move_in_the_order_log(self):
        log = []

        def runner(argv):
            log.append("bundle")
            return 1

        def run_kv(*a, **k):
            log.append("run_kv")
            return 0, []

        with mock.patch.object(back_move, "run_kv", create=True, side_effect=run_kv):
            self.runner = runner
            rc = self.run_main(entry())
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual((log, self.kv.moves), (["bundle"], []))

    def test_bundle_fails_then_no_move_not_checked_rc2(self):
        self.bundle_rc = 1
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(rk.call_count, 0)
        self.assertEqual(self.kv.moves, [])
        self.assertTrue(any("NOT CHECKED" in l and "10" in l and "bundle" in l for l in self.lines), self.lines)

    def test_branch_absent_or_unreadable_is_not_checked_no_move(self):      # row 2362: the name is kept (honesty_check: no test deleted); an ABSENT branch is now row-<t> (test_an_absent_branch_is_row_t...), so the bad values are the non-row-<t> ones
        for ent_branch in ("", "bad..branch", "x.lock", 7, "has space", "team-x-10", "row-11"):
            with self.subTest(branch=ent_branch):
                self.lines.clear(), self.ran.clear()
                with self.spy() as rk:
                    rc = self.run_main(entry(branch=ent_branch), extra=("--apply",))
                self.assertEqual(rc, 2, self.lines)
                self.assertEqual((self.ran, rk.call_count, self.kv.moves), ([], 0, []))
                self.assertTrue(any("NOT CHECKED" in l and "branch" in l for l in self.lines), self.lines)

    def test_an_absent_branch_is_row_t_and_the_local_branch_is_bundled(self):      # row 2362 AP1
        with self.spy() as rk:
            rc = self.run_main(entry(branch=None), extra=("--apply",))
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(self.ran[0][-1], "refs/mirror/heads/row-10")
        self.assertEqual(rk.call_count, 1)

    def test_no_local_row_t_branch_is_not_checked_dry_and_apply_nothing_bundled_nothing_moved(self):      # row 2362 AP3, row 2363: the name is kept; a failed fetch, or a ref still missing in the mirror
        for fetch_rc, in_mirror, why in ((1, True, "the fetch of row-10 through Dum-E failed"), (0, False, "the mirror has no refs/mirror/heads/row-10")):
            for extra in ((), ("--apply",)):
                with self.subTest(why=why, extra=extra):
                    self.lines.clear(), self.ran.clear()
                    with mock.patch.object(build_progress_tick, "fetch_branch", lambda b, rc=fetch_rc: rc), \
                            mock.patch.object(build_progress_tick, "branch_in_mirror", lambda b, mirror=None, ok=in_mirror: ok), self.spy() as rk:
                        rc = self.run_main(entry(), extra=extra)
                    self.assertEqual(rc, 2, self.lines)
                    self.assertEqual((self.ran, rk.call_count, self.kv.moves), ([], 0, []))
                    self.assertEqual(len([l for l in self.lines if why in l]), 1, self.lines)
                    self.assertFalse(any(l.startswith("would bundle") or l.startswith("bundled") for l in self.lines), self.lines)

    def test_the_stop_is_fetched_first_and_bundled_from_the_mirror_ref(self):      # row 2363 AP1 + AP2
        fetched = []
        with mock.patch.object(build_progress_tick, "fetch_branch", lambda b: fetched.append(b) or 0), mock.patch.dict(os.environ, {"DUME_MIRROR": "/m"}), self.spy() as rk:
            rc = self.run_main(entry(), extra=("--apply",))
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(fetched, ["row-10"])
        argv = self.ran[0]
        self.assertEqual(argv[:4], ["git", "--git-dir", "/m/insyncalan__bifrost-2.0.git", "bundle"])
        self.assertEqual((argv[5], argv[-1]), ("--", "refs/mirror/heads/row-10"))

    def test_local_branch_exists_on_a_real_repo(self):      # row 2362 AP3, row 2363: the name is kept; the read is now the mirror ref of a REAL bare repo
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            gd = os.path.join(d, "insyncalan__bifrost-2.0.git")
            g = ["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
            subprocess.run(g + ["init", "-q", "-b", "main"], check=True)
            subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "a"], check=True)
            subprocess.run(["git", "clone", "-q", "--bare", d, gd], check=True)
            sha = subprocess.run(["git", "--git-dir", gd, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
            subprocess.run(["git", "--git-dir", gd, "update-ref", "refs/mirror/heads/row-10", sha], check=True)
            self.assertTrue(REAL_BRANCH_IN_MIRROR("row-10", d))
            self.assertFalse(REAL_BRANCH_IN_MIRROR("row-11", d))
            self.assertFalse(REAL_BRANCH_IN_MIRROR("row-10", "/nonexistent-dir"))

    def test_fetch_branch_runs_dume_git_fetch_with_the_full_repo_name_and_never_raises(self):      # row 2363 AP1
        seen = []

        def fake_run(argv, **kw):
            seen.append((argv, kw.get("timeout")))
            return mock.Mock(returncode=0)
        with mock.patch.object(build_progress_tick.subprocess, "run", fake_run):
            self.assertEqual(REAL_FETCH_BRANCH("row-10"), 0)
        self.assertEqual(seen, [(["dume", "git", "fetch", "row-10", "--repo", "insyncalan/bifrost-2.0"], 120)])
        with mock.patch.object(build_progress_tick.subprocess, "run", side_effect=OSError("no dume")):
            self.assertEqual(REAL_FETCH_BRANCH("row-10"), 1)

    def test_rerun_is_duplicate_no_second_move(self):
        with self.spy() as rk:
            self.assertEqual(self.run_main(entry()), 0, self.lines)
            self.lines.clear()
            rc = self.run_main(entry())
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual((len(self.ran), rk.call_count), (1, 1))
        self.assertTrue(any(l.startswith("already written: ticket 10 BUILD_STOPPED") for l in self.lines), self.lines)

    def test_run_kv_refusal_is_not_checked(self):
        for code, msg in ((1, "10: REFUSED by the guard: x (nothing written)"), (2, "10: NOT CHECKED: the write failed: Boom: y (nothing written)")):
            with self.subTest(code=code):
                self.lines.clear(), self.ran.clear()
                with self.spy(code, [msg]) as rk:
                    rc = self.run_main(entry())
                self.assertEqual(rc, 2, self.lines)
                self.assertEqual(rk.call_count, 1)
                self.assertTrue(any("NOT CHECKED" in l and "10" in l for l in self.lines), self.lines)
                self.assertNotIn("applied", self.text())

    def test_no_direct_kv_write(self):
        # the real run_kv goes through kvl.move; a put or a guard write raises and would show as a crash line
        rc = self.run_main(entry())
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(len(self.kv.moves), 1)
        self.assertEqual(self.kv.moves[0][0][:2], ("10", "1"))
        self.assertNotIn("crashed", self.text())
        self.assertNotIn("Boom", self.text())

    def test_engine_stage_must_be_exactly_2(self):
        # the live row is read again at apply time: stage 3 (qa), 4 (ready_to_merge, rework), numbering 1, no row and a junk stage are NOT CHECKED, no bundle, no move
        rows = {"stage 3 qa": {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}, "stage 3 provisional": {"stage": 3, "stage_numbering": 2},
                "stage 4 rtm": {"stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge"}, "stage 4R": {"stage": 4, "stage_numbering": 2, "sub_state": "rework"},
                "stage 1": {"stage": 1, "stage_numbering": 2}, "numbering 1": {"stage": 2, "stage_numbering": 1}, "no numbering": {"stage": 2},
                "junk stage": {"stage": "x", "stage_numbering": 2}, "no row": None}
        for name, row in rows.items():
            with self.subTest(row=name):
                self.lines.clear(), self.ran.clear()
                self.kv.row = row
                with self.spy() as rk:
                    rc = self.run_main(entry())
                self.assertEqual(rc, 2, self.lines)
                self.assertEqual((self.ran, rk.call_count, self.kv.moves), ([], 0, []))
                self.assertTrue(any("NOT CHECKED" in l and "10" in l for l in self.lines), self.lines)
                self.assertNotIn("applied", self.text())

    def test_failed_bundle_may_be_retried_a_done_stop_may_not(self):
        self.bundle_rc = 1
        with self.spy() as rk:
            self.assertEqual(self.run_main(entry()), 2, self.lines)
            self.bundle_rc = 0
            self.lines.clear()
            self.assertEqual(self.run_main(entry()), 0, self.lines)      # nothing was recorded by the failed run: the retry bundles and moves
            self.assertEqual((len(self.ran), rk.call_count), (2, 1))
            self.assertTrue(os.path.exists(os.path.join(self.dir, "state", "build-stop-10-%d.done" % SINCE)))

    def test_no_bundle_dir_is_not_checked_no_move(self):
        argv = ["--results", self.results({"10": entry()}), "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch]
        with self.spy() as rk:
            rc = build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=self.runner, kv_open=self.kv_open)
        self.assertEqual(rc, 2, self.lines)
        self.assertEqual((self.ran, rk.call_count), ([], 0))
        self.assertTrue(any("NOT CHECKED" in l and "bundle-dir" in l for l in self.lines), self.lines)

    def test_kv_not_reachable_is_not_checked_no_bundle(self):
        from bifrost import kv_ledger

        def down():
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        with self.spy() as rk:
            argv = ["--results", self.results({"10": entry()}), "--bundle-dir", os.path.join(self.dir, "state"), "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch]
            rc = build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=self.runner, kv_open=down)
        self.assertEqual((rc, self.ran, rk.call_count), (2, [], 0), self.lines)

    def test_kill_switch_missing_nothing_runs(self):
        os.remove(self.switch)
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual((rc, self.ran, rk.call_count, self.opened), (2, [], 0, []), self.lines)

    def test_without_apply_nothing_runs(self):
        with self.spy() as rk:
            self.run_main(entry(), extra=())
        self.assertEqual((self.ran, rk.call_count, self.kv.moves, self.opened), ([], 0, [], []))

    def test_hour_5_stop_only(self):
        for hour in (0, 1, 4):
            with self.subTest(hour=hour):
                self.lines.clear()
                with self.spy() as rk:
                    self.run_main(entry(hour=hour))
                self.assertEqual((self.ran, rk.call_count, self.kv.moves), ([], 0, []))
        with self.spy() as rk:
            self.run_main(entry(hour=5))
        self.assertEqual((len(self.ran), rk.call_count), (1, 1))


class ReviewFixes(Base):
    """Review round on 1002: a refused or stage-wrong live run writes nothing to the ledger; small hardening of the switch, the once-file, the git argv and the stage read."""
    def test_a_apply_without_bundle_dir_writes_nothing_to_sqlite(self):
        argv = ["--results", self.results({"10": entry()}), "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch]
        with self.spy() as rk:
            rc = build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=self.runner, kv_open=self.kv_open)
        self.assertEqual((rc, self.ran, rk.call_count, self.kv.moves), (2, [], 0, []), self.lines)
        self.assertTrue(any("bundle-dir" in l for l in self.lines), self.lines)

    def test_a_stage_3_row_writes_nothing_to_sqlite(self):
        self.kv.row = {"stage": 3, "stage_numbering": 2, "sub_state": "qa"}
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual((rc, self.ran, rk.call_count, self.kv.moves), (2, [], 0, []), self.lines)
        self.assertTrue(any("NOT CHECKED" in l and "stage" in l for l in self.lines), self.lines)

    def test_a_bad_branch_writes_nothing_to_sqlite(self):
        with self.spy():
            rc = self.run_main(entry(branch="bad..branch"))
        self.assertEqual(rc, 2, self.lines)

    def test_b_empty_switch_file_is_refused(self):
        open(self.switch, "w").close()
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual((rc, self.ran, rk.call_count, self.opened), (2, [], 0, []), self.lines)
        self.assertTrue(any(l.startswith("REFUSED") for l in self.lines), self.lines)

    def test_c_done_symlink_or_folder_is_not_done(self):
        """round 2: a symlink or a folder at the once-record path is NOT CHECKED (nothing written, no bundle, no move), no longer 'not done'."""
        state = os.path.join(self.dir, "state")
        os.makedirs(state)
        done = os.path.join(state, "build-stop-10-%d.done" % SINCE)
        for kind in ("symlink", "folder"):
            with self.subTest(kind=kind):
                if os.path.lexists(done):
                    os.remove(done) if os.path.islink(done) else os.rmdir(done)
                if kind == "symlink":
                    real = os.path.join(self.dir, "real.txt")
                    open(real, "w").close()
                    os.symlink(real, done)
                else:
                    os.mkdir(done)
                self.lines.clear(), self.ran.clear()
                with self.spy() as rk:
                    rc = self.run_main(entry())
                self.assertEqual((rc, self.ran, rk.call_count), (2, [], 0), self.lines)
                self.assertTrue(any("NOT CHECKED" in l for l in self.lines), self.lines)

    def test_c_a_regular_done_file_still_counts(self):
        state = os.path.join(self.dir, "state")
        os.makedirs(state)
        with open(os.path.join(state, "build-stop-10-%d.done" % SINCE), "w") as f:
            f.write("x\n")
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual((rc, self.ran, rk.call_count), (0, [], 0), self.lines)
        self.assertTrue(any(l.startswith("already written") for l in self.lines), self.lines)

    def test_d_bundle_argv_has_double_dash_and_dash_dir_is_safe(self):
        argv = ["--results", self.results({"10": entry()}), "--bundle-dir=-dash", "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch]
        cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            with self.spy():
                build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=self.runner, kv_open=self.kv_open)
        finally:
            os.chdir(cwd)
        self.assertEqual(len(self.ran), 1, self.lines)
        a = self.ran[0]
        self.assertEqual(a[3:6], ["bundle", "create", "--"], a)
        self.assertEqual(len(a), 8, a)
        self.assertFalse(a[-2].startswith("-"), a)      # the path (an absolute path, never a leading dash)
        self.assertEqual(a[-1], "refs/mirror/heads/row-10")

    def test_d_real_git_makes_the_bundle_with_the_double_dash_argv(self):
        import subprocess
        repo = os.path.join(self.dir, "repo")      # row 2363: the bundle is made in the MIRROR (a real bare repo under DUME_MIRROR) from refs/mirror/heads/row-10
        os.makedirs(repo)
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(g + ["init", "-q", "-b", "main"], cwd=repo, check=True)
        subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "c"], cwd=repo, check=True)
        mirror = os.path.join(self.dir, "mirror")
        os.makedirs(mirror)
        gd = os.path.join(mirror, "insyncalan__bifrost-2.0.git")
        subprocess.run(["git", "clone", "-q", "--bare", repo, gd], check=True)
        sha = subprocess.run(["git", "--git-dir", gd, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["git", "--git-dir", gd, "update-ref", "refs/mirror/heads/row-10", sha], check=True)
        argv = ["--results", self.results({"10": entry()}), "--bundle-dir=-dash", "--repo", repo, "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch]
        cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            with self.spy(), mock.patch.dict(os.environ, {"DUME_MIRROR": mirror}):
                rc = build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, kv_open=self.kv_open)
        finally:
            os.chdir(cwd)
        self.assertEqual(rc, 0, self.lines)
        made = [os.path.join(r, f) for r, _, fs in os.walk(self.dir) for f in fs if f.endswith(".bundle")]
        self.assertEqual(len(made), 1, self.lines)
        self.assertEqual(subprocess.run(["git", "bundle", "verify", made[0]], cwd=repo, capture_output=True).returncode, 0)
        self.assertIn("refs/mirror/heads/row-10", subprocess.run(["git", "bundle", "list-heads", made[0]], cwd=repo, capture_output=True, text=True).stdout)

    def test_e_the_move_is_pinned_to_the_revision_that_was_read(self):
        rc = self.run_main(entry())
        self.assertEqual(rc, 0, self.lines)
        self.assertEqual(len(self.kv.moves), 1)
        self.assertEqual(self.kv.moves[0][1].get("if_rev"), 1, self.kv.moves)

    def test_e_a_row_changed_between_the_reads_is_not_moved(self):
        from bifrost import kv_ledger
        kv = self.kv
        calls = []

        def get(t):
            calls.append(t)
            return ({"stage": 2, "stage_numbering": 2}, len(calls))      # the revision moves on with every read

        def move(t, step, cmd, reason, apply=False, if_rev=None, **k):
            got = get(t)
            if if_rev is not None and got[1] != if_rev:
                raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % t)
            kv.moves.append(((t, step), k))
        kv.get, kv.move = get, move
        rc = self.run_main(entry())
        self.assertEqual((rc, kv.moves), (2, []), self.lines)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "build-stop-10-%d.done" % SINCE)))


class ReviewRound2(Base):
    """Round 2 on 1002: the bundle dir is checked before the event, the once-file is never followed or rewritten, the move is pinned to the first KV read."""

    def run_dir(self, bdir):
        argv = ["--results", self.results({"10": entry()}), "--bundle-dir", bdir, "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch]
        with self.spy() as rk:
            rc = build_progress_tick.main(argv, reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=self.runner, kv_open=self.kv_open)
        return rc, rk

    def test_a_bundle_dir_that_cannot_be_made_writes_nothing(self):
        blocker = os.path.join(self.dir, "blocker")
        open(blocker, "w").close()
        rc, rk = self.run_dir(os.path.join(blocker, "sub"))      # the parent is a file: the folder can never be made
        self.assertEqual((rc, self.ran, rk.call_count, self.kv.moves), (2, [], 0, []), self.lines)
        self.assertTrue(any(l.startswith("REFUSED") for l in self.lines), self.lines)

    def test_a_unwritable_bundle_dir_writes_nothing(self):
        d = os.path.join(self.dir, "ro")
        os.makedirs(d)
        os.chmod(d, 0o500)
        self.addCleanup(os.chmod, d, 0o700)
        real = os.access
        with mock.patch.object(os, "access", side_effect=lambda p, m, *x, **k: False if os.fspath(p) == d else real(p, m, *x, **k)):
            rc, rk = self.run_dir(d)
        self.assertEqual((rc, self.ran, rk.call_count, self.kv.moves), (2, [], 0, []), self.lines)
        self.assertTrue(any(l.startswith("REFUSED") for l in self.lines), self.lines)

    def test_a_missing_bundle_dir_that_can_be_made_is_made(self):
        d = os.path.join(self.dir, "fresh", "deeper")
        rc, rk = self.run_dir(d)
        self.assertEqual((rc, rk.call_count, os.path.isdir(d)), (0, 1, True), self.lines)

    def test_c_dangling_done_symlink_is_not_written_through(self):
        state = os.path.join(self.dir, "state")
        os.makedirs(state)
        target = os.path.join(self.dir, "target-never-made")
        os.symlink(target, os.path.join(state, "build-stop-10-%d.done" % SINCE))
        with self.spy() as rk:
            rc = self.run_main(entry())
        self.assertEqual((rc, self.ran, rk.call_count, self.kv.moves), (2, [], 0, []), self.lines)
        self.assertFalse(os.path.lexists(target))
        self.assertTrue(any("NOT CHECKED" in l for l in self.lines), self.lines)

    def test_c_dangling_symlink_appearing_after_the_move_is_not_written_through(self):
        state = os.path.join(self.dir, "state")
        target = os.path.join(self.dir, "target-never-made")

        def bundle(argv):
            self.ran.append(list(argv))
            os.symlink(target, os.path.join(state, "build-stop-10-%d.done" % SINCE))      # planted after the first check
            return 0
        with self.spy():
            rc = build_progress_tick.main(["--results", self.results({"10": entry()}), "--bundle-dir", state, "--apply", "--kv", "--runlog", self.runlog, "--switch", self.switch],
                                          reader=lambda: (ROWS, []), out=self.lines.append, clock=lambda: NOW, runner=bundle, kv_open=self.kv_open)
        self.assertEqual(rc, 2, self.lines)
        self.assertFalse(os.path.lexists(target))
        self.assertTrue(any("once-record" in l for l in self.lines), self.lines)

    def test_e2_the_pin_is_the_first_read_taken_before_the_event(self):
        """the row's revision is 1 at the first read and 2 at every later read: the move carries if_rev 1 and the stub refuses it."""
        from bifrost import kv_ledger
        kv, reads = self.kv, []

        def get(t):
            reads.append(t)
            return ({"stage": 2, "stage_numbering": 2}, 1 if len(reads) == 1 else 2)

        def move(t, step, cmd, reason, apply=False, if_rev=None, **k):
            if if_rev != get(t)[1]:
                raise kv_ledger.NotChecked("NOT CHECKED: ticket %s changed since the read (revision), nothing written" % t)
            kv.moves.append(((t, step), k))
        kv.get, kv.move = get, move
        rc = self.run_main(entry())
        self.assertEqual((rc, kv.moves), (2, []), self.lines)
        self.assertTrue(any("NOT CHECKED" in l for l in self.lines), self.lines)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "state", "build-stop-10-%d.done" % SINCE)))
        self.assertEqual(reads[0], "10")

    def test_e2_run_kv_gets_the_event_id_and_the_first_read(self):
        with self.spy() as rk:
            self.run_main(entry())
        self.assertEqual(rk.call_count, 1)
        self.assertEqual(rk.call_args[1].get("event_id"), "10:BUILD_STOPPED:%d" % SINCE)
        self.assertEqual(rk.call_args[0][0].get("10"), ({"stage": 2, "stage_numbering": 2}, 1))


if __name__ == "__main__":
    unittest.main()
