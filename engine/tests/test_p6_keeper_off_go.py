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
GO = ["--go", "Alan: go", "--kv", "--run", "--expect", "5", "--ts", "7", "--state-dir", STATE, "--rows", "rows.json"]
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
        if argv[:3] == ["python3", "-m", "bifrost.cutover"] and "--kv" in argv:
            self.calls.append((list(argv), cwd))
            if "--apply" not in argv:
                return 0, "dry run: 5 moved, 0 already at 0, 0 not checked, 0 refused\n"
            return (0, "applied: 5 moved, 0 already at 0, 0 not checked, 0 refused\n") if self.apply[0] == 0 else self.apply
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
        self._save_new(self.board_base + ".txt", "5 * * * * board_autofix.py")
        return {"status": "ok", "seen": "paused 1 board line(s)", "path": self.board_base + ".txt"}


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
        self.assertEqual({s: rec[s]["status"] for s in ("A", "B", "C", "D", "E2", "E", "F", "G", "H")}, dict.fromkeys(("A", "B", "C", "D", "E2", "E", "F", "G", "H"), "ok"))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(fs.files[RECORD].splitlines()), 9 + 1)  # one line per step (E2 included), F twice (started, then ok)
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
        self.assertEqual(sorted(rec), ["A", "B", "C", "D", "E", "E2"])  # F to H never ran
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
    def saved(self, body=ad.BODY, md5=None, board=True):
        f = {CRON_FILE: body, CRON_FILE + ".md5": (md5 or ad.MD5(ad.BODY)) + "  p\n"}
        f.update(self.inside_saved())
        if board:  # the file an EARLIER board stop saved (its line is already live, so restore adds nothing)
            f.update({STATE + "/board-cron-7.txt": ad.FEEDS[0], STATE + "/board-cron-7.txt.md5": ad.MD5(ad.FEEDS[0]) + "  p\n"})
        return f

    def inside_saved(self, text='{"enabled": true}', md5=None):
        """What step E left: the saved copy with its md5, the E record naming it, and the live inside file at enabled false."""
        sp = STATE + "/dume-keeper-inside.saved-x.json"
        return {sp: text, sp + ".md5": (md5 or ad.MD5('{"enabled": true}')) + "  p\n", INSIDE: '{"enabled": false}',
                RECORD: json.dumps({"step": "E", "result": {"status": "ok", "saved": sp}}) + "\n"}

    def test_rollback_restores_the_saved_line_only_if_md5_matches(self):
        live = "\n".join(ad.FEEDS) + "\n"
        fs = fresh_fs(self.saved())
        rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--kv", "--ts", "7", "--state-dir", STATE], fs=fs, runner=GoRunner(live=live))
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(w.texts), 1)
        for ln in ad.KEEPER + ad.FEEDS:
            self.assertIn(ln, w.texts[0].splitlines())
        self.assertEqual(record(fs)["I"]["status"], "ok")
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": True})  # the keeper switch is back on
        self.assertTrue([p for p in fs.files if "crontab-before-restore" in p])  # the live crontab was saved first
        self.assertEqual(fs.files[CRON_FILE], ad.BODY)
        # tampered copy: nothing is put back
        fs = fresh_fs(self.saved(body=ad.BODY + "x"))
        rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--kv", "--ts", "7", "--state-dir", STATE], fs=fs, runner=GoRunner(live=live))
        self.assertEqual((rc, w.texts), (2, []))
        self.assertEqual(record(fs)["I"]["status"], "not_checked")

    def test_rollback_with_no_saved_board_file_touches_nothing_of_the_board(self):
        fs = fresh_fs(self.saved(board=False))
        rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--kv", "--ts", "7", "--state-dir", STATE], fs=fs, cls=ke.RealEnv, runner=GoRunner(live="\n".join(CRON_BOARD.splitlines()[2:]) + "\n"))
        self.assertEqual(rc, 2)
        self.assertEqual(record(fs)["I"]["status"], "not_checked")
        self.assertIn("board: no saved board file: nothing touched", record(fs)["I"]["seen"])
        self.assertEqual(len(w.texts), 1)  # only the Keeper restore wrote
        self.assertNotIn("PAUSED-01-12-board", w.texts[0])
        self.assertIn("5 * * * * cd ~/wo && venv/bin/python board_autofix.py >>state/a.out 2>&1", w.texts[0].splitlines())  # the active board line was not paused
        self.assertEqual([p for p in fs.files if "board-cron" in p], [])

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
            rc, out, r, _, w = cli(["--rollback", "--go", "Alan: go", "--kv", "--ts", "7", "--state-dir", STATE], fs=fresh_fs({RECORD: bad}))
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



