"""P5 (plan, "P5 Build: entry, progress, exit"): the six entry checks, the five measures taken by script from the branch, the stop with its bundle, and the exit
check. One test per done box, plus the paths the engine depends on. Every fact comes from a fixture: a scratch git repository and a scratch ledger."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
T0 = 1795000000
H, DAY = 3600, 86400
HEAD, OLD, BASE = "a" * 40, "b" * 40, "c" * 40


def entry_facts(**change):
    """A pickup where all six checks pass; a test changes one fact."""
    f = {"now": T0,
         "ticket": {"id": "1712", "priority": "P1", "release": "1.4", "depends_on": ["1700"], "files": ["src/a.py"], "ready_since": T0 - DAY,
                    "hash": "v1a2b3c4d", "ready_hash": "v1a2b3c4d", "owners": ["Cap"]},
         "queue": [{"id": "1712", "priority": "P1", "release": "1.4"}, {"id": "1713", "priority": "P2", "release": "1.4"}],
         "merged": ["1700"], "in_flight": [{"ticket": "1650", "files": ["src/b.py"]}], "main_changed": ["src/z.py"], "lint": None}
    for key, value in change.items():
        if key in f["ticket"]:
            f["ticket"][key] = value
        else:
            f[key] = value
    return f


def exit_facts(**change):
    """A done signal where all five exit checks pass; a test changes one fact."""
    named = ["tests/test_a.py::test_one", "tests/test_a.py::test_two"]
    f = {"ticket": "1712", "head": HEAD, "base_sha": BASE, "ready_for_qa": {"head": HEAD, "pr": 2500, "ticket": "1712"}, "named_tests": named,
         "tests_in_change": list(named), "base_run": {"sha": BASE, "results": {t: "fail" for t in named}}, "pre_ci": {"head": HEAD, "result": "pass"},
         "scan": {"head": HEAD, "result": "clean"}}
    f.update(change)
    return f


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def engine_event(body):
    return dict({k: v for k, v in body.items() if k != "kind"}, type=body["kind"])


class Entry(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def test_entry_all_six_pass_and_the_branch_is_ordered_from_main(self):
        got = self.build.entry_check(entry_facts())
        self.assertEqual((got["result"], got["reason"], got["failing"]), ("pass", None, []))
        envs = self.build.entry_envelopes("1712", got, main_sha=BASE, ts=T0)
        self.assertEqual([(e["event"]["kind"], e["event"].get("result")) for e in envs], [("BUILD_ENTRY_CHECKED", "pass"), ("BRANCH_ORDERED", None)])
        self.assertEqual((envs[1]["event"]["branch"], envs[1]["event"]["base"]), ("row-1712", BASE))

    def test_entry_each_check_fails_alone(self):
        cases = {"queue_order": (dict(queue=[{"id": "1713", "priority": "P0", "release": "1.4"}, {"id": "1712", "priority": "P1", "release": "1.4"}]), "blocked"),
                 "dependencies": (dict(merged=[]), "blocked"),
                 "file_clash": (dict(in_flight=[{"ticket": "1650", "files": ["src/a.py"]}]), "clash"),
                 "freshness": (dict(ready_since=T0 - 8 * DAY, lint=False), "stale"),
                 "one_owner": (dict(owners=["Cap", "Banner"]), "blocked"),
                 "hash_match": (dict(hash="v9z9z9z9z"), "stale")}
        self.assertEqual(tuple(cases), self.build.ENTRY)
        for check, (change, reason) in cases.items():
            with self.subTest(check):
                got = self.build.entry_check(entry_facts(**change))
                self.assertEqual((got["result"], got["reason"], [x["check"] for x in got["failing"]]), ("fail", reason, [check]))
                self.assertEqual([e["event"]["kind"] for e in self.build.entry_envelopes("1712", got, main_sha=BASE, ts=T0)], ["BUILD_ENTRY_CHECKED"])      # no branch

    def test_entry_freshness_runs_the_lint_again_and_a_fact_not_gathered_is_not_checked(self):
        for change in (dict(ready_since=T0 - 8 * DAY, lint=True), dict(main_changed=["src/a.py"], lint=True)):
            self.assertEqual(self.build.entry_check(entry_facts(**change))["result"], "pass", change)
        got = self.build.entry_check(entry_facts(main_changed=["src/a.py"], lint=None))          # the lint was due and did not run
        self.assertEqual((got["result"], got["reason"], got["failing"][0]["check"]), ("fail", "blocked", "freshness"))
        self.assertIn("not checked", got["failing"][0]["why"])
        got = self.build.entry_check(entry_facts(in_flight=None))                               # the open PR diffs could not be read
        self.assertEqual((got["result"], got["reason"], got["failing"][0]["check"]), ("fail", "blocked", "file_clash"))
        self.assertIn("not checked", got["failing"][0]["why"])


class Progress(unittest.TestCase):
    def setUp(self):
        from bifrost import build, dume, sweep
        self.build, self.dume, self.sweep = build, dume, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p5-")
        self.addCleanup(self.dir.cleanup)
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "branch", "row-1712")
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now, self.seq = T0, 0
        self.gw = dume.Gateway(self.path, now=lambda: self.now)
        self.addCleanup(self.gw.close)
        self.put("TICKET_CREATED", T0 - 10, 0)
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)

    def put(self, kind, ts, stage, **body):
        self.seq += 1
        self.now = max(self.now, ts)
        got = self.gw.append({"ticket": "1712", "seq": self.seq, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "stage": stage,
                              "actor": "dume-bot", "role": "Engine", "ts": ts})
        self.assertEqual(got["status"], "accepted", got)

    def run_sweep(self, hours):
        """One sweep at that hour, then Dum-E carries out what it says and writes it."""
        self.now = T0 + hours * H
        measure = self.build.progress_measure(self.repo, self.path, tests_passing=lambda ticket: 0)
        out = [self.build.carry_out(e, self.repo, os.path.join(self.dir.name, "bundles")) for e in self.sweep.sweep(self.path, self.now, measure=measure)]
        for e in out:
            self.assertEqual(self.dume.queue_out(self.path, e, self.now), "queued", e)
        self.gw.replay()
        return out

    def test_measures_are_the_five_taken_from_the_branch(self):
        got = self.build.measures(self.repo, "row-1712", self.base, tests_passing=3)
        self.assertEqual(got, {"branch_exists": True, "tests_passing": 3, "commits": 0, "lines_changed": 0, "last_commit_ts": T0, "head": self.base})
        git(self.repo, "checkout", "-q", "row-1712")
        Path(self.repo, "a.txt").write_text("one\ntwo\nthree\n")
        git(self.repo, "commit", "-q", "-am", "work")
        got = self.build.measures(self.repo, "row-1712", self.base, tests_passing=4, last_head=self.base)
        self.assertEqual((got["commits"], got["lines_changed"], got["tests_passing"]), (1, 2, 4))
        self.assertEqual(self.build.measures(self.repo, "row-9999", self.base, tests_passing=0)["branch_exists"], False)

    def test_no_movement_at_2_reassigns_and_again_at_4_stops_with_the_bundle_file_present(self):
        self.run_sweep(0)
        self.assertIn("BUILD_REASSIGNED", [e["event"]["kind"] for e in self.run_sweep(2)])
        out = self.run_sweep(4)
        stop = [e for e in out if e["event"]["kind"] == "BUILD_STOPPED"]
        self.assertEqual(len(stop), 1, [e["event"]["kind"] for e in out])
        body = stop[0]["event"]
        self.assertEqual((body["stop"], body["branch"], body["head"], body["delete_branch"]), ("first", "row-1712", self.base, True))
        self.assertTrue(os.path.isfile(body["bundle"]), body)
        self.assertIn("row-1712", subprocess.run(["git", "bundle", "list-heads", body["bundle"]], capture_output=True, text=True, cwd=self.repo, check=True).stdout)
        from bifrost import decider
        state = {"state": "2", "work": "active", "done_check_failed": False}
        self.assertEqual(decider.decide(state, engine_event(body))["state"]["state"], "1")       # the engine takes it: back to Ready for Build

    def test_second_stop_of_a_ticket_and_the_8_hour_stop_are_named(self):
        self.put("BUILD_STOPPED", T0 - 5, 2, stop="first")                                        # an earlier build of this ticket was stopped
        self.run_sweep(0)
        self.run_sweep(2)
        self.assertEqual([e["event"]["stop"] for e in self.run_sweep(4) if e["event"]["kind"] == "BUILD_STOPPED"], ["second"])
        rules = self.sweep.load()
        hard = [r for r in rules["rungs"] if r["stage"] == 2 and r["act"] == "hard_stop"]
        self.assertEqual([r["action"]["fail"]["stop"] for r in hard], ["hard_8h"])


class Exit(unittest.TestCase):
    def setUp(self):
        from bifrost import build
        self.build = build

    def failing(self, **change):
        got = self.build.exit_check(exit_facts(**change))
        return got["result"], [x["check"] for x in got["failing"]]

    def test_exit_passes_on_the_exact_head_and_gives_the_event(self):
        got = self.build.exit_check(exit_facts())
        self.assertEqual((got["result"], got["failing"]), ("pass", []))
        env = self.build.exit_envelope("1712", got, head=HEAD, ts=T0)
        self.assertEqual((env["event"]["kind"], env["event"]["result"], env["head"]), ("BUILD_EXIT_CHECKED", "pass", HEAD))

    def test_exit_refuses_named_tests_that_pass_on_base(self):
        named = exit_facts()["named_tests"]
        self.assertEqual(self.failing(base_run={"sha": BASE, "results": {named[0]: "fail", named[1]: "pass"}}), ("fail", ["tests_first"]))
        self.assertEqual(self.failing(base_run={"sha": OLD, "results": {t: "fail" for t in named}}), ("fail", ["tests_first"]))      # proved on another base
        self.assertEqual(self.failing(tests_in_change=named[:1]), ("fail", ["named_tests_in_change"]))

    def test_exit_refuses_no_green_pre_ci_record_and_one_on_an_older_sha(self):
        self.assertEqual(self.failing(pre_ci=None), ("fail", ["pre_ci_green"]))
        self.assertEqual(self.failing(pre_ci={"head": OLD, "result": "pass"}), ("fail", ["pre_ci_green"]))
        self.assertEqual(self.failing(pre_ci={"head": HEAD, "result": "fail"}), ("fail", ["pre_ci_green"]))
        with tempfile.TemporaryDirectory() as d:                                                 # the record as pre-CI writes it: <head>.json
            Path(d, OLD + ".json").write_text(json.dumps({"head": OLD, "result": "pass"}))
            self.assertIsNone(self.build.pre_ci_record(d, HEAD))
            self.assertEqual(self.build.pre_ci_record(d, OLD)["result"], "pass")

    def test_exit_refuses_without_the_done_signal_on_this_head_or_a_clean_scan(self):
        self.assertEqual(self.failing(ready_for_qa=None), ("fail", ["done_signal"]))
        self.assertEqual(self.failing(ready_for_qa={"head": OLD, "pr": 2500, "ticket": "1712"}), ("fail", ["done_signal"]))
        self.assertEqual(self.failing(scan={"head": HEAD, "result": "2 findings"}), ("fail", ["scan_clean"]))

    def test_third_failed_round_hits_the_limit(self):
        rounds = [{"kind": "BUILD_EXIT_CHECKED", "result": "fail"}, {"kind": "PRE_CI_RECORDED", "result": "fail"}]
        self.assertIsNone(self.build.round_limit("1712", rounds, ts=T0))
        env = self.build.round_limit("1712", rounds + [{"kind": "BUILD_EXIT_CHECKED", "result": "fail"}, {"kind": "BUILD_EXIT_CHECKED", "result": "pass"}], ts=T0)
        self.assertEqual((env["event"]["kind"], env["event"]["rounds"], env["event"]["to"]), ("BUILD_ROUND_LIMIT_HIT", 3, ["Jarvis", "Wanda"]))


if __name__ == "__main__":
    unittest.main()
