"""P6 (plan C13, goal G11, row 1825): tools/keeper_off.py runs the runbook steps A to I (docs/keeper-off-runbook.md), a recorded result per step.
Every outside action goes through the injected Env (a fake here): the tests touch no crontab, no state file, no verifier, no git, no cutover."""
import hashlib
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
        self.cut_dry = o.get("cut_dry", (0, json.dumps({"rows": 5, "created": 0, "applied": False})))
        self.cut_apply = o.get("cut_apply", (0, json.dumps({"rows": 5, "created": 5, "applied": True})))
        self.verifier = o.get("verifier", {"exit": 0, "failing": []})
        self.drift = o.get("drift", {"not_checked": []})
        self.shadow = o.get("shadow", {"exit": 0})
        self.ticket = o.get("ticket", {"from": 0, "to": 1})
        self.feed_line = o.get("feed_line", "exit 0")
        self.ps, self.mt = o.get("ps", ""), o.get("mt", (100, 100))
        self.boom = o.get("boom")

    def _c(self, name, *a):
        self.calls.append(name)
        if self.boom == name:
            raise OSError("boom " + name)

    def now(self): return "30-11 20:30 Dubai"
    def git_log(self): self._c("git_log"); return self.git
    def crontab(self): self._c("crontab"); return self.cron
    def feed_last_line(self, which): self._c("feed_last_line"); return self.feed_line
    def exists(self, p): return p in self.files
    def read_file(self, p): self._c("read_file"); return self.files[p]
    def write_file(self, p, t): self._c("write_file"); self.files[p] = t
    def cutover(self, args):
        self._c("cutover_apply" if "--apply" in args else "cutover_dry"); self.last_args = args
        return self.cut_apply if "--apply" in args else self.cut_dry
    def ps_keeper(self): self._c("ps_keeper"); return self.ps
    def keeper_state_mtimes(self): self._c("keeper_state_mtimes"); return self.mt
    def retire_invariants(self, ids): self._c("retire_invariants"); self.retired = ids
    def run_verifier(self): self._c("run_verifier"); return self.verifier
    def drift_check(self): self._c("drift_check"); return self.drift
    def shadow_daily(self): self._c("shadow_daily"); return self.shadow
    def move_test_ticket(self): self._c("move_test_ticket"); return self.ticket
    def restore_cron_line(self, text): self._c("restore_cron_line"); self.restored = text
    def stop_board_writes(self): self._c("stop_board_writes")
    def load_record(self): return json.loads(json.dumps(self.record))
    def save_record(self, r): self._c("save_record"); self.record = json.loads(json.dumps(r))


def go(env, **kw):
    return k.run(env, state_dir=STATE, expect=5, ts=1, go=kw.pop("go", "Alan: go"), **kw)


def saved(env):
    return [p for p in env.files if "keeper-cron-saved" in p]


class KeeperOff(unittest.TestCase):
    def test_dry_run_prints_all_steps_and_writes_nothing(self):
        env = FakeEnv()
        out = k.plan_text()
        for s in "ABCDEFGHI":
            self.assertIn(f" {s}. ", out)
        self.assertEqual(k.main([]), 0)  # no flag: prints the plan, touches nothing
        self.assertEqual(env.calls, [])
        self.assertEqual(k.main(["--run"]), 2)  # the real adapters are not wired: not checked, nothing runs

    def test_step_a_refuses_when_a_blocker_is_missing(self):
        env = FakeEnv(git=LOG.replace("W9-4c", "W9-4x"))
        r = go(env)
        self.assertEqual(r["stopped_at"], "A")
        self.assertEqual(env.record["A"]["status"], "refused")
        self.assertIn("W9-4c", env.record["A"]["seen"])
        self.assertNotIn("crontab", env.calls)

    def test_step_b_saves_the_cron_line_and_its_md5(self):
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

    def test_step_c_stops_when_a_feed_line_is_missing(self):
        env = FakeEnv(cron="\n".join(KEEPER + FEEDS[:1]))
        r = go(env)
        self.assertEqual(r["stopped_at"], "C")
        self.assertEqual(env.record["C"]["status"], "not_checked")
        self.assertIn("run-feed-clark.sh", env.record["C"]["seen"])
        self.assertNotIn("cutover_dry", env.calls)

    def test_step_d_stops_on_a_bad_dry_run_or_a_count_mismatch(self):
        for res in [(1, "{}"), (2, "{}"), (0, ""), (0, json.dumps({"rows": 4, "created": 0}))]:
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
        r = k.rollback(env, state_dir=STATE, go="Alan: go")
        self.assertEqual(env.restored.splitlines(), KEEPER)
        self.assertIn("stop_board_writes", env.calls)
        self.assertIn("cutover events stay in the ledger", env.record["I"]["seen"])
        self.assertEqual(env.record["I"]["status"], "ok")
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

    def test_nothing_past_step_d_runs_without_the_go_flag(self):
        for g in (None, "", "   "):
            env = FakeEnv()
            r = k.run(env, state_dir=STATE, expect=5, ts=1, go=g)
            self.assertEqual(r["stopped_at"], "E")
            self.assertEqual(list(env.record), ["A", "B", "C", "D"])
            for c in ("cutover_apply", "ps_keeper", "retire_invariants", "run_verifier", "drift_check", "restore_cron_line", "stop_board_writes"):
                self.assertNotIn(c, env.calls)
            self.assertEqual(json.loads(env.files[INSIDE]), {"enabled": True})
        self.assertEqual(k.main(["--go", "Alan: go"]), 2)  # real adapters not wired
        self.assertEqual(k.main(["--rollback"]), 2)  # rollback also needs the go text


if __name__ == "__main__":
    unittest.main()