class TicketRunner(GoRunner):
    """Fake ledger: `stages` is the list of stages the snippet read returns in turn; back_move gets `move`."""
    def __init__(self, stages=("0", "1"), move=(0, "applied 9001: 1 step(s), now at 1\n"), **o):
        super().__init__(**o)
        self.stages, self.move = list(stages), move

    def __call__(self, argv, cwd=None):
        if argv[:2] == ["python3", "-c"]:
            self.calls.append((list(argv), cwd))
            return 0, self.stages.pop(0) + "\n"
        if argv[:3] == ["python3", "-m", "bifrost.back_move"]:
            self.calls.append((list(argv), cwd))
            return self.move
        return super().__call__(argv, cwd)


def real(runner=None, **o):
    return build(fresh_fs(), cls=ke.RealEnv, runner=runner or TicketRunner(), **o)[:2]


class StepH(unittest.TestCase):
    def test_h_ok_path_runs_back_move_once_and_reads_ledger_back(self):
        env, r = real(test_ticket="9001", test_bodies="b.json", db="l.sqlite", ts=7)
        self.assertEqual(env.move_test_ticket(), {"from": 0, "to": 1})
        mv = [c for c, _ in r.calls if c[:3] == ["python3", "-m", "bifrost.back_move"]]
        self.assertEqual(mv, [["python3", "-m", "bifrost.back_move", "--db", "l.sqlite", "--ts", "7", "--ticket", "9001", "--to", "1", "--apply", "--bodies", "b.json"]])
        self.assertEqual(r.n(lambda c: c[:2] == ["python3", "-c"]), 2)
        self.assertEqual({cwd for c, cwd in r.calls if c[:2] != ["python3", "-c"]}, {"/repo/engine"})

    def test_h_full_step_ok_and_recorded(self):
        fs = fresh_fs({RECORD: "".join(json.dumps({"step": s, "result": {"status": "ok"}}) + "\n" for s in "ABCD")})
        env, r, _ = build(fs, cls=ke.RealEnv, runner=TicketRunner(), test_ticket="9001")
        res = k.run_step(env, "H", STATE, 5, 7, go="Alan: go")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(record(fs)["H"]["checks"]["test_ticket"], {"from": 0, "to": 1, "ok": True})

    def test_h_refusal_is_not_checked(self):
        for mv in ((1, "refused: no legal path\n"), (2, "not checked: x\n"), (0, "")):
            env, r = real(runner=TicketRunner(move=mv, stages=("0", "1")), test_ticket="9001")
            t = env.move_test_ticket()
            self.assertIn("not_checked", t, mv)
            self.assertNotIn("to", t)

    def test_h_unmoved_ledger_is_not_ok(self):
        fs = fresh_fs({RECORD: "".join(json.dumps({"step": s, "result": {"status": "ok"}}) + "\n" for s in "ABCD")})
        env, r, _ = build(fs, cls=ke.RealEnv, runner=TicketRunner(stages=("0", "0")), test_ticket="9001")
        res = k.run_step(env, "H", STATE, 5, 7, go="Alan: go")
        self.assertEqual(res["status"], "not_checked")

    def test_h_no_ticket_not_checked_nothing_run(self):
        fs = fresh_fs({RECORD: "".join(json.dumps({"step": s, "result": {"status": "ok"}}) + "\n" for s in "ABCD")})
        env, r, _ = build(fs, cls=ke.RealEnv, runner=TicketRunner())
        res = k.run_step(env, "H", STATE, 5, 7, go="Alan: go")
        self.assertEqual(res["status"], "not_checked")
        self.assertIn("no test ticket given", res["seen"])
        self.assertEqual(r.n(lambda c: c[:3] == ["python3", "-m", "bifrost.back_move"]), 0)

    def test_h_without_go_adapter_does_not_move(self):
        env, r, _ = build(fresh_fs(), cls=ke.RealEnv, runner=TicketRunner(), test_ticket="9001")
        env.allow_apply = False
        self.assertIn("not_checked", env.move_test_ticket())
        self.assertEqual(r.n(lambda c: c[:3] == ["python3", "-m", "bifrost.back_move"]), 0)


