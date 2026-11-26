"""P3 done contract (docs/implementation-plan.md, "P3 Rules file and the hourly sweep"): one rules file drives every HOURLY_TICK; sweeps never write.
Each class D1 to D5 is one numbered line of the plan's Done list; N6 to N10 are the "New" lines the Done list does not number. Design: "The loop and the hourly sweep" and each stage's "Hourly rungs".
The sweep is bifrost/sweep.py; its rules are engine/rules/sweep.json. It opens the ledger read-only and returns envelopes; Dum-E (bifrost/dume.py) is the one that writes them.
LIMIT of these tests: the measures (branch, named tests passing, commits, lines, last commit; the queue state; the cut) come from a function the caller hands in, here a table in the test;
the scripts that take them from git and GitHub are P5 to P8. The ticket state is P1's built-in fold with two more keys set by the test; the state engine is P2."""
import hashlib
import json
import os
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ENGINE))

T0 = 1_795_000_000
H = 3600


def env(ticket, seq, kind, ts, stage=None, **body):
    out = {"ticket": ticket, "seq": seq, "source": "engine", "source_id": f"{ticket}-{seq}", "event": {"kind": kind, **body}, "actor": "dume-bot", "role": "Engine", "ts": ts}
    if stage is not None:
        out["stage"] = stage
    return out


def decide(state, e):
    """P1's fold, plus the two keys the sweep reads that the engine of P2 will hold: the Active Sprint flag and the done-check."""
    from bifrost import dume
    st = dume.fold(state, e)
    ev = e["event"]
    if "active_sprint" in ev:
        st["active_sprint"] = ev["active_sprint"]
    if "done_check" in ev:
        st["done_check"] = ev["done_check"]
    if "checks" in ev:
        st["checks"] = ev["checks"]
    return st


