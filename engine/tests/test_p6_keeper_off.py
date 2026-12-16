"""P6 (plan C13, goal G11, row 1825): tools/keeper_off.py runs the runbook steps A to I (docs/keeper-off-runbook.md), a recorded result per step.
Every outside action goes through the injected Env (a fake here): the tests touch no crontab, no state file, no verifier, no git, no cutover."""
import contextlib
import hashlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import keeper_off as k  # noqa: E402

LOG = "\n".join(f"abc{i} Row {i}: {t}" for i, t in enumerate(["W9-4a daily_cut", "W9-4b poller", "W9-4c intake", "W9-4i board writer"]))
KEEPER = ["#PAUSED-23-11-x * * * * * cd ~/wo && keeper.py once", "#PAUSED-21-11-x */10 * * * * cd ~/wo && keeper.py dry3"]
FEEDS = ["3-58/5 * * * * flock -n f.lock ~/bifrost-shadow-v2/run-feed.sh >>feed.out 2>&1", "3-58/5 * * * * sleep 30; flock -n g.lock ~/bifrost-shadow-v2/run-feed-clark.sh >>feed-clark.out 2>&1"]
STATE = "/state"
INSIDE = STATE + "/dume-keeper-inside.json"


class FakeEnv:
    def __init__(self, **o):
        self.calls, self.files, self.record = [], {INSIDE: json.dumps({"enabled": True})}, {}
        self.git, self.cron = o.get("git", LOG), o.get("cron", "\n".join(KEEPER + FEEDS))
        self.cut_dry = o.get("cut_dry", (0, "dry run: 5 moved, 0 already at 0, 0 not checked, 0 refused"))      # row 2336 slice 8: the KV cutover text (was the SQLite JSON)
        self.cut_apply = o.get("cut_apply", (0, "applied: 5 moved, 0 already at 0, 0 not checked, 0 refused"))
        self.verifier = o.get("verifier", {"exit": 0, "failing": []})
        self.drift = o.get("drift", {"not_checked": []})
        self.shadow = o.get("shadow", {"exit": 0})
        self.ticket = o.get("ticket", {"from": 0, "to": 1})
        self.feed_line = o.get("feed_line", "exit 0")
        self.ps, self.mt = o.get("ps", ""), o.get("mt", (100, 100))
        self.boom, self.boom_type = o.get("boom"), o.get("boom_type", OSError)
        self.feed_lines, self.feed_asked, self.all_args = o.get("feed_lines", {}), [], []
        self.freeze_inside, self.inside_after = o.get("freeze_inside", False), o.get("inside_after")
        self.board = o.get("board", "ok")

    def _c(self, name, *a):
        self.calls.append(name)
        if self.boom == name:
            raise self.boom_type("boom " + name)

    def now(self): return "30-11 20:30 Dubai"
    def git_log(self): self._c("git_log"); return self.git
    def crontab(self): self._c("crontab"); return self.cron
    def feed_last_line(self, which): self._c("feed_last_line"); self.feed_asked.append(which); return self.feed_lines.get(which, self.feed_line)
    def exists(self, p): return p in self.files
    def read_file(self, p): self._c("read_file"); return self.files[p]
    def write_file(self, p, t):
        self._c("write_file")
        if p == INSIDE and self.freeze_inside:
            return
        self.files[p] = self.inside_after if (p == INSIDE and self.inside_after is not None) else t
    def cutover(self, args):
        self._c("cutover_apply" if "--apply" in args else "cutover_dry"); self.last_args = args; self.all_args.append(list(args))
        return self.cut_apply if "--apply" in args else self.cut_dry
    def cutover_kv(self, args): return self.cutover(args)
    def ps_keeper(self): self._c("ps_keeper"); return self.ps
    def keeper_state_mtimes(self): self._c("keeper_state_mtimes"); return self.mt
    def retire_invariants(self, ids): self._c("retire_invariants"); self.retired = ids
    def run_verifier(self): self._c("run_verifier"); return self.verifier
    def drift_check(self): self._c("drift_check"); return self.drift
    def shadow_daily(self): self._c("shadow_daily"); return self.shadow
    def move_test_ticket(self): self._c("move_test_ticket"); return self.ticket
    def restore_cron_line(self, text): self._c("restore_cron_line"); self.restored = text
    def stop_board_writes(self):
        self._c("stop_board_writes")
        if self.board == "ok":  # saves the lines with their md5 first, like the real stop
            self.files[BOARD_PATH], self.files[BOARD_PATH + ".md5"] = "5 * * * * board_autofix.py", f"{hashlib.md5(b'5 * * * * board_autofix.py').hexdigest()}  {BOARD_PATH}\n"
            return {"status": "ok", "seen": "paused 1 board line(s)", "path": BOARD_PATH}
        return {"status": self.board, "seen": "board stop " + self.board}
    def load_record(self): return json.loads(json.dumps(self.record))
    def save_record(self, r): self._c("save_record"); self.record = json.loads(json.dumps(r))