CRON_BOARD = "\n".join(ad.KEEPER + [
    "5 * * * * cd ~/wo && venv/bin/python board_autofix.py >>state/a.out 2>&1",
    "#PAUSED-29-11-x 7 * * * * cd ~/wo && python3 board_cleanup.py",
    "*/5 * * * * cd ~/wo && python3 ledger.py publish",
    "*/5 * * * * cd ~/wo && python3 board_poller.py",
    "*/9 * * * * cd ~/wo && python3 board_releases_refresh.py"]) + "\n"
BASEF = STATE + "/board-cron-7.txt"
LIVE_LINES = "5 * * * * cd ~/wo && venv/bin/python board_autofix.py >>state/a.out 2>&1\n*/5 * * * * cd ~/wo && python3 ledger.py publish"


def board_env(cron, fs=None, **o):
    fs = fs or fresh_fs()
    env, r, w = build(fs, cls=ke.RealEnv, runner=TicketRunner(live=cron), ts=7, **o)
    return env, r, w, fs


class BoardStop(unittest.TestCase):
    def test_ok_saves_then_pauses_only_matching_live_lines(self):
        env, r, w, fs = board_env(CRON_BOARD)
        res = env.stop_board_writes()
        self.assertEqual(res["status"], "ok")
        self.assertEqual(fs.files[BASEF], LIVE_LINES)
        self.assertEqual(fs.files[BASEF + ".md5"], f"{ad.MD5(LIVE_LINES)}  {BASEF}\n")
        new = w.texts[0].splitlines()
        self.assertEqual(len(new), len(CRON_BOARD.splitlines()))
        self.assertEqual([ln for ln in new if "PAUSED-01-12-board" in ln], ["#PAUSED-01-12-board " + ln for ln in LIVE_LINES.splitlines()])
        for keep in ("board_poller.py", "board_releases_refresh.py"):
            self.assertIn([ln for ln in CRON_BOARD.splitlines() if keep in ln][0], new)  # not matched, left alone
        self.assertIn("#PAUSED-29-11-x 7 * * * * cd ~/wo && python3 board_cleanup.py", new)  # not double-prefixed

    def test_all_matching_already_commented_is_already_applied_no_write(self):
        cron = "#PAUSED-29-11-x 1 * * * * board_autofix.py\n#RETIRED 2 * * * * ledger.py publish\n3 * * * * board_poller.py\n"
        env, r, w, fs = board_env(cron)
        res = env.stop_board_writes()
        self.assertEqual(res["status"], "already_applied")
        self.assertEqual((w.texts, fs.writes), ([], []))

    def test_second_run_after_ok_is_already_applied(self):
        env, r, w, fs = board_env(CRON_BOARD)
        env.stop_board_writes()
        env2, r2, w2, _ = board_env(w.texts[0], fs=fs)
        res = env2.stop_board_writes()
        self.assertEqual(res["status"], "already_applied")
        self.assertEqual(len(w2.texts), 0)

    def test_zero_matches_is_not_checked_and_writes_nothing(self):
        env, r, w, fs = board_env("1 * * * * board_poller.py\n")
        res = env.stop_board_writes()
        self.assertEqual(res["status"], "not_checked")
        self.assertIn("no crontab line matches", res["seen"])
        self.assertEqual((w.texts, fs.writes), ([], []))

    def test_pattern_arg_overrides_default(self):
        env, r, w, fs = board_env("1 * * * * board_poller.py\n", board_pattern="board_poller")
        self.assertEqual(env.stop_board_writes()["status"], "ok")
        self.assertIn("#PAUSED-01-12-board 1 * * * * board_poller.py", w.texts[0])

    def test_existing_different_save_file_not_overwritten_nothing_paused(self):
        env, r, w, fs = board_env(CRON_BOARD, fs=fresh_fs({BASEF: "other", BASEF + ".md5": "x"}))
        res = env.stop_board_writes()
        self.assertEqual(res["status"], "not_checked")
        self.assertEqual((w.texts, fs.files[BASEF]), ([], "other"))

    def test_writer_failure_or_bad_pattern_is_not_checked_never_raises(self):
        env, r, w, fs = board_env(CRON_BOARD, writer=lambda t: 1)
        self.assertEqual(env.stop_board_writes()["status"], "not_checked")
        env, r, w, fs = board_env(CRON_BOARD, board_pattern="(")
        self.assertEqual(env.stop_board_writes()["status"], "not_checked")

    def test_rollback_puts_back_board_lines_saved_by_an_earlier_stop(self):
        paused = "\n".join(["#PAUSED-01-12-board " + ln for ln in LIVE_LINES.splitlines()]) + "\n"
        fs = fresh_fs(dict({CRON_FILE: ad.BODY, CRON_FILE + ".md5": f"{ad.MD5(ad.BODY)}  {CRON_FILE}\n", BASEF: LIVE_LINES, BASEF + ".md5": f"{ad.MD5(LIVE_LINES)}  {BASEF}\n"}, **Rollback().inside_saved()))
        r = TicketRunner(live=paused)

        class LiveWriter(Writer):
            def __call__(self, text):
                r.live = text
                return super().__call__(text)
        env, r, w = build(fs, cls=ke.RealEnv, runner=r, writer=LiveWriter(), ts=7)
        res = k.rollback(env, STATE, go="Alan: go", cron_base="keeper-cron-7")
        self.assertEqual(res["status"], "ok", res)
        self.assertIn("saved board lines put back; this tool stopped no writer", res["seen"])
        self.assertTrue(all(ln in w.texts[-1].splitlines() for ln in LIVE_LINES.splitlines()))
        self.assertEqual(fs.files[BASEF], LIVE_LINES)

    def test_rollback_board_md5_mismatch_refused_nothing_put_back(self):
        fs = fresh_fs({CRON_FILE: ad.BODY, CRON_FILE + ".md5": f"{ad.MD5(ad.BODY)}  {CRON_FILE}\n",
                       BASEF: LIVE_LINES, BASEF + ".md5": "deadbeef  x\n"})
        env, r, w = build(fs, cls=ke.RealEnv, runner=TicketRunner(live="#PAUSED-x board_autofix.py\n"), ts=7)
        res = k.rollback(env, STATE, go="Alan: go", cron_base="keeper-cron-7")
        self.assertEqual(res["status"], "not_checked")
        self.assertIn("board file", res["seen"])
        self.assertEqual(w.texts, [])

    def test_cli_args_reach_the_env(self):
        seen = {}
        def fac(n):
            seen.update(t=n.test_ticket, b=n.bodies, to=n.test_to, p=n.board_cron_pattern)
            raise RuntimeError("stop")
        with contextlib.redirect_stdout(io.StringIO()):
            k.main(["--run", "--expect", "5", "--ts", "7", "--test-ticket", "1", "--bodies", "b", "--test-to", "2", "--board-cron-pattern", "zz"], env_factory=fac)
        self.assertEqual(seen, {"t": "1", "b": "b", "to": "2", "p": "zz"})