class Case(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, sweep
        self.dume, self.sweep = dume, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p3-")
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now = T0
        self.gw = dume.Gateway(self.path, now=lambda: self.now, decide=decide)
        self.addCleanup(self.gw.close)
        self.measures = {}
        self.seq = {}

    def put(self, ticket, kind, ts, stage=None, **body):
        self.seq[ticket] = self.seq.get(ticket, 0) + 1
        got = self.gw.append(env(ticket, self.seq[ticket], kind, ts, stage, **body))
        self.assertEqual(got["status"], "accepted", got)

    def measure(self, ticket, name):
        return self.measures.get((ticket, name))

    def run_sweep(self, at, rules=None, write=True):
        """One sweep at the hour `at` (hours after T0). With `write`, Dum-E takes the envelopes in, as the tower job does."""
        self.now = T0 + int(at * H)
        out = self.sweep.sweep(self.path, self.now, rules=rules, measure=self.measure)
        if write:
            for e in out:
                self.assertEqual(self.dume.problems(e, numbered=False), [], e)
                self.dume.queue_out(self.path, e, self.now)
            res = self.gw.replay()
            self.assertEqual((res["rejected"], res["conflict"]), (0, 0), res)
        return out

    def kinds(self, out, ticket=None):
        return [e["event"]["kind"] for e in out if ticket in (None, e["ticket"])]

    def build(self, ticket="1800", tests=0, commits=0):
        self.put(ticket, "TICKET_CREATED", T0 - 10, 0)
        self.put(ticket, "BRANCH_CREATED", T0, 2, branch=f"t-{ticket}", base="a" * 40)
        self.measures[(ticket, "build_progress")] = {"branch_exists": True, "tests_passing": tests, "commits": commits, "lines_changed": 0, "last_commit_ts": T0}


def rules_copy(folder, change):
    """A copy of the shipped rules file with one change made by the test: the code is the same, only the file differs."""
    rules = json.loads((ENGINE / "rules" / "sweep.json").read_text(encoding="utf-8"))
    change(rules)
    p = os.path.join(folder, "sweep.json")
    Path(p).write_text(json.dumps(rules), encoding="utf-8")
    return p


class D1RuleChanged(Case):
    def test_rule_changed_in_the_file_changes_the_tick_with_no_code_change(self):
        self.build()
        self.run_sweep(0)

        def later(rules):
            row = [r for r in rules["rungs"] if r["stage"] == 2 and r["hour"] == 2]
            self.assertEqual(len(row), 1)
            row[0]["hour"] = 3
        moved = self.sweep.load(rules_copy(self.dir.name, later))
        self.assertNotIn("BUILD_REASSIGNED", self.kinds(self.run_sweep(2, rules=moved, write=False)))      # the file says hour 3 now
        self.assertIn("BUILD_REASSIGNED", self.kinds(self.run_sweep(2, write=False)))                      # the shipped file says hour 2
        self.assertIn("BUILD_REASSIGNED", self.kinds(self.run_sweep(3, rules=moved, write=False)))

    def test_rule_changed_action_and_escalation_come_from_the_file(self):
        self.build()
        self.run_sweep(0)

        def other(rules):
            row = [r for r in rules["rungs"] if r["stage"] == 2 and r["hour"] == 2][0]
            row["on_fail"] = {"event": "BUILD_NUDGED", "escalate": ["Jarvis"]}
        out = self.run_sweep(2, rules=self.sweep.load(rules_copy(self.dir.name, other)), write=False)
        self.assertIn("BUILD_NUDGED", self.kinds(out))
        self.assertNotIn("BUILD_REASSIGNED", self.kinds(out))
        esc = [e for e in out if e["event"]["kind"] == "ESCALATED"]
        self.assertEqual([e["event"]["to"] for e in esc], [["Jarvis"]])

    def test_rule_changed_the_file_is_one_row_per_stage_per_rung_with_the_six_fields(self):
        rules = json.loads((ENGINE / "rules" / "sweep.json").read_text(encoding="utf-8"))
        for row in rules["rungs"]:
            for field in ("stage", "hour", "gather", "act", "verify", "action"):
                self.assertIn(field, row, row)
        self.assertEqual(sorted({r["stage"] for r in rules["rungs"]}), [0, 2, 3, 4, 5])                    # no rungs in 1 Ready for Build: the ticket waits for the pickup
        seen = [(r["stage"], json.dumps(r["hour"], sort_keys=True)) for r in rules["rungs"]]
        self.assertEqual(len(seen), len(set(seen)))

    def test_rule_changed_a_bad_rules_file_is_refused_whole(self):
        for name, change in {"an unknown verify": lambda r: r["rungs"][0].update(verify="looks fine"), "an unknown gather": lambda r: r["rungs"][0].update(gather="guess"),
                             "a stage with no rungs allowed": lambda r: r["rungs"][0].update(stage=1), "a missing field": lambda r: r["rungs"][0].pop("act"),
                             "two rows for one rung": lambda r: r["rungs"].append(dict(r["rungs"][0])), "a role that is not one": lambda r: r["rungs"][0].update(on_fail={"event": None, "escalate": ["Somebody"]}),
                             "an hour below 0": lambda r: r["rungs"][0].update(hour=-1)}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.sweep.load(rules_copy(self.dir.name, change))


class D2NoDatabaseWrite(Case):
    def test_no_write_the_sweep_runs_on_a_database_opened_read_only_and_leaves_the_file_as_it_was(self):
        self.build()
        self.put("1801", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.gw.close()
        for f in (self.path, self.path + "-wal", self.path + "-shm"):
            if os.path.exists(f) and f != self.path:
                self.fail(f"{f} is left after the close")
        before = hashlib.sha256(Path(self.path).read_bytes()).hexdigest()
        os.chmod(self.path, 0o444)
        os.chmod(self.dir.name, 0o555)                                 # nothing can be made beside the file either
        try:
            out = self.sweep.sweep(self.path, T0 + 2 * H, measure=self.measure)
            self.assertIn("BUILD_REASSIGNED", self.kinds(out))
            self.assertEqual(sorted(os.listdir(self.dir.name)), ["ledger.db", "ledger.db.backup.jsonl"])
        finally:
            os.chmod(self.dir.name, 0o755)
            os.chmod(self.path, 0o644)
        self.assertEqual(hashlib.sha256(Path(self.path).read_bytes()).hexdigest(), before)

    def test_no_write_the_connection_the_sweep_opens_refuses_a_write(self):
        self.build()
        con = self.sweep.open_read_only(self.path)
        self.addCleanup(con.close)
        for sql in ("INSERT INTO rejected (ts, reason, payload) VALUES (1, 'x', '{}')", "UPDATE ticket_state SET stage = 6", "DELETE FROM outbox", "CREATE TABLE x (a)"):
            with self.subTest(sql=sql), self.assertRaises(sqlite3.OperationalError):
                con.execute(sql)

    def test_no_write_the_module_holds_no_write_statement_and_does_not_call_the_gateway(self):
        src = (ENGINE / "bifrost" / "sweep.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\b(INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER)\s+(INTO|FROM|TABLE|INDEX|OR)\b", src), [])
        self.assertEqual(re.findall(r"Gateway|queue_out|\.append\(\s*env|take_in|db\.connect|db\.migrate|commit\(", src), [])
        self.assertIn("mode=ro", src)

    def test_no_write_a_ledger_file_that_is_not_there_is_an_error_and_is_not_made(self):
        missing = os.path.join(self.dir.name, "nothing.db")
        with self.assertRaises(FileNotFoundError):
            self.sweep.sweep(missing, T0, measure=self.measure)
        self.assertFalse(os.path.exists(missing))


class D3BacklogActiveSprintOnly(Case):
    def test_backlog_row_not_in_active_sprint_gets_no_tick(self):
        self.put("1700", "TICKET_CREATED", T0, 0)
        self.put("1701", "TICKET_CREATED", T0, 0, active_sprint=False)
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        for hour in (0, 1, 2, 4, 30):
            with self.subTest(hour=hour):
                out = self.run_sweep(hour, write=False)
                self.assertEqual({e["ticket"] for e in out}, {"1702"})
        self.assertEqual(self.kinds(self.run_sweep(0, write=False)), ["HOURLY_TICK"])

    def test_backlog_rungs_of_an_active_sprint_row(self):
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        ticks = {}
        for hour in range(0, 6):
            out = self.run_sweep(hour)
            ticks[hour] = [(e["event"]["kind"], e["event"].get("act")) for e in out]
        self.assertEqual(ticks[0], [("HOURLY_TICK", "ready_work")])
        self.assertEqual(ticks[1], [("HOURLY_TICK", "waiting")])
        self.assertEqual(ticks[2], [("HOURLY_TICK", "ready_work")])
        self.assertEqual(ticks[3], [("HOURLY_TICK", "waiting")])
        self.assertEqual(ticks[4], [("HOURLY_TICK", "none"), ("ESCALATED", None)])
        self.assertEqual(ticks[5], [("HOURLY_TICK", "waiting")])

    def test_backlog_no_rungs_in_ready_for_build(self):
        self.put("1703", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.put("1703", "READY_CHECK_PASSED", T0, 1)
        for hour in (0, 2, 4, 9):
            self.assertEqual(self.run_sweep(hour, write=False), [])


class D4BuildNoMovement(Case):
    def test_build_hour_2_with_no_movement_gives_a_build_reassigned_envelope(self):
        self.build()
        self.assertEqual(self.kinds(self.run_sweep(0)), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"])      # hour 0: the baseline
        self.assertEqual(self.kinds(self.run_sweep(1)), ["HOURLY_TICK"])
        out = self.run_sweep(2)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_REASSIGNED"])
        e = out[-1]
        self.assertEqual((e["ticket"], e["stage"], e["role"], e["source"], e["ts"]), ("1800", 2, "Sweep", "sweep", T0 + 2 * H))
        self.assertNotIn("seq", e)                                      # the sweep hands it over; Dum-E numbers it
        self.assertEqual(e["event"]["movement"], {"tests_passing": 0, "commits": 0, "moved": False})
        self.assertEqual(e["result"], "fail")
        self.assertEqual(self.dume.problems(e, numbered=False), [])
        self.assertEqual(self.gw.state("1800")["stage"], 2)             # reassigned, not moved: the branch is kept

    def test_build_hour_2_with_movement_keeps_going(self):
        for name, tests, commits in (("more named tests pass", 3, 0), ("no more tests, new commits", 0, 2)):
            with self.subTest(name):
                t = f"19{tests}{commits}"
                self.build(t)
                self.run_sweep(0)
                self.measures[(t, "build_progress")].update(tests_passing=tests, commits=commits)
                out = self.run_sweep(2)
                self.assertEqual(self.kinds(out, t), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"])
                self.assertEqual([e for e in out if e["ticket"] == t][-1]["result"], "pass")

    def test_build_a_measure_that_could_not_be_taken_is_not_checked_never_no_movement(self):
        self.build()
        self.run_sweep(0)
        del self.measures[("1800", "build_progress")]
        out = self.run_sweep(2)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"])
        self.assertEqual(out[-1]["result"], "not checked")

    def test_build_hour_4_no_movement_again_stops_the_build_and_tells_jarvis_and_wanda(self):
        self.build()
        for hour in (0, 2):
            self.run_sweep(hour)
        out = self.run_sweep(4)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_STOPPED", "ESCALATED"])
        self.assertEqual(out[-1]["event"]["to"], ["Jarvis", "Wanda"])
        self.assertEqual(out[-1]["event"]["live"], ["Jarvis"])          # Wanda is never told live: the retro feed

    def test_build_hour_4_still_moving_is_kept_open_and_both_are_told(self):
        self.build()
        self.run_sweep(0)
        for hour, n in ((2, 2), (4, 5)):
            self.measures[("1800", "build_progress")]["tests_passing"] = n
            out = self.run_sweep(hour)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "ESCALATED"])

    def test_build_after_hour_4_measured_every_2_hours_and_a_hard_stop_at_8(self):
        self.build()
        self.run_sweep(0)
        n = 0
        for hour in (2, 4, 6):
            n += 1
            self.measures[("1800", "build_progress")]["tests_passing"] = n
            out = self.run_sweep(hour)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"])
        self.assertEqual(self.kinds(self.run_sweep(7)), ["HOURLY_TICK"])
        self.measures[("1800", "build_progress")]["tests_passing"] = 9                                     # moving, and stopped all the same
        self.assertIn("BUILD_STOPPED", self.kinds(self.run_sweep(8)))

    def test_build_the_clock_does_not_restart_on_a_reassign_and_a_qa_fail_opens_a_new_window(self):
        self.build()
        for hour in (0, 2):
            self.run_sweep(hour)                                         # reassigned at +2
        self.assertEqual(self.kinds(self.run_sweep(3)), ["HOURLY_TICK"])
        self.assertIn("BUILD_STOPPED", self.kinds(self.run_sweep(4)))    # hour 4 of the same clock
        self.build("1810")
        self.put("1810", "BUILD_EXIT_CHECKED", T0 + 1 * H, 3)
        self.put("1810", "QA_FAILED", T0 + 5 * H, 2)
        out = self.run_sweep(5)
        self.assertEqual((self.kinds(out, "1810"), [e["event"]["hour"] for e in out if e["ticket"] == "1810"][0]), (["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"], 0))
        self.assertIn("BUILD_PROGRESS_MEASURED", self.kinds(self.run_sweep(7), "1810"))


class D5RetroFeed(Case):
    def test_retro_feed_file_holds_every_escalation_of_a_test_day(self):
        cut = self.sweep.feed_cut(T0)                                    # the 04:00 Dubai cut that closes the day T0 is in
        start = cut - 24 * H
        self.put("1702", "TICKET_CREATED", start + 1 * H, 0, active_sprint=True)                           # Backlog: Wanda at +4
        self.put("1800", "TICKET_CREATED", start, 0)
        self.put("1800", "BRANCH_CREATED", start + 2 * H, 2, branch="t-1800", base="a" * 40)               # Build, no movement: Jarvis and Wanda at +4
        self.measures[("1800", "build_progress")] = {"branch_exists": True, "tests_passing": 0, "commits": 0, "lines_changed": 0, "last_commit_ts": start}
        made = []
        for hour in range(0, 24):
            self.now = start + hour * H
            out = self.sweep.sweep(self.path, self.now, measure=self.measure)
            for e in out:
                self.dume.queue_out(self.path, e, self.now)
            self.gw.replay()
            made += [e for e in out if e["event"]["kind"] == "ESCALATED"]
        self.assertGreaterEqual(len(made), 2)
        self.assertEqual({e["ticket"] for e in made}, {"1702", "1800"})
        self.put("1900", "ESCALATED", cut + 60, to=["Wanda"], why="after the cut: tomorrow's feed")
        out = os.path.join(self.dir.name, "retro-feed.jsonl")
        n = self.sweep.retro_feed(self.path, cut, out)
        lines = [json.loads(x) for x in Path(out).read_text(encoding="utf-8").splitlines()]
        self.assertEqual(n, len(made))
        self.assertEqual([(x["ticket"], x["ts"], x["to"]) for x in lines], [(e["ticket"], e["ts"], e["event"]["to"]) for e in made])
        for x in lines:
            self.assertEqual(sorted(x), ["event_id", "hour", "live", "stage", "ticket", "time_dubai", "to", "ts", "why"])
        self.assertEqual(self.sweep.retro_feed(self.path, cut + 24 * H, out), 1)                           # the next day holds the one after the cut, and only it
        self.assertEqual(json.loads(Path(out).read_text(encoding="utf-8"))["ticket"], "1900")

    def test_retro_feed_the_cut_is_0400_dubai(self):
        cut = self.sweep.feed_cut(T0)
        self.assertEqual(self.dume.dubai(cut)[11:], "04:00:00 +04:00")
        self.assertTrue(cut - 24 * H <= T0 < cut)
        self.assertEqual(self.sweep.feed_cut(cut), cut + 24 * H)

    def test_retro_feed_a_day_with_no_escalation_is_an_empty_file_not_a_missing_one(self):
        out = os.path.join(self.dir.name, "retro-feed.jsonl")
        self.assertEqual(self.sweep.retro_feed(self.path, self.sweep.feed_cut(T0), out), 0)
        self.assertEqual(Path(out).read_text(encoding="utf-8"), "")


class N6SameSweepTwice(Case):
    def test_the_same_hour_swept_twice_changes_nothing(self):
        self.build()
        first = self.run_sweep(0)
        n = self.gw.con.execute("SELECT count(*) FROM event_log").fetchone()[0]
        self.now = T0 + 20 * 60
        again = self.sweep.sweep(self.path, self.now, measure=self.measure)
        self.assertEqual(again, [])                                      # the tick of this hour is in the ledger: nothing to hand over
        self.assertEqual({e["source_id"] for e in first}, {f"1800:2:{T0}:0:tick", f"1800:2:{T0}:0:BUILD_PROGRESS_MEASURED"})
        self.assertEqual(self.gw.con.execute("SELECT count(*) FROM event_log").fetchone()[0], n)

    def test_a_rung_missed_in_an_outage_is_made_up_at_the_next_sweep_in_order(self):
        self.build()
        self.run_sweep(0)
        out = self.run_sweep(5)                                          # hours 1 to 4 were never swept
        hours = [(e["event"]["hour"], e["event"]["kind"]) for e in out]
        self.assertEqual(hours, [(2, "HOURLY_TICK"), (2, "BUILD_PROGRESS_MEASURED"), (2, "BUILD_REASSIGNED"), (4, "HOURLY_TICK"), (4, "BUILD_PROGRESS_MEASURED"), (4, "BUILD_STOPPED"),
                                 (4, "ESCALATED"), (5, "HOURLY_TICK")])


class N7HeldRows(Case):
    def test_a_held_row_gets_no_rung_and_one_held_n_days_line_a_day(self):
        self.build()
        self.put("1800", "HOLD_SET", T0 + 1 * H, 2, actor="wanda", reason="waiting for a decision")
        for hour in (2, 4, 8, 23):
            self.assertEqual(self.run_sweep(hour), [], hour)
        out = self.run_sweep(25)
        self.assertEqual([(e["event"]["kind"], e["event"]["days"], e["event"]["line"]) for e in out], [("HELD_LINE", 1, "held 1 day: waiting for a decision")])
        self.assertEqual(self.run_sweep(30), [])
        self.assertEqual(self.run_sweep(49)[0]["event"]["line"], "held 2 days: waiting for a decision")

    def test_a_released_hold_gets_its_rungs_again(self):
        self.build()
        self.put("1800", "HOLD_SET", T0 + 1 * H, 2, reason="x")
        self.put("1800", "HOLD_RELEASED", T0 + 3 * H, 2)
        self.assertIn("HOURLY_TICK", self.kinds(self.run_sweep(3)))


class N8QaAndMergeRungs(Case):
    def qa(self, checks):
        self.build()
        self.put("1800", "BUILD_EXIT_CHECKED", T0, 3, checks=checks)

    def test_qa_hour_4_a_blocking_check_with_no_result_goes_to_jarvis_and_wanda_with_each_line(self):
        checks = {"test-honesty": {"result": "pass", "blocking": True}, "ci": {"result": None, "blocking": True}, "mac": {"result": None, "blocking": False}}
        self.qa(checks)
        acts = {}
        for hour in range(0, 5):
            out = self.run_sweep(hour)
            acts[hour] = [(e["event"]["kind"], e["event"].get("act")) for e in out]
        self.assertEqual(acts[0], [("HOURLY_TICK", "log_checks")])
        self.assertEqual(acts[1], [("HOURLY_TICK", "start_missing"), ("QA_CHECK_START_DUE", None)])
        self.assertEqual(acts[2], [("HOURLY_TICK", "rerun_once"), ("QA_CHECK_RERUN_DUE", None)])
        self.assertEqual(acts[3], [("HOURLY_TICK", "waiting")])
        self.assertEqual(acts[4], [("HOURLY_TICK", "none"), ("ESCALATED", None)])
        esc = out[-1]["event"]
        self.assertEqual((esc["to"], esc["live"]), (["Jarvis", "Wanda"], ["Jarvis"]))
        self.assertEqual(esc["checks"], {"ci": "not checked", "mac": "not run", "test-honesty": "pass"})    # a Mac shard with no result is "not run" and never blocks

    def test_qa_with_every_blocking_check_in_gives_no_escalation(self):
        self.qa({"test-honesty": {"result": "pass", "blocking": True}, "ci": {"result": "fail", "blocking": True}, "mac": {"result": None, "blocking": False}})
        for hour in range(0, 5):
            self.assertEqual(self.kinds(self.run_sweep(hour)), ["HOURLY_TICK"], hour)

    def test_ready_to_merge_hour_4_not_merged_goes_to_jarvis_and_wanda_with_the_queue_state(self):
        self.build()
        self.put("1800", "QA_PASSED", T0, 4)
        self.measures[("1800", "merge_queue")] = {"state": "queued", "position": 3}
        self.assertEqual(self.kinds(self.run_sweep(0)), ["HOURLY_TICK", "MERGE_QUEUE_DUE"])
        out = self.run_sweep(2)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK"])
        self.assertEqual(out[0]["event"]["gathered"], {"state": "queued", "position": 3})
        out = self.run_sweep(4)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "ESCALATED"])
        self.assertEqual(out[-1]["event"]["gathered"], {"state": "queued", "position": 3})

    def test_merged_with_the_done_check_failing_goes_to_wanda_in_the_feed_only(self):
        self.build()
        self.put("1800", "MERGED", T0, 5, done_check="fail")
        out = self.run_sweep(0)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "ESCALATED"])
        self.assertEqual((out[-1]["event"]["to"], out[-1]["event"]["live"]), (["Wanda"], []))
        self.build("1801")
        self.put("1801", "MERGED", T0, 5, done_check="pass")
        self.assertEqual(self.kinds(self.run_sweep(1), "1801"), ["HOURLY_TICK"])

    def test_merged_and_passing_inside_a_cut_but_not_released_goes_to_jarvis_and_wanda(self):
        self.build()
        self.put("1800", "MERGED", T0, 5, done_check="pass")
        self.measures[("1800", "cut")] = {"cut_ran": True, "merge_in_cut": True}
        out = self.run_sweep(1)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "ESCALATED"])
        self.assertEqual(out[-1]["event"]["to"], ["Jarvis", "Wanda"])
        self.assertEqual(self.kinds(self.run_sweep(2)), ["HOURLY_TICK"])                                   # told once for the stay


class N9Command(Case):
    def test_the_command_prints_the_envelopes_one_a_line_and_writes_nothing(self):
        import subprocess
        self.build()
        self.gw.close()
        before = hashlib.sha256(Path(self.path).read_bytes()).hexdigest()
        r = subprocess.run([sys.executable, "-m", "bifrost.sweep", self.path, "--now", str(T0)], cwd=str(ENGINE), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = [json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual([e["event"]["kind"] for e in got], ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED"])
        self.assertEqual(got[1]["result"], "not checked")                # the command has no measuring script yet (P5): it says so, it does not guess
        self.assertEqual(hashlib.sha256(Path(self.path).read_bytes()).hexdigest(), before)
        r = subprocess.run([sys.executable, "-m", "bifrost.sweep", os.path.join(self.dir.name, "no.db"), "--now", str(T0)], cwd=str(ENGINE), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
