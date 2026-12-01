"""P6 (row 1825 follow-up): --go (steps E to H), --rollback (step I) and the persisted record of tools/keeper_off.py, with the real adapters of
tools/keeper_off_env.py driven by a FAKE runner, a FAKE fs and a FAKE crontab writer (or a temp dir). No real crontab, ledger, cutover, ps or tower path is touched."""
import contextlib
import datetime
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import keeper_off as k  # noqa: E402
import keeper_off_env as ke  # noqa: E402
import test_p6_keeper_off_adapters as ad  # noqa: E402

STATE = ad.STATE
INSIDE = STATE + "/dume-keeper-inside.json"
RECORD = STATE + "/keeper-off-record-7.jsonl"
CRON_FILE = ad.BASE + ".txt"
GO = ["--go", "Alan: go", "--run", "--expect", "5", "--ts", "7", "--state-dir", STATE, "--rows", "rows.json"]
APPLY_OK = (0, json.dumps({"rows": 5, "created": 5, "applied": True}))
APPLY_REFUSED = (2, json.dumps({"applied": False, "problems": ["ticket 1 already has events in the ledger"]}))


class GoRunner(ad.FakeRunner):
    def __init__(self, apply=APPLY_OK, ps=(0, "1 /bin/cron\n"), verifier=(0, "all ok\n"), drift=(0, "drift ok\n"), shadow=(0, "shadow\n"), live=None, boom_cmd=None, **o):
        super().__init__(**o)
        self.apply, self.ps, self.verifier, self.drift, self.shadow, self.live, self.boom_cmd = apply, ps, verifier, drift, shadow, live, boom_cmd

    def __call__(self, argv, cwd=None):
        if self.boom_cmd and argv[0] == self.boom_cmd:
            self.calls.append((list(argv), cwd))
            raise OSError("boom " + argv[0])
        if argv[:3] == ["python3", "-m", "bifrost.cutover"] and "--apply" in argv:
            self.calls.append((list(argv), cwd))
            return self.apply
        if argv[0] == "ps":
            self.calls.append((list(argv), cwd))
            return self.ps
        if argv[0] == "crontab" and self.live is not None:
            self.calls.append((list(argv), cwd))
            return 0, self.live
        if argv[:2] == ["python3", os.path.expanduser("~/wo/ledger_verify.py")]:
            self.calls.append((list(argv), cwd))
            return self.verifier
        if argv[:2] == ["python3", "tools/drift_daily.py"]:
            self.calls.append((list(argv), cwd))
            return self.drift
        if argv[:2] == ["python3", "tools/shadow_daily.py"]:
            self.calls.append((list(argv), cwd))
            return self.shadow
        return super().__call__(argv, cwd)

    def n(self, pred):
        return len([c for c, _ in self.calls if pred(c)])


class Env(ke.RealEnv):
    """RealEnv with the two unbuilt adapters faked, to test the flow past step H and the rollback."""
    def move_test_ticket(self):
        return {"from": 0, "to": 1}

    def stop_board_writes(self):
        self.stopped = True


class Writer:
    def __init__(self):
        self.texts = []

    def __call__(self, text):
        self.texts.append(text)
        return 0


def fresh_fs(extra=None):
    files = {INSIDE: json.dumps({"enabled": True}), STATE + "/ledger-verify-retired.txt": "by hand\n"}
    files.update(extra or {})
    return ad.FakeFs(files)


def build(fs, cls=Env, runner=None, writer=None, minute=20, **o):
    r = runner or GoRunner()
    w = writer or Writer()
    env = cls(STATE, "/repo", "/repo/engine", runner=r, fs=fs, clock=lambda: datetime.datetime(2026, 12, 1, 12, minute), allow_apply=True, record_name="keeper-off-record-7",
              crontab_writer=w, sleeper=lambda s: None, mtime=lambda p: 100, **o)
    return env, r, w


def cli(argv, fs=None, **o):
    fs = fs or fresh_fs()
    env, r, w = build(fs, **o)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = k.main(argv, env_factory=lambda n: env)
    return rc, out.getvalue(), r, fs, w


def record(fs):
    rec = {}
    for ln in fs.files.get(RECORD, "").splitlines():
        j = json.loads(ln)
        rec[j["step"]] = j["result"]
    return rec