KS = STATE + "/keeper-state.json"
KS_SAVED = STATE + "/keeper-state-saved-7.json"
KS_RET = KS + ".retired-7"


def retire_env(files=None, kv=None, **o):
    fs = fresh_fs(dict({KS: '{"x": 1}'}, **(files or {})))
    reads = []
    store = {"_keeper_reads": '{"r": 1}', "_keeper_prs": '{"p": 2}'} if kv is None else kv

    def reader(key):
        reads.append(key)
        return store.get(key)
    env, r, w = build(fs, cls=ke.RealEnv, runner=TicketRunner(), ts=7, keeper_state=KS, kv_reader=reader, **o)
    return env, fs, reads


class KeeperRetire(unittest.TestCase):
    def test_copy_with_md5_then_rename_original_and_kv_saved_not_removed(self):
        env, fs, reads = retire_env()
        res = env.retire_keeper_state()
        self.assertEqual((res["status"], res["file"]), ("not_checked", "ok"))
        self.assertEqual(fs.files[KS_SAVED], '{"x": 1}')
        self.assertEqual(fs.files[KS_SAVED + ".md5"], f"{ad.MD5(chr(123) + chr(34) + 'x' + chr(34) + ': 1}')}  {KS_SAVED}\n")
        self.assertNotIn(KS, fs.files)
        self.assertEqual(fs.files[KS_RET], '{"x": 1}')
        self.assertEqual(reads, ["_keeper_reads", "_keeper_prs", "_keeper_meta"])
        self.assertEqual(fs.files[STATE + "/keeper-kv-_keeper_reads-7.json"], '{"r": 1}')
        self.assertIn("_keeper_meta absent", res["seen"])
        self.assertIn("KV keys saved, not removed: a real KV delete waits for Alan's word at cutover", res["seen"])

    def test_no_path_given_is_not_checked_nothing_written(self):
        env, fs, reads = retire_env()
        env.keeper_state = None
        res = env.retire_keeper_state()
        self.assertEqual((res["status"], res["seen"]), ("not_checked", "no keeper state path given"))
        self.assertEqual((fs.writes, reads), ([], []))

    def test_rerun_on_retired_file_is_already_applied_no_new_save(self):
        env, fs, _ = retire_env()
        env.retire_keeper_state()
        n = len(fs.writes)
        res = env.retire_keeper_state()
        self.assertEqual(res["file"], "already_applied")
        self.assertEqual(len(fs.writes), n)
        self.assertIn(KS_RET, fs.files)

    def test_existing_different_copy_blocks_the_rename(self):
        env, fs, _ = retire_env({KS_SAVED: "other"})
        res = env.retire_keeper_state()
        self.assertEqual(res["file"], "not_checked")
        self.assertIn(KS, fs.files)
        self.assertEqual(fs.files[KS_SAVED], "other")

    def test_missing_file_not_retired_is_not_checked(self):
        env, fs, _ = retire_env()
        del fs.files[KS]
        self.assertEqual(env.retire_keeper_state()["file"], "not_checked")

    def test_step_g_records_it_and_does_not_block_h(self):
        env, fs, _ = retire_env({RECORD: "".join(json.dumps({"step": s, "result": {"status": "ok"}}) + "\n" for s in "ABCDEF")})
        res = k.run_step(env, "G", STATE, 5, 7, go="Alan: go")
        self.assertEqual(res["status"], "ok")
        self.assertIn("keeper state: not_checked:", res["seen"])
        self.assertIn(KS_RET, fs.files)

    def test_rollback_renames_back_only_if_md5_matches(self):
        env, fs, _ = retire_env()
        env.retire_keeper_state()
        self.assertEqual(env.restore_keeper_state(), {"status": "ok", "seen": f"keeper state file renamed back to {KS}"})
        self.assertEqual(fs.files[KS], '{"x": 1}')
        self.assertNotIn(KS_RET, fs.files)
        env, fs, _ = retire_env()
        env.retire_keeper_state()
        fs.files[KS_RET] = "tampered"
        self.assertEqual(env.restore_keeper_state()["status"], "not_checked")
        self.assertIn(KS_RET, fs.files)
        self.assertNotIn(KS, fs.files)

    def test_restore_with_nothing_retired_does_nothing(self):
        env, fs, _ = retire_env()
        self.assertIsNone(env.restore_keeper_state())

    def test_full_rollback_renames_keeper_state_back(self):
        env, fs, _ = retire_env({CRON_FILE: ad.BODY, CRON_FILE + ".md5": f"{ad.MD5(ad.BODY)}  {CRON_FILE}\n"})
        env.retire_keeper_state()
        res = k.rollback(env, STATE, go="Alan: go", cron_base="keeper-cron-7")
        self.assertIn(f"keeper state file renamed back to {KS}", res["seen"])
        self.assertIn(KS, fs.files)


