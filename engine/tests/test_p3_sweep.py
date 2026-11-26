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
        self.now = max(self.now, ts)                                   # the gateway refuses an event dated ahead of its clock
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

    def test_rule_changed_a_bad_rules_file_is_refused_whole(self):
        for name, change in {"an unknown verify": lambda r: r["rungs"][0].update(verify="looks fine"), "an unknown gather": lambda r: r["rungs"][0].update(gather="guess"),
                             "a stage with no rungs allowed": lambda r: r["rungs"][0].update(stage=1), "a missing field": lambda r: r["rungs"][0].pop("act"),
                             "two rows for one rung": lambda r: r["rungs"].append(dict(r["rungs"][0])), "a role that is not one": lambda r: r["rungs"][0].update(on_fail={"event": None, "escalate": ["Somebody"]}),
                             "an hour below 0": lambda r: r["rungs"][0].update(hour=-1), "a live role that is not one": lambda r: r.update(live=["Jarvs"]),
                             "no clocks": lambda r: r.pop("clocks"), "a clock that is no list": lambda r: r["clocks"].update({"2": "BRANCH_CREATED"}),
                             "ends that is no true or false": lambda r: r["rungs"][0].update(action={"fail": {"event": "X", "escalate": [], "ends": "no"}}),
                             "escalate that is no list": lambda r: r["rungs"][0].update(action={"fail": {"event": None, "escalate": None}}),
                             "a verify that is no word": lambda r: r["rungs"][0].update(verify=["x"])}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.sweep.load(rules_copy(self.dir.name, change))


class D2NoDatabaseWrite(Case):
    def test_no_write_the_sweep_runs_on_a_database_opened_read_only_and_leaves_the_file_as_it_was(self):
        self.build()
        self.put("1801", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.run_sweep(0)                                              # the baseline of hour 0 is in the ledger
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

    def test_build_hour_4_no_movement_again_stops_the_build_and_tells_jarvis_and_wanda(self):
        self.build()
        for hour in (0, 2):
            self.run_sweep(hour)
        out = self.run_sweep(4)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_STOPPED", "ESCALATED"])
        self.assertEqual(out[-1]["event"]["to"], ["Jarvis", "Wanda"])
        self.assertEqual(out[-1]["event"]["live"], ["Jarvis"])          # Wanda is never told live: the retro feed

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

class N6SameSweepTwice(Case):
    def test_a_rung_missed_in_an_outage_is_made_up_at_the_next_sweep_in_order(self):
        self.build()
        self.run_sweep(0)
        self.measures[("1800", "build_progress")]["tests_passing"] = 5
        out = self.run_sweep(5)                                          # hours 1 to 4 were never swept; a measure is of now, so no late rung stops or reassigns (review finding 1)
        self.assertEqual([(e["event"]["hour"], e["event"]["kind"], e.get("result"), e["ts"]) for e in out],
                         [(2, "HOURLY_TICK", "not checked", T0 + 2 * H), (4, "HOURLY_TICK", "not checked", T0 + 4 * H), (5, "HOURLY_TICK", None, T0 + 5 * H)])
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.assertEqual([(e["event"]["hour"], e["event"]["kind"]) for e in self.run_sweep(5) if e["ticket"] == "1702"],
                         [(0, "HOURLY_TICK"), (2, "HOURLY_TICK"), (4, "HOURLY_TICK"), (4, "ESCALATED"), (5, "HOURLY_TICK")])      # a rung that needs no measure is made up

    def test_one_ticket_that_cannot_be_swept_does_not_stop_the_others(self):
        """Review finding 3: a measuring script that fails is "not checked"; a ticket whose state cannot be read gives one line; the rest is swept."""
        self.build()
        self.put("1702", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.put("1750", "TICKET_CREATED", T0, 0, active_sprint=True)
        self.put("1750", "HOLD_SET", T0, 0, reason="x")
        self.gw.con.execute("UPDATE ticket_state SET state = '[]' WHERE ticket = '1750'")
        self.gw.con.commit()

        def fails(ticket, name):
            raise RuntimeError("gh down")
        self.measure = fails
        out = self.run_sweep(26, write=False)
        self.assertEqual([(e["event"]["kind"], e["result"]) for e in out if e["ticket"] == "1750"], [("SWEEP_NOT_CHECKED", "not checked")])
        self.assertEqual({e["ticket"] for e in out}, {"1702", "1750", "1800"})
        self.assertEqual({e.get("result") for e in out if e["ticket"] == "1800" and e["event"].get("verify") == "movement"}, {"not checked"})
        for e in out:
            self.assertEqual(self.dume.problems(e, numbered=False), [], e)

    def test_an_action_whose_tick_alone_was_written_is_handed_over_again(self):
        """Review finding 4: the tick is not the mark of the whole rung."""
        self.build()
        self.run_sweep(0)
        out = self.run_sweep(2, write=False)
        self.assertEqual(self.kinds(out), ["HOURLY_TICK", "BUILD_PROGRESS_MEASURED", "BUILD_REASSIGNED"])
        self.dume.queue_out(self.path, out[0], self.now)                 # Dum-E took the tick and then died
        self.gw.replay()
        self.now = T0 + 2 * H + 600
        again = self.sweep.sweep(self.path, self.now, measure=self.measure)
        self.assertEqual(again, out[1:])                                 # the same envelopes, to the second: an id never comes with other content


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

class N8QaAndMergeRungs(Case):
    def qa(self, checks):
        self.build()
        self.put("1800", "BUILD_EXIT_CHECKED", T0, 3, checks=checks)

    def test_qa_hour_4_a_blocking_check_with_no_result_goes_to_jarvis_and_wanda_with_each_line(self):
        checks = {"test-honesty": {"result": "pass", "blocking": True}, "ci": {"result": "not checked", "blocking": True}, "mac": {"result": None, "blocking": False}}      # "not checked" is no result (review finding 2)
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
        self.assertEqual(esc["gathered"], {"ci": "not checked", "mac": "not run", "test-honesty": "pass"})    # a Mac shard with no result is "not run" and never blocks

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
        self.assertEqual(set(self.kinds(self.run_sweep(1), "1801")), {"HOURLY_TICK"})

    def test_merged_and_passing_inside_a_cut_but_not_released_goes_to_jarvis_and_wanda_once(self):
        self.build()
        self.put("1800", "MERGED", T0, 5, done_check="pass")
        self.run_sweep(0)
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