class GoFlag(unittest.TestCase):
    def test_wrong_go_text_is_refused_and_nothing_is_written(self):
        for text in ("", "   ", "\t"):
            fs = fresh_fs()
            before = dict(fs.files)
            rc, out, r, _, w = cli(["--go", text] + GO[2:], fs=fs)
            self.assertEqual(rc, 2, text)
            self.assertIn("--go needs the text of Alan's word", out)
            self.assertEqual(r.calls, [])
            self.assertEqual((fs.files, fs.writes, fs.appends, fs.replaces, w.texts), (before, [], [], [], []))
        fs = fresh_fs()
        rc, out, r, _, w = cli(["--rollback", "--go", " ", "--ts", "7", "--state-dir", STATE], fs=fs)  # rollback too
        self.assertEqual((rc, r.calls, fs.appends, w.texts), (2, [], [], []))
        rc, out, r, _, w = cli(["--go", "Alan: go", "--expect", "5", "--state-dir", STATE], fs=fresh_fs())  # no --ts
        self.assertEqual((rc, r.calls), (2, []))

    def test_without_go_nothing_past_step_d_runs(self):
        rc, out, r, fs, w = cli(["--run", "--expect", "5", "--ts", "7", "--state-dir", STATE])
        self.assertEqual(sorted(record(fs)), ["A", "B", "C", "D"])
        self.assertEqual(r.n(lambda c: "--apply" in c or c[0] == "ps"), 0)
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": True})
        self.assertEqual((fs.replaces, w.texts), ([], []))

    def test_dry_default_writes_no_record_and_builds_no_env(self):
        def boom(n):
            raise AssertionError("env built in the dry run")
        with tempfile.TemporaryDirectory() as d:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = k.main(["--state-dir", d], env_factory=boom)
            self.assertEqual(rc, 0)
            self.assertEqual(os.listdir(d), [])
        self.assertIn("DRY plan", buf.getvalue())

    def test_apply_is_refused_by_the_adapter_without_go(self):
        env, r, w = build(fresh_fs())
        env.allow_apply = False
        with self.assertRaises(PermissionError):
            env.cutover(["rows.json", "--apply"])
        with self.assertRaises(PermissionError):
            env.cutover_kv(["rows.json", "--kv", "--apply"])
        self.assertEqual(r.calls, [])
        real_factory_env = None
        with tempfile.TemporaryDirectory() as d:  # the real factory: allow_apply follows the go text, nothing is run
            n = type("N", (), {"state_dir": d, "repo": ".", "engine_dir": "engine", "go": None, "ts": 7})()
            real_factory_env = k.real_env_factory(n)
            self.assertFalse(real_factory_env.allow_apply)
            n.go = "Alan: go"
            self.assertTrue(k.real_env_factory(n).allow_apply)