def rec_lines(**steps):
    return "".join(json.dumps({"step": k_, "result": v}) + "\n" for k_, v in steps.items())


class Ask1InsideRestored(unittest.TestCase):
    def rb(self, files, **o):
        fs = fresh_fs(files)
        env, r, w = build(fs, cls=ke.RealEnv, runner=TicketRunner(live="\n".join(ad.FEEDS) + "\n"), ts=7, **o)
        return k.rollback(env, STATE, go="Alan: go", cron_base="keeper-cron-7"), fs, w

    def files(self, **kw):
        f = Rollback().saved(**kw)
        f[RECORD] += rec_lines(E2={"status": "already_applied"})
        return f

    def test_inside_file_restored_from_the_saved_copy_and_read_back(self):
        res, fs, w = self.rb(self.files())
        self.assertEqual(res["status"], "ok", res)
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": True})
        self.assertIn("keeper switch put back from", res["seen"])
        self.assertEqual(fs.replaces, [INSIDE])

    def test_tampered_saved_inside_copy_puts_nothing_back(self):
        sp = STATE + "/dume-keeper-inside.saved-x.json"
        f = self.files()
        f[sp] = '{"enabled": true, "x": 1}'
        res, fs, w = self.rb(f)
        self.assertEqual(res["status"], "not_checked")
        self.assertIn("saved inside file", res["seen"])
        self.assertEqual((w.texts, json.loads(fs.files[INSIDE])), ([], {"enabled": False}))

    def test_no_e_record_keeps_rollback_not_checked(self):
        f = self.files()
        f[RECORD] = rec_lines(E2={"status": "already_applied"})
        res, fs, w = self.rb(f)
        self.assertEqual(res["status"], "not_checked")
        self.assertIn("keeper switch: no saved copy of the inside file in the record: not checked", res["seen"])
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": False})

    def test_e_saves_the_inside_copy_with_md5_before_changing_it(self):
        rc, out, r, fs, w = cli(GO)
        sp = record(fs)["E"]["saved"]
        self.assertIn(ad.MD5('{"enabled": true}'), fs.files[sp + ".md5"])
        self.assertEqual(fs.files[sp], '{"enabled": true}')