MD5 = lambda t: hashlib.md5(t.encode()).hexdigest()  # noqa: E731
NOW = "30-11 20:30 Dubai"
CUT = "python3 -m bifrost.cutover rows.json --ts 1 --expect 5 --kv"
SAVED_E = STATE + "/dume-keeper-inside.saved-30-11_2030_Dubai.json"
CRON_PATH = STATE + "/keeper-cron-saved.txt"
BODY = "\n".join(KEEPER)
BOARD_PATH = STATE + "/board-cron-saved.txt"


def main_out(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = k.main(argv)
    return rc, buf.getvalue()


def ready(**o):
    """An env whose record has A to D ok (the state before E)."""
    env = FakeEnv(**o)
    env.record = {s: {"status": "ok"} for s in "ABCD"}
    env.record["B"]["path"] = CRON_PATH
    env.files[CRON_PATH], env.files[CRON_PATH + ".md5"] = BODY, f"{MD5(BODY)}  {CRON_PATH}\n"
    env.files[BOARD_PATH], env.files[BOARD_PATH + ".md5"] = "5 * * * * board_autofix.py", f"{MD5('5 * * * * board_autofix.py')}  {BOARD_PATH}\n"
    env.record["E2"] = {"status": "ok", "path": BOARD_PATH}
    return env


def step(env, s, **kw):
    kw.setdefault("kv", True)
    return k.run_step(env, s, state_dir=STATE, expect=5, ts=1, go=kw.pop("go", "Alan: go"), **kw)


def go(env, **kw):
    kw.setdefault("kv", True)
    return k.run(env, state_dir=STATE, expect=5, ts=1, go=kw.pop("go", "Alan: go"), **kw)


def saved(env):
    return [p for p in env.files if "keeper-cron-saved" in p]


W = "; this tool stopped no writer"


class KeeperOff(unittest.TestCase):
    def test_dry_run_and_the_go_flag_write_nothing_and_stop_after_step_d(self):
        env = FakeEnv()
        out = k.plan_text()
        for s in "ABCDEFGHI":
            self.assertIn(f" {s}. ", out)
        self.assertEqual(main_out([]), (0, out + "\n"))  # no flag: prints the plan, touches nothing
        self.assertEqual(env.calls, [])
        self.assertEqual(main_out(["--run"])[0], 2)  # the real adapters are not wired: not checked, nothing runs
        for g in (None, "", "   "):
            env = FakeEnv()
            r = k.run(env, state_dir=STATE, expect=5, ts=1, go=g, kv=True)
            self.assertEqual(r["stopped_at"], "E")
            self.assertEqual(list(env.record), ["A", "B", "C", "D"])
            for c in ("cutover_apply", "ps_keeper", "retire_invariants", "run_verifier", "drift_check", "restore_cron_line", "stop_board_writes"):
                self.assertNotIn(c, env.calls)
            self.assertEqual(json.loads(env.files[INSIDE]), {"enabled": True})
        self.assertEqual(main_out(["--go", "Alan: go"])[0], 2)  # real adapters not wired
        self.assertEqual(main_out(["--rollback"])[0], 2)  # rollback also needs the go text

    def test_step_a_refuses_when_a_blocker_is_missing(self):
        env = FakeEnv(git=LOG.replace("W9-4c", "W9-4x"))
        r = go(env)
        self.assertEqual(r["stopped_at"], "A")
        self.assertEqual(env.record["A"]["status"], "refused")
        self.assertIn("W9-4c", env.record["A"]["seen"])
        self.assertNotIn("crontab", env.calls)

    def test_steps_b_and_c_save_the_cron_line_and_stop_on_a_missing_feed_line(self):
        env = FakeEnv()
        go(env)
        p = saved(env)
        self.assertEqual(len(p), 2)
        body = env.files[[x for x in p if not x.endswith(".md5")][0]]
        self.assertEqual(body.splitlines(), KEEPER)
        md = env.files[[x for x in p if x.endswith(".md5")][0]]
        self.assertIn(hashlib.md5(body.encode()).hexdigest(), md)
        self.assertIn(hashlib.md5(body.encode()).hexdigest(), env.record["B"]["seen"])
        self.assertIn("keeper-cron-saved", env.record["B"]["seen"])
        env = FakeEnv(cron="\n".join(KEEPER + FEEDS[:1]))
        r = go(env)
        self.assertEqual(r["stopped_at"], "C")
        self.assertEqual(env.record["C"]["status"], "not_checked")
        self.assertIn("run-feed-clark.sh", env.record["C"]["seen"])
        self.assertNotIn("cutover_dry", env.calls)

    def test_step_d_stops_on_a_bad_dry_run_or_a_count_mismatch(self):
        for res in [(2, "{}"), (0, ""), (0, "dry run: 4 moved, 0 already at 0, 0 not checked, 0 refused"), (0, "dry run: 5 moved, 0 already at 0, 1 not checked, 0 refused")]:      # row 2336 slice 8: KV text; exit 1 is "refused" (test_kv_keeper_off)
            env = FakeEnv(cut_dry=res)
            r = go(env)
            self.assertEqual(r["stopped_at"], "D", res)
            self.assertEqual(env.record["D"]["status"], "not_checked")
            self.assertNotIn("write_file:E", env.calls)
            self.assertEqual(json.loads(env.files[INSIDE]), {"enabled": True})
        self.assertNotIn("--apply", env.last_args)

    def test_step_e_switches_keeper_off_only_after_a_to_d(self):
        env = FakeEnv()
        env.record = {"A": {"status": "ok"}, "B": {"status": "ok"}, "C": {"status": "ok"}}  # D not recorded
        r = k.run_step(env, "E", state_dir=STATE, expect=5, ts=1, go="Alan: go")
        self.assertEqual(r["status"], "refused")
        self.assertEqual(json.loads(env.files[INSIDE]), {"enabled": True})
        env2 = FakeEnv()
        go(env2)
        self.assertEqual(json.loads(env2.files[INSIDE])["enabled"], False)
        self.assertEqual(env2.record["E"]["status"], "ok")
        self.assertIn('"enabled": true', env2.record["E"]["old_file"])
        self.assertTrue([p for p in env2.files if "dume-keeper-inside.saved" in p])
        env3 = FakeEnv(ps="123 keeper.py once")
        go(env3)
        self.assertEqual(env3.record["E"]["status"], "not_checked")
        self.assertNotIn("cutover_apply", env3.calls)
        env4 = FakeEnv(mt=(100, 160))
        go(env4)
        self.assertEqual(env4.record["E"]["status"], "not_checked")

    def test_step_e_needs_the_board_stop_recorded_ok_or_already_applied(self):
        for st in ("not_checked", "refused", None):
            env = ready()
            env.record["E2"] = {"status": st} if st else {}
            r = step(env, "E")
            self.assertEqual(r["status"], "not_checked", st)
            self.assertIn("board stop not recorded ok or already_applied", r["seen"])
            self.assertEqual(json.loads(env.files[INSIDE]), {"enabled": True})
        env = ready()
        env.record["E2"] = {"status": "already_applied"}
        self.assertEqual(step(env, "E")["status"], "ok")

    def test_step_f_applies_once_and_a_second_run_is_refused(self):
        env = FakeEnv()
        go(env)
        self.assertEqual(env.record["F"]["status"], "ok")
        self.assertEqual(env.calls.count("cutover_apply"), 1)
        env2 = FakeEnv(cut_apply=(2, json.dumps({"applied": False, "problems": ["ticket 1 already has events in the ledger"]})))
        r = go(env2)
        self.assertEqual(env2.record["F"]["status"], "already_applied")
        self.assertEqual(env2.calls.count("cutover_apply"), 1)
        self.assertEqual(r["stopped_at"], "F")
        go(env2)  # re-run: never retries
        self.assertEqual(env2.calls.count("cutover_apply"), 1)

    def test_step_g_retires_i18_i21_and_stops_on_a_failing_run(self):
        env = FakeEnv()
        go(env)
        self.assertEqual(env.retired, ["I18", "I21"])
        self.assertEqual(env.record["G"]["status"], "ok")
        env2 = FakeEnv(verifier={"exit": 1, "failing": ["I07"]})
        r = go(env2)
        self.assertEqual(r["stopped_at"], "G")
        self.assertIn("I07", env2.record["G"]["seen"])
        self.assertNotIn("drift_check", env2.calls)

    def test_step_h_records_the_three_first_checks(self):
        env = FakeEnv()
        r = go(env)
        self.assertIsNone(r["stopped_at"])
        self.assertEqual(set(env.record["H"]["checks"]), {"drift", "shadow_daily", "test_ticket"})
        self.assertEqual(env.record["H"]["status"], "ok")
        env2 = FakeEnv(drift={"not_checked": ["x"]})
        go(env2)
        self.assertEqual(env2.record["H"]["status"], "not_checked")
        env3 = FakeEnv(ticket={"from": 0, "to": 0})
        go(env3)
        self.assertEqual(env3.record["H"]["status"], "not_checked")

    def test_step_i_rollback_restores_the_saved_line(self):
        env = FakeEnv()
        go(env)
        stops_before = env.calls.count("stop_board_writes")
        r = k.rollback(env, state_dir=STATE, go="Alan: go")
        self.assertEqual(env.restored.splitlines(), KEEPER + ["5 * * * * board_autofix.py"])  # the Keeper lines and the board line the go paused
        self.assertEqual(env.calls.count("stop_board_writes"), 1)  # only the go's stop; rollback never stops the board itself
        self.assertEqual(env.calls.count("stop_board_writes") - stops_before, 0)  # 0 board stop calls by rollback
        self.assertEqual(env.record["I"]["seen"].count("this tool stopped no writer"), 1)
        self.assertIn("saved board lines put back; this tool stopped no writer", env.record["I"]["seen"])
        self.assertNotIn("board writes stopped", env.record["I"]["seen"])
        self.assertIn("cutover events stay in the ledger", env.record["I"]["seen"])
        self.assertEqual(env.record["I"]["status"], "ok")
        self.assertEqual(json.loads(env.files[INSIDE])["enabled"], True)  # the keeper switch is back on
        p = [x for x in env.files if "keeper-cron-saved" in x and not x.endswith(".md5")][0]
        env.files[p] += "tampered"  # the saved copy no longer matches its md5: nothing is put back
        env.restored = None
        k.rollback(env, state_dir=STATE, go="Alan: go")
        self.assertIsNone(env.restored)
        self.assertEqual(env.record["I"]["status"], "not_checked")

    def test_a_stopped_run_resumes_at_the_first_unrecorded_step(self):
        env = FakeEnv(boom="feed_last_line")
        r = go(env)
        self.assertEqual(r["stopped_at"], "C")
        self.assertEqual(env.record["C"]["status"], "not_checked")
        self.assertEqual(list(env.record), ["A", "B", "C"])
        env.boom = None
        env.calls.clear()
        r = go(env)
        self.assertNotIn("git_log", env.calls)  # A not run again
        self.assertEqual(env.calls.count("cutover_dry"), 1)
        self.assertIsNone(r["stopped_at"])
        self.assertEqual(env.record["C"]["status"], "ok")

    # ---- extra tests beyond the row body's 10: the real gaps of the one mutation sweep (comms/parker/keeper-off-survivors-21-20.md) ----

    def test_plan_text_and_main_output(self):
        out = k.plan_text()
        self.assertTrue(out.startswith("keeper_off: DRY plan (no flag writes anything). Steps:\n A. "))
        self.assertIn("W9-4a, W9-4b, W9-4c, W9-4i are on origin/main (git log origin/main --oneline)", out)
        self.assertTrue(out.endswith("Nothing past step D runs without --go with the text of Alan's word."))
        self.assertEqual(len(out.splitlines()), 11)
        saved_argv = sys.argv
        try:
            sys.argv = ["keeper_off"]  # main must read the argv it is given, not sys.argv
            rc, text = main_out(["--go", "Alan: go", "--expect", "5", "--state-dir", "/x"])  # no --ts: refused before any env is built
        finally:
            sys.argv = saved_argv
        self.assertEqual(rc, 2)
        self.assertTrue(text.startswith("keeper_off: NOT CHECKED: --go needs"))
        self.assertIn("nothing was run.", text)
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            k.main(["--bogus"])

    def test_an_empty_go_text_is_a_go_request_that_is_not_run_never_a_dry_plan(self):
        for argv in (["--go", ""], ["--go", "  "], ["--rollback", "--go", ""]):
            rc, text = main_out(argv)
            self.assertEqual(rc, 2, argv)
            self.assertTrue(text.startswith("keeper_off: NOT CHECKED: --go needs"), argv)
        rc, text = main_out([])
        self.assertEqual(rc, 0)
        self.assertTrue(text.startswith("keeper_off: DRY plan"))

    def test_a_bare_expect_or_ts_is_refused_not_the_dry_plan(self):
        for argv in (["--expect", "5"], ["--ts", "1"], ["--expect", "0"], ["--expect", "5", "--ts", "1"]):
            rc, text = main_out(argv)
            self.assertEqual(rc, 2, argv)
            self.assertTrue(text.startswith("keeper_off: NOT CHECKED: the real adapters"), argv)
        rc, text = main_out(["--state-dir", "/x"])
        self.assertEqual(rc, 0)                                         # a state dir alone only names a folder: still the dry plan

    def test_step_a_names_each_blocker_and_matches_case_free(self):
        for b in k.BLOCKERS:
            env = FakeEnv(git=LOG.replace(b, "gone"))
            r = go(env)
            self.assertEqual(r["stopped_at"], "A", b)
            self.assertEqual(env.record["A"]["seen"], "not on origin/main: " + b)
            self.assertEqual(env.record["A"]["command"], "git log origin/main --oneline")
        env = FakeEnv(git="nothing here")
        go(env)
        self.assertEqual(env.record["A"]["seen"], "not on origin/main: W9-4a, W9-4b, W9-4c, W9-4i")
        env = FakeEnv(git=LOG.lower())
        step(env, "A")
        self.assertEqual(env.record["A"]["status"], "ok")
        self.assertEqual(env.record["A"]["seen"], "all four on origin/main: W9-4a, W9-4b, W9-4c, W9-4i")
        self.assertEqual(env.record["A"]["time"], NOW)

    def test_step_b_record_files_and_the_no_keeper_line_stop(self):
        env = FakeEnv()
        go(env)
        b = env.record["B"]
        self.assertEqual((b["status"], b["path"], b["md5"]), ("ok", CRON_PATH, MD5(BODY)))
        self.assertEqual(b["seen"], f"path {CRON_PATH} md5 {MD5(BODY)}")
        self.assertEqual(b["command"], "crontab -l (tower), keeper.py lines")
        self.assertEqual(env.files[CRON_PATH], BODY)
        self.assertEqual(env.files[CRON_PATH + ".md5"], f"{MD5(BODY)}  {CRON_PATH}\n")
        env = FakeEnv(cron="\n".join(FEEDS))
        r = go(env)
        self.assertEqual(r["stopped_at"], "B")
        self.assertEqual((env.record["B"]["status"], env.record["B"]["seen"]), ("not_checked", "no keeper.py line in the crontab"))
        self.assertEqual(saved(env), [])

    def test_step_b_never_overwrites_a_saved_copy_and_stops_on_a_changed_one(self):
        env = FakeEnv(cron="\n".join(["* * * * * keeper.py changed"] + FEEDS))
        env.files[CRON_PATH], env.files[CRON_PATH + ".md5"] = BODY, f"{MD5(BODY)}  {CRON_PATH}\n"
        r = step(env, "B")
        self.assertEqual((r["status"], r["path"], r["md5"]), ("ok", CRON_PATH, MD5(BODY)))
        self.assertEqual(r["seen"], f"already saved: path {CRON_PATH} md5 {MD5(BODY)}")
        self.assertEqual(env.files[CRON_PATH], BODY)
        self.assertNotIn("write_file", env.calls)
        env = FakeEnv()
        env.files[CRON_PATH], env.files[CRON_PATH + ".md5"] = BODY + "x", f"{MD5(BODY)}  {CRON_PATH}\n"
        r = step(env, "B")
        self.assertEqual((r["status"], r["path"]), ("not_checked", CRON_PATH))
        self.assertEqual(r["seen"], f"saved file {CRON_PATH} no longer matches its md5")
        self.assertNotIn("md5", r)
        self.assertNotIn("write_file", env.calls)
        env = FakeEnv()
        env.files[CRON_PATH] = BODY  # no md5 file beside it
        r = step(env, "B")
        self.assertEqual((r["status"], r["seen"]), ("not_checked", f"saved file {CRON_PATH} no longer matches its md5"))

    def test_step_c_each_feed_line_and_each_last_log_line(self):
        for drop, seen in ((0, "run-feed.sh (clark-plan)"), (1, "run-feed-clark.sh (clark)")):
            env = FakeEnv(cron="\n".join(KEEPER + [f for i, f in enumerate(FEEDS) if i != drop]))
            r = go(env)
            self.assertEqual(r["stopped_at"], "C")
            self.assertEqual(env.record["C"]["seen"], "feed line missing: " + seen)
            self.assertEqual(env.record["C"]["command"], "crontab -l (tower), feed lines and last feed log line")
        env = FakeEnv(cron="\n".join(KEEPER))
        go(env)
        self.assertEqual(env.record["C"]["seen"], "feed line missing: run-feed.sh (clark-plan), run-feed-clark.sh (clark)")
        # a commented-out feed line is not a live line; a line with the script glued to > counts
        env = FakeEnv(cron="\n".join(KEEPER + ["# " + FEEDS[0], FEEDS[1]]))
        go(env)
        self.assertEqual(env.record["C"]["seen"], "feed line missing: run-feed.sh (clark-plan)")
        glued = ["a ~/x/run-feed.sh>>o 2>&1", "b ~/x/run-feed-clark.sh>>o 2>&1"]
        env = FakeEnv(cron="\n".join(KEEPER + glued))
        step(env, "C")
        self.assertEqual(env.record["C"]["status"], "ok")
        spaced = ["a ~/x/run-feed.sh -v", "b ~/x/run-feed-clark.sh -v"]
        env = FakeEnv(cron="\n".join(KEEPER + spaced))
        step(env, "C")
        self.assertEqual(env.record["C"]["status"], "ok")
        self.assertEqual(env.record["C"]["seen"], "both feed lines present, both last log lines exit 0")
        self.assertEqual(env.feed_asked, ["clark-plan", "clark"])
        for repo, line, want in (("clark-plan", "exit 1", "clark-plan last log line: 'exit 1'"), ("clark", "exit 2", "clark last log line: 'exit 2'"),
                                 ("clark", None, "clark last log line: None"), ("clark-plan", "", "clark-plan last log line: ''")):
            env = FakeEnv(feed_lines={repo: line})
            r = go(env)
            self.assertEqual(r["stopped_at"], "C", repo)
            self.assertEqual((env.record["C"]["status"], env.record["C"]["seen"]), ("not_checked", want))

    def test_cutover_args_and_commands_for_d_and_f(self):
        env = FakeEnv()
        go(env)
        self.assertEqual(env.all_args[0], ["rows.json", "--ts", "1", "--expect", "5", "--kv"])
        self.assertEqual(env.all_args[1], ["rows.json", "--ts", "1", "--expect", "5", "--kv", "--apply"])
        self.assertEqual(len(env.all_args), 2)
        self.assertEqual(env.record["D"]["command"], CUT)
        self.assertEqual(env.record["F"]["command"], CUT + " --apply")
        env = FakeEnv()
        k.run(env, state_dir=STATE, expect=7, ts=99, go="Alan: go", rows="r.json", kv=True)
        self.assertEqual(env.all_args[0], ["r.json", "--ts", "99", "--expect", "7", "--kv"])
        env = ready()
        step(env, "F", rows="r.json")
        self.assertEqual(env.last_args, ["r.json", "--ts", "1", "--expect", "5", "--kv", "--apply"])

    def test_step_d_text_and_every_stop_condition(self):
        env = FakeEnv()
        go(env)
        self.assertEqual((env.record["D"]["status"], env.record["D"]["seen"]), ("ok", "exit 0, count 5 = expect 5"))
        ok = "dry run: 5 moved, 0 already at 0, 0 not checked, 0 refused"
        for res, seen in (((3, ok), "exit 3, output %r, expect 5" % ok), ((0, "garbage"), "exit 0, output 'garbage', expect 5"), ((0, ""), "exit 0, output '', expect 5"),
                          ((-1, ok), "exit -1, output %r, expect 5" % ok)):      # row 2336 slice 8: KV text; the (0, None) case is gone (no runner returns None)
            env = FakeEnv(cut_dry=res)
            r = go(env)
            self.assertEqual(r["stopped_at"], "D", res)
            self.assertEqual((env.record["D"]["status"], env.record["D"]["seen"]), ("not_checked", seen))

    def test_step_e_record_saved_copy_and_unreadable_file(self):
        env = ready(ps="", mt=(100, 100))
        r = step(env, "E")
        old = json.dumps({"enabled": True})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["saved"], SAVED_E)
        self.assertEqual(r["old_file"], old)
        self.assertEqual(r["mtimes"], [100, 100])
        self.assertEqual(env.files[SAVED_E], old)
        self.assertEqual(env.files[SAVED_E + ".md5"], f"{MD5(old)}  {SAVED_E}\n")
        self.assertEqual(r["seen"], f"old file {old!r} saved to {SAVED_E} md5 {MD5(old)}; enabled False; ps ''; keeper-state mtimes 100, 100")
        self.assertEqual(r["command"], "set enabled false in state/dume-keeper-inside.json")
        self.assertEqual(r["time"], NOW)
        for bad in ("not json", "[]", "null"):
            env = ready()
            env.files[INSIDE] = bad
            r = step(env, "E")
            self.assertEqual((r["status"], r["seen"]), ("not_checked", "inside file unreadable"))
            self.assertEqual(env.files[INSIDE], bad)
            self.assertEqual([p for p in env.files if "dume-keeper-inside.saved" in p], [])
        env = ready()
        env.files[SAVED_E] = "earlier copy"
        r = step(env, "E")
        self.assertEqual((r["status"], r["seen"]), ("not_checked", f"{SAVED_E} exists, not overwritten"))
        self.assertEqual(env.files[SAVED_E], "earlier copy")
        self.assertEqual(json.loads(env.files[INSIDE]), {"enabled": True})

    def test_step_e_checks_the_file_as_read_back(self):
        for kw, seen_part in ((dict(freeze_inside=True), "enabled True"), (dict(inside_after="garbage"), "enabled None"), (dict(inside_after='{"x": 1}'), "enabled None")):
            env = ready(**kw)
            r = step(env, "E")
            self.assertEqual(r["status"], "not_checked", kw)
            self.assertIn(seen_part, r["seen"])
            self.assertNotIn("Error", r["seen"])
        env = ready(ps="9 keeper.py once")
        r = step(env, "E")
        self.assertEqual(r["status"], "not_checked")
        self.assertIn("ps '9 keeper.py once'", r["seen"])

    def test_step_f_every_outcome(self):
        env = ready()
        r = step(env, "F")
        ok = "applied: 5 moved, 0 already at 0, 0 not checked, 0 refused"
        self.assertEqual((r["status"], r["seen"]), ("ok", "exit 0, " + ok))      # row 2336 slice 8: KV text (was "exit 0, created 5 = rows")
        refusal = "ticket 1 already has events in the ledger"
        for res, status, seen in (((2, refusal), "already_applied", f"refused by the cutover, exit 2: {refusal}"),
                                  ((0, refusal), "already_applied", f"refused by the cutover, exit 0: {refusal}"),
                                  ((0, "applied: 4 moved, 0 already at 0, 0 not checked, 0 refused"), "not_checked", "exit 0, output 'applied: 4 moved, 0 already at 0, 0 not checked, 0 refused'"),
                                  ((0, "applied: 5 moved, 0 already at 0, 1 not checked, 0 refused"), "not_checked", "exit 0, output 'applied: 5 moved, 0 already at 0, 1 not checked, 0 refused'"),
                                  ((1, ok), "not_checked", f"exit 1, output {ok!r}"),
                                  ((0, "garbage"), "not_checked", "exit 0, output 'garbage'"),
                                  ((2, "other"), "not_checked", "exit 2, output 'other'")):
            env = ready(cut_apply=res)
            r = step(env, "F")
            self.assertEqual((r["status"], r["seen"]), (status, seen), res)
            self.assertEqual(env.calls.count("cutover_apply"), 1)

    def test_step_g_every_outcome(self):
        env = ready()
        r = step(env, "G")
        self.assertEqual((r["status"], r["seen"]), ("ok", "retired I18,I21, verifier ran clean"))
        self.assertEqual(r["command"], "ledger_verify.py without I18,I21")
        self.assertEqual(env.retired, ["I18", "I21"])
        for v, seen in (({"exit": 0, "failing": ["I07"]}, "verifier exit 0, failing: I07"), ({"exit": 1, "failing": []}, "verifier exit 1, failing: unnamed"),
                        ({"exit": 1}, "verifier exit 1, failing: unnamed"), ({"exit": 1, "failing": None}, "verifier exit 1, failing: unnamed"),
                        ({"exit": 3, "failing": ["I07", "I09"]}, "verifier exit 3, failing: I07, I09"), ({}, "verifier exit None, failing: unnamed")):
            env = ready(verifier=v)
            r = step(env, "G")
            self.assertEqual((r["status"], r["seen"]), ("not_checked", seen), v)

    def test_step_h_records_and_shadow_daily_is_informational(self):
        env = ready()
        r = step(env, "H")
        want = {"drift": {"not_checked": [], "ok": True}, "shadow_daily": {"exit": 0}, "test_ticket": {"from": 0, "to": 1, "ok": True}}
        self.assertEqual(r["checks"], want)
        self.assertEqual(r["seen"], '{"drift": {"not_checked": [], "ok": true}, "shadow_daily": {"exit": 0}, "test_ticket": {"from": 0, "ok": true, "to": 1}}')
        self.assertEqual(r["command"], "drift check; shadow_daily; test ticket moved one stage")
        env = ready(shadow={"exit": 1}, ticket={"from": 3, "to": 4})
        r = step(env, "H")
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["checks"]["shadow_daily"], {"exit": 1})
        self.assertEqual(r["checks"]["test_ticket"], {"from": 3, "to": 4, "ok": True})
        for t in ({"from": None, "to": 1}, {"from": "0", "to": 1}, {"from": 0, "to": 2}, {}):
            env = ready(ticket=t)
            r = step(env, "H")
            self.assertEqual(r["status"], "not_checked", t)
            self.assertFalse(r["checks"]["test_ticket"]["ok"])
            self.assertNotIn("Error", r["seen"])

    def test_run_step_gates_for_f_g_h_and_whitespace_go(self):
        for s in ("E2", "E", "F", "G", "H"):
            for g in (None, "", "   ", "\t\n"):
                env = ready()
                r = step(env, s, go=g)
                self.assertEqual((r["status"], r["seen"], r["command"]), ("refused", "needs --go with the text of Alan's word", k.STEP_CMDS[s]), (s, g))
                self.assertEqual(env.calls, ["save_record"])
                self.assertEqual(r["time"], NOW)
            for missing in "ABCD":
                env = ready()
                env.record[missing] = {"status": "not_checked"}
                r = step(env, s)
                self.assertEqual((r["status"], r["seen"]), ("refused", "steps A to D are not all recorded ok"), (s, missing))
                env.record.pop(missing)
                self.assertEqual(step(env, s)["status"], "refused")
                self.assertEqual(env.calls.count("save_record"), 2)
        for s in "ABCD":  # A to D need no go text
            env = FakeEnv()
            r = step(env, s, go=None)
            self.assertNotEqual(r["status"], "refused", s)
        env = ready()
        self.assertEqual(step(env, "H", go=" x ")["status"], "ok")
        self.assertEqual(env.record["H"]["time"], NOW)

    def test_run_step_records_any_exception_as_not_checked(self):
        for exc in (OSError, ValueError, RuntimeError):
            env = FakeEnv(boom="git_log", boom_type=exc)
            r = step(env, "A")
            self.assertEqual((r["status"], r["seen"], r["command"], r["time"]), ("not_checked", f"{exc.__name__}: boom git_log", k.STEPS["A"], NOW))
            self.assertEqual(env.record["A"], r)

    def test_run_return_values_and_times(self):
        env = FakeEnv()
        r = go(env)
        self.assertEqual(r, {"stopped_at": None, "record": env.record})
        self.assertEqual(sorted(env.record), ["A", "B", "C", "D", "E", "E2", "F", "G", "H"])
        for s in ["A", "B", "C", "D", "E", "E2", "F", "G", "H"]:
            self.assertEqual(env.record[s]["time"], NOW, s)
        env = FakeEnv(git="x")
        self.assertEqual(go(env), {"stopped_at": "A", "record": env.record})
        env = FakeEnv()
        r = k.run(env, state_dir=STATE, expect=5, ts=1, kv=True)
        self.assertEqual(r, {"stopped_at": "E", "record": env.record, "why": "no --go text: nothing past step D"})
        env = ready()
        env.record.update({x: {"status": "ok"} for x in "EFG"})  # H needs the go text too: run stops before it, nothing is called
        r = k.run(env, state_dir=STATE, expect=5, ts=1, go=" ", kv=True)
        self.assertEqual(r, {"stopped_at": "H", "record": env.record, "why": "no --go text: nothing past step D"})
        self.assertEqual(env.calls, [])
        env = ready()
        env.record["E"] = {"status": "ok"}
        env.record["F"] = {"status": "already_applied"}
        r = go(env)
        self.assertEqual(r, {"stopped_at": "F", "record": env.record})
        self.assertEqual(env.calls, [])

    def test_rollback_paths(self):
        for g in (None, "", "  "):
            env = FakeEnv()
            r = k.rollback(env, state_dir=STATE, go=g)
            self.assertEqual((r["status"], r["seen"], r["command"], r["time"]), ("refused", "needs --go with the text of Alan's word" + W, k.STEPS["I"], NOW))
            self.assertEqual(env.calls, ["save_record"])
        env = FakeEnv()
        env.files[CRON_PATH], env.files[CRON_PATH + ".md5"] = BODY, f"{MD5(BODY)}  {CRON_PATH}\n"  # no record of B: the default path
        env.record = {"A": {"status": "ok"}}
        r = k.rollback(env, state_dir=STATE, go="  x ")
        self.assertEqual(r["status"], "not_checked")
        self.assertEqual(r["seen"], f"put back {CRON_PATH} (md5 {MD5(BODY)}); board: no saved board file: nothing touched; keeper switch: no saved copy of the inside file in the record: not checked; cutover events stay in the ledger (not removed)" + W)
        self.assertEqual((r["command"], r["time"], env.restored), (k.STEPS["I"], NOW, BODY))
        self.assertEqual(env.record["A"], {"status": "ok"})
        self.assertEqual(env.record["I"], r)
        self.assertEqual((env.calls.count("restore_cron_line"), env.calls.count("stop_board_writes")), (1, 0))
        other = "/elsewhere/saved.txt"  # the path B recorded wins over the default
        env = FakeEnv()
        env.files[other], env.files[other + ".md5"] = "x keeper.py", f"{MD5('x keeper.py')}  {other}\n"
        env.record = {"B": {"status": "ok", "path": other}}
        r = k.rollback(env, state_dir=STATE, go="go")
        self.assertEqual((r["status"], env.restored), ("not_checked", "x keeper.py"))
        env = FakeEnv()  # md5 file missing
        env.files[CRON_PATH] = BODY
        r = k.rollback(env, state_dir=STATE, go="go")
        self.assertEqual((r["status"], r["seen"]), ("not_checked", f"saved file {CRON_PATH} does not match its md5: nothing put back" + W))
        self.assertEqual(r["command"], k.STEPS["I"])
        self.assertNotIn("restore_cron_line", env.calls)
        env = FakeEnv()  # saved file gone: any error is recorded, not raised
        r = k.rollback(env, state_dir=STATE, go="go")
        self.assertEqual((r["status"], r["time"], r["command"]), ("not_checked", NOW, k.STEPS["I"]))
        self.assertTrue(r["seen"].startswith("KeyError:"))
        env = FakeEnv(boom="restore_cron_line", boom_type=ValueError)
        env.files[CRON_PATH], env.files[CRON_PATH + ".md5"] = BODY, f"{MD5(BODY)}  {CRON_PATH}\n"
        r = k.rollback(env, state_dir=STATE, go="go")
        self.assertEqual((r["status"], r["seen"]), ("not_checked", "ValueError: boom restore_cron_line" + W))


if __name__ == "__main__":
    unittest.main()