class GoRun(unittest.TestCase):
    def test_go_runs_e_to_h_through_fakes_and_records_each_result_to_the_file(self):
        rc, out, r, fs, w = cli(GO)
        rec = record(fs)
        self.assertEqual({s: rec[s]["status"] for s in "ABCDEFGH"}, dict.fromkeys("ABCDEFGH", "ok"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(fs.files[RECORD].splitlines()), 8 + 1)  # one line per step, F twice (started, then ok)
        self.assertEqual(r.n(lambda c: "--apply" in c), 1)
        self.assertEqual(json.loads(fs.files[INSIDE])["enabled"], False)
        self.assertEqual(fs.replaces, [INSIDE])
        self.assertTrue([p for p in fs.files if "dume-keeper-inside.saved" in p and not p.endswith(".md5")])
        self.assertEqual(r.n(lambda c: c[0] == "ps"), 1)
        self.assertEqual(w.texts, [])  # no crontab write outside the rollback
        self.assertIn("H: ok", out)
        self.assertNotIn("resuming", out)

    def test_each_step_is_appended_as_it_finishes_not_at_the_end(self):
        fs = fresh_fs()
        rc, out, r, _, w = cli(GO, fs=fs, runner=GoRunner(ps=(0, "9 python keeper.py once\n")))
        self.assertEqual(rc, 2)
        rec = record(fs)
        self.assertEqual(rec["E"]["status"], "not_checked")
        self.assertEqual(sorted(rec), ["A", "B", "C", "D", "E"])  # F to H never ran
        self.assertEqual(r.n(lambda c: "--apply" in c), 0)

    def test_a_second_process_start_resumes_at_the_first_non_ok_step(self):
        fs = fresh_fs()
        rc, out, r, _, _ = cli(GO, fs=fs, runner=GoRunner(ps=(0, "9 python keeper.py once\n")))
        self.assertEqual(rc, 2)
        # new process: new env + runner, same files; keeper stopped now
        rc, out, r2, _, _ = cli(GO, fs=fs, runner=GoRunner(), minute=25)  # a later minute: step E's saved-file name is new
        self.assertEqual(rc, 0, out)
        self.assertIn("keeper_off: resuming after step D: steps recorded ok: A, B, C, D", out)
        self.assertEqual(r2.n(lambda c: c[0] in ("git", "tail")), 0)  # A, C not run again
        self.assertEqual(r2.n(lambda c: c[:3] == ["python3", "-m", "bifrost.cutover"] and "--apply" not in c), 0)  # D not run again
        self.assertEqual(record(fs)["E"]["status"], "ok")
        self.assertEqual(r2.n(lambda c: "--apply" in c), 1)

    def test_a_persisted_f_record_refuses_a_second_apply_across_a_restart(self):
        fs = fresh_fs()
        cli(GO, fs=fs)  # F ok, then H ok: wipe H so a re-run has something to do
        fs.files[RECORD] += json.dumps({"step": "H", "result": {"status": "not_checked", "seen": "x", "command": "c"}}) + "\n"
        rc, out, r, _, _ = cli(GO, fs=fs)
        self.assertEqual(r.n(lambda c: "--apply" in c), 0)
        self.assertEqual(record(fs)["F"]["status"], "ok")
        # a cutover refusal is recorded and never retried, also after a restart
        fs = fresh_fs()
        rc, out, r, _, _ = cli(GO, fs=fs, runner=GoRunner(apply=APPLY_REFUSED))
        self.assertEqual(record(fs)["F"]["status"], "already_applied")
        self.assertEqual(rc, 2)
        for _ in range(2):
            rc, out, r, _, _ = cli(GO, fs=fs)
            self.assertEqual(r.n(lambda c: "--apply" in c), 0)
            self.assertEqual((rc, record(fs)["F"]["status"]), (2, "already_applied"))
        # run_step called directly on a restarted env: the persisted F is returned, the cutover is not called
        env, r, w = build(fs)
        res = k.run_step(env, "F", STATE, 5, 7, go="Alan: go", cron_base="keeper-cron-7")
        self.assertEqual((res["status"], r.n(lambda c: "--apply" in c)), ("already_applied", 0))

    def test_a_started_f_without_a_result_is_not_run_again(self):
        fs = fresh_fs()
        cli(GO[:0] + ["--run", "--expect", "5", "--ts", "7", "--state-dir", STATE], fs=fs)  # A to D recorded
        dead = {"status": "started", "seen": "cutover --apply is starting", "command": "c", "time": "x"}
        fs.files[RECORD] += json.dumps({"step": "E", "result": {"status": "ok", "seen": "s", "command": "c"}}) + "\n" + json.dumps({"step": "F", "result": dead}) + "\n"
        rc, out, r, _, _ = cli(GO, fs=fs)
        self.assertEqual(r.n(lambda c: "--apply" in c), 0)
        self.assertEqual(record(fs)["F"]["status"], "not_checked")
        self.assertIn("check the ledger by hand", record(fs)["F"]["seen"])
        self.assertEqual(rc, 2)

    def test_f_is_saved_as_started_before_the_apply_runs(self):
        fs = fresh_fs()
        seen = []

        class Peek(GoRunner):
            def __call__(s, argv, cwd=None):
                if "--apply" in argv:
                    seen.append(record(fs).get("F", {}).get("status"))
                return super().__call__(argv, cwd)
        cli(GO, fs=fs, runner=Peek())
        self.assertEqual(seen, ["started"])


class Rollback(unittest.TestCase):
    def saved(self, body=ad.BODY, md5=None):
        return {CRON_FILE: body, CRON_FILE + ".md5": (md5 or ad.MD5(ad.BODY)) + "  p\n"}

    def test_rollback_restores_the_saved_line_only_if_md5_matches(self):
        live = "\n".join(ad.FEEDS) + "\n"
        fs = fresh_fs(self.saved())
        rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--ts", "7", "--state-dir", STATE], fs=fs, runner=GoRunner(live=live))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(w.texts), 1)
        for ln in ad.KEEPER + ad.FEEDS:
            self.assertIn(ln, w.texts[0].splitlines())
        self.assertEqual(record(fs)["I"]["status"], "ok")
        self.assertTrue([p for p in fs.files if "crontab-before-restore" in p])  # the live crontab was saved first
        self.assertEqual(fs.files[CRON_FILE], ad.BODY)
        # tampered copy: nothing is put back
        fs = fresh_fs(self.saved(body=ad.BODY + "x"))
        rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--ts", "7", "--state-dir", STATE], fs=fs, runner=GoRunner(live=live))
        self.assertEqual((rc, w.texts), (2, []))
        self.assertEqual(record(fs)["I"]["status"], "not_checked")

    def test_rollback_with_the_real_unbuilt_board_stop_puts_nothing_back(self):
        fs = fresh_fs(self.saved())
        rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--ts", "7", "--state-dir", STATE], fs=fs, cls=ke.RealEnv, runner=GoRunner(live=""))
        self.assertEqual((rc, w.texts), (2, []))
        self.assertEqual(record(fs)["I"]["status"], "not_checked")

    def test_rollback_needs_go_text(self):
        fs = fresh_fs(self.saved())
        rc, out, r, _, w = cli(["--rollback", "--ts", "7", "--state-dir", STATE], fs=fs)
        self.assertEqual((rc, r.calls, w.texts), (2, [], []))


class BadRecord(unittest.TestCase):
    def test_a_corrupt_or_unreadable_record_stops_not_checked_never_ok(self):
        for bad in ("not json\n", '{"step": "A", "result": {"status": "ok"}}\n{"step": "B", "res', '[1]\n', '{"step": "A", "result": "ok"}\n'):
            fs = fresh_fs({RECORD: bad})
            before = fs.files[RECORD]
            rc, out, r, _, w = cli(GO, fs=fs)
            self.assertEqual(rc, 2, bad)
            self.assertIn("record file unreadable", out)
            self.assertNotIn(": ok", out)
            self.assertEqual(r.calls, [], bad)  # nothing ran, A included
            self.assertEqual((fs.files[RECORD], fs.appends, fs.replaces), (before, [], []))
            rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--ts", "7", "--state-dir", STATE], fs=fresh_fs({RECORD: bad}))
            self.assertEqual((rc, r.calls, w.texts), (2, [], []), bad)
        env, _, _ = build(fresh_fs({RECORD: "x\n"}))
        with self.assertRaises(ke.RecordUnreadable):
            env.load_record()

    def test_an_unreadable_record_does_not_look_like_an_empty_one(self):
        class Fs(ad.FakeFs):
            def read(self, p):
                raise PermissionError(p)
        fs = Fs({INSIDE: "{}", RECORD: "{}"})
        env, r, w = build(fs)
        with self.assertRaises(ke.RecordUnreadable):
            env.load_record()


class RealFsInTempDir(unittest.TestCase):
    def test_record_roundtrip_append_only_and_replace_keeps_mode(self):
        with tempfile.TemporaryDirectory() as d:
            env = ke.RealEnv(d, "/repo", "/repo/engine", runner=lambda a, cwd=None: self.fail("runner called"), record_name="rec")
            self.assertEqual(env.load_record(), {})
            env.save_record({"A": {"status": "ok", "seen": "s", "command": "c"}})
            env.save_record({"A": {"status": "ok", "seen": "s", "command": "c"}, "B": {"status": "refused", "seen": "s", "command": "c"}})
            lines = Path(d, "rec.jsonl").read_text().splitlines()
            self.assertEqual(len(lines), 2)  # unchanged A is not appended again
            self.assertEqual(ke.RealEnv(d, "/repo", "/repo/engine", record_name="rec").load_record()["B"]["status"], "refused")  # a new process reads it
            Path(d, "rec.jsonl").write_text(lines[0] + "\n{broken")
            with self.assertRaises(ke.RecordUnreadable):
                env.load_record()
            f = Path(d, "inside.json")
            f.write_text("old")
            f.chmod(0o640)
            ke.RealFs(d).replace(str(f), "new")
            self.assertEqual((f.read_text(), stat.S_IMODE(f.stat().st_mode)), ("new", 0o640))
            self.assertEqual(sorted(os.listdir(d)), ["inside.json", "rec.jsonl"])  # no temp file left
            with self.assertRaises(PermissionError):
                ke.RealFs(d).replace("/etc/passwd", "x")
            with self.assertRaises(PermissionError):
                ke.RealFs(d).append(d + "/../x", "x")


if __name__ == "__main__":
    unittest.main()