class E622Retry(unittest.TestCase):
    ROLL = ["--rollback", "--go", "Alan: go", "--kv", "--ts", "7", "--state-dir", STATE]

    def first_e_not_checked(self):
        fs = fresh_fs()
        rc, out, r, _, w = cli(GO, fs=fs, runner=GoRunner(ps=(0, "9 keeper.py\n")))
        self.assertEqual(record(fs)["E"]["status"], "not_checked")
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": False})
        return fs

    def test_e_retry_then_rollback_restores_the_original_enabled_true(self):
        fs = self.first_e_not_checked()
        first = record(fs)["E"]["saved"]
        rc, out, r, _, w = cli(GO, fs=fs, minute=45)
        e = record(fs)["E"]
        self.assertEqual((e["status"], e["saved"]), ("ok", first))
        self.assertEqual([p for p in fs.files if "inside.saved" in p and not p.endswith(".md5")], [first])
        rc, out, r, _, w = cli(self.ROLL, fs=fs, runner=GoRunner(live="\n".join(ad.FEEDS) + "\n"))
        self.assertEqual(record(fs)["I"]["status"], "ok", record(fs)["I"])
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": True})

    def test_inside_already_off_and_no_saved_original_is_not_checked(self):
        fs = self.first_e_not_checked()
        fs.files.pop(record(fs)["E"]["saved"])  # the first saved file is gone
        rc, out, r, _, w = cli(GO, fs=fs, minute=45)
        e = record(fs)["E"]
        self.assertEqual(e["status"], "not_checked")
        self.assertIn("inside file already off and no saved original: nothing changed", e["seen"])
        self.assertEqual([p for p in fs.files if "inside.saved" in p and not p.endswith(".md5")], [])
        fs2 = fresh_fs({INSIDE: json.dumps({"enabled": False})})
        cli(GO, fs=fs2)
        self.assertIn("no saved original", record(fs2)["E"]["seen"])

    def test_a_saved_file_that_is_off_is_refused_by_rollback(self):
        sp = STATE + "/dume-keeper-inside.saved-x.json"
        f = Rollback().saved()
        f[sp] = '{"enabled": false}'
        f[sp + ".md5"] = ad.MD5('{"enabled": false}') + "  p\n"
        fs = fresh_fs(f)
        rc, out, r, _, w = cli(self.ROLL, fs=fs, runner=GoRunner(live="\n".join(ad.FEEDS) + "\n"))
        res = record(fs)["I"]
        self.assertEqual(res["status"], "not_checked")
        self.assertIn(f"saved inside file {sp} is already off: nothing put back", res["seen"])
        self.assertEqual((w.texts, json.loads(fs.files[INSIDE])), ([], {"enabled": False}))


class Ask2KvOnly(unittest.TestCase):
    def test_go_and_rollback_need_kv_and_refuse_db_nothing_run(self):
        base = ["--go", "Alan: go", "--expect", "5", "--ts", "7", "--state-dir", STATE]
        for argv in (base, base + ["--db", "ledger.sqlite"], ["--rollback", "--go", "x", "--ts", "7", "--state-dir", STATE], ["--rollback", "--go", "x", "--ts", "7", "--db", "l.sqlite", "--state-dir", STATE]):
            fs = fresh_fs()
            before = dict(fs.files)
            rc, out, r, _, w = cli(argv, fs=fs)
            self.assertEqual(rc, 2, argv)
            self.assertIn("need --kv and do not take --db", out)
            self.assertEqual((r.calls, w.texts, fs.files), ([], [], before))

    def test_dry_run_without_kv_still_works(self):
        rc, out, r, fs, w = cli(["--run", "--expect", "5", "--ts", "7", "--state-dir", STATE])
        self.assertEqual(rc, 0, out)
        self.assertIn(["python3", "-m", "bifrost.cutover", "rows.json", "--ts", "7", "--expect", "5", "--db", "ledger.sqlite"], [c for c, _ in r.calls])

    def test_go_runs_the_kv_cutover_never_db(self):
        rc, out, r, fs, w = cli(GO)
        cuts = [c for c, _ in r.calls if c[:3] == ["python3", "-m", "bifrost.cutover"]]
        self.assertEqual(len(cuts), 2)
        self.assertTrue(all("--kv" in c and "--db" not in c for c in cuts))


class Ask3StepHKv(unittest.TestCase):
    def env(self, stages=(0, 1), move=(0, "applied 9001: 1 step(s), now at 1\n"), **o):
        seq, asked = list(stages), []

        def reader(t):
            asked.append(t)
            return seq.pop(0)
        env, r, _ = build(fresh_fs(), cls=ke.RealEnv, runner=TicketRunner(move=move), test_ticket="9001", kv=True, kv_stage_reader=reader, **o)
        return env, r, asked

    def test_back_move_runs_with_kv_and_no_db_the_stage_is_read_from_the_kv(self):
        env, r, asked = self.env()
        self.assertEqual(env.move_test_ticket(), {"from": 0, "to": 1})
        mv = [c for c, _ in r.calls if c[:3] == ["python3", "-m", "bifrost.back_move"]]
        self.assertEqual(mv, [["python3", "-m", "bifrost.back_move", "--kv", "--ticket", "9001", "--to", "1", "--apply"]])
        self.assertEqual(asked, ["9001", "9001"])
        self.assertEqual(r.n(lambda c: c[:2] == ["python3", "-c"]), 0)  # the sqlite snippet never runs

    def test_unreadable_kv_stage_or_failed_move_is_not_checked(self):
        env, r, _ = self.env(stages=(None, 1))
        self.assertIn("not_checked", env.move_test_ticket())
        self.assertEqual(r.n(lambda c: c[:3] == ["python3", "-m", "bifrost.back_move"]), 0)
        env, r, _ = self.env(move=(2, "NOT CHECKED: live KV not reachable\n"))
        self.assertIn("not_checked", env.move_test_ticket())
        env, r, _ = self.env(stages=(0, None))
        self.assertIn("not_checked", env.move_test_ticket())


class Ask4BoardStopBeforeE(unittest.TestCase):
    def test_go_runs_the_board_stop_before_e_and_records_it_as_e2(self):
        rc, out, r, fs, w = cli(GO)
        self.assertEqual(rc, 0, out)
        order = [json.loads(ln)["step"] for ln in fs.files[RECORD].splitlines()]
        self.assertLess(order.index("E2"), order.index("E"))
        self.assertEqual(record(fs)["E2"]["status"], "ok")
        self.assertIn("E2: ok", out)

    def test_board_stop_not_checked_stops_before_e_exit_2_keeper_untouched(self):
        class NoBoard(Env):
            def stop_board_writes(self):
                return {"status": "not_checked", "seen": "no crontab line matches"}
        fs = fresh_fs()
        rc, out, r, _, w = cli(GO, fs=fs, cls=NoBoard)
        self.assertEqual(rc, 2)
        self.assertEqual(record(fs)["E2"]["status"], "not_checked")
        self.assertNotIn("E", record(fs))
        self.assertEqual((json.loads(fs.files[INSIDE]), r.n(lambda c: "--apply" in c or c[0] == "ps")), ({"enabled": True}, 0))

    def test_board_stop_already_applied_lets_e_run(self):
        class Already(Env):
            def stop_board_writes(self):
                return {"status": "already_applied", "seen": "all 2 matching board lines are already commented out"}
        fs = fresh_fs()
        rc, out, r, _, w = cli(GO, fs=fs, cls=Already)
        self.assertEqual((rc, record(fs)["E"]["status"], record(fs)["E2"]["status"]), (0, "ok", "already_applied"))

    def gate(self, mutate):
        fs = fresh_fs()
        cli(["--run", "--expect", "5", "--ts", "7", "--kv", "--state-dir", STATE], fs=fs)  # A to D
        env, r, w = build(fs, cls=Env, ts=7)
        mutate(fs)
        res = k.run_step(env, "E2", STATE, 5, 7, go="Alan: go", cron_base="keeper-cron-7")
        e = k.run_step(env, "E", STATE, 5, 7, go="Alan: go", cron_base="keeper-cron-7")
        return res, e, fs

    def test_e_refuses_when_the_saved_cron_file_is_missing_or_tampered(self):
        res, e, fs = self.gate(lambda fs: fs.files.pop(CRON_FILE))
        self.assertEqual((e["status"], json.loads(fs.files[INSIDE])), ("not_checked", {"enabled": True}))
        self.assertIn("saved cron file", e["seen"])
        res, e, fs = self.gate(lambda fs: fs.files.__setitem__(CRON_FILE, "tampered"))
        self.assertEqual(e["status"], "not_checked")
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": True})

    def test_e_refuses_when_the_saved_board_file_is_missing_or_tampered(self):
        class Lost(Env):
            def stop_board_writes(self):
                return {"status": "ok", "seen": "paused", "path": STATE + "/board-cron-gone.txt"}
        fs = fresh_fs()
        rc, out, r, _, w = cli(GO, fs=fs, cls=Lost)
        self.assertEqual((rc, record(fs)["E"]["status"]), (2, "not_checked"))
        self.assertIn("saved board file", record(fs)["E"]["seen"])
        self.assertEqual(json.loads(fs.files[INSIDE]), {"enabled": True})

    def test_rollback_board_branches(self):
        base = Ask1InsideRestored()
        # the go record proves nothing was paused: ok with the stated words
        res, fs, w = base.rb(base.files(board=False))
        self.assertEqual(res["status"], "ok", res)
        self.assertIn("no board line was paused by the go: nothing to put back", res["seen"])
        # a saved board file with a matching md5: restored, ok
        f = base.files(board=True)
        f[RECORD] = f[RECORD].replace('"already_applied"}', '"ok", "path": "%s"}' % (STATE + "/board-cron-7.txt"))
        res, fs, w = base.rb(f)
        self.assertEqual(res["status"], "ok", res)
        self.assertIn("saved board lines put back; this tool stopped no writer", res["seen"])
        # no record and no saved file: not_checked, nothing touched for the board
        f = base.files(board=False)
        f[RECORD] = f[RECORD].replace('"already_applied"', '"nothing"')
        res, fs, w = base.rb(f)
        self.assertEqual(res["status"], "not_checked")
        self.assertIn("board: no saved board file: nothing touched", res["seen"])
        # the go record says ok but the saved board file is gone: not_checked, never ok
        f = base.files(board=False)
        f[RECORD] = f[RECORD].replace('"already_applied"}', '"ok", "path": "%s"}' % (STATE + "/board-cron-gone.txt"))
        res, fs, w = base.rb(f)
        self.assertEqual(res["status"], "not_checked")

    def test_rollback_never_pauses_a_board_line(self):
        base = Ask1InsideRestored()
        res, fs, w = base.rb(base.files(board=False))
        self.assertTrue(all("#PAUSED-01-12-board" not in t for t in w.texts))


if __name__ == "__main__":
    unittest.main()
