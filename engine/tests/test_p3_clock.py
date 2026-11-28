"""P3 clock: one command a clock starts every hour (bifrost/tick.py): what waits is taken in, the Build checks that have facts are run, the sweep is run with
its measures, its envelopes are taken in, and after 04:00 Dubai the retro feed of the day is written. One test per done box of docs/p3-clock/done.json.
The repo, the ledger and the facts are made here; nothing reads GitHub and no clock is installed."""
import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
from tests import _tick_seed  # noqa: E402
T0 = 1795000000                                                       # 15:06 Dubai
H, DAY = 3600, 86400
NAMED = ["tests/test_a.py::test_one", "tests/test_a.py::test_two"]


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Clock(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, sweep, tick
        self.dume, self.sweep, self.tick = dume, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p3c-")
        self.addCleanup(self.dir.cleanup)
        self.repo = self.at("repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "branch", "row-1712")
        self.path = self.at("ledger.db")
        gw = _tick_seed.gateway(self.path, lambda: T0)
        got = gw.append({"ticket": "1712", "seq": 1, "source": "engine", "source_id": "1712-1", "event": {"kind": "TICKET_CREATED"}, "actor": "dume-bot", "role": "Engine", "ts": T0 - 10})
        self.assertEqual(got["status"], "accepted", got)
        _tick_seed.to_stage_2(gw, "1712", T0 - 9)                                                  # READY_CHECK_PASSED, BUILD_ENTRY_CHECKED: stage 2 by the engine's own moves
        got = gw.append({"ticket": "1712", "seq": gw.last_seq("1712") + 1, "source": "engine", "source_id": "1712-4", "event": {"kind": "BRANCH_CREATED", "branch": "row-1712", "base": self.base},
                         "actor": "dume-bot", "role": "Engine", "ts": T0})
        self.assertEqual(got["status"], "accepted", got)
        gw.close()
        self.file("tests.json", {"1712": 0})

    def at(self, *parts):
        return os.path.join(self.dir.name, *parts)

    def file(self, name, content):
        Path(self.at(name)).parent.mkdir(parents=True, exist_ok=True)
        Path(self.at(name)).write_text(json.dumps(content), encoding="utf-8")
        return self.at(name)

    def run_tick(self, ts, repo=None):
        """One tick at `ts`. -> (exit code, the summary it printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = self.tick.main([self.path, "--now", str(ts), "--repo", repo or self.repo, "--bundles", self.at("bundles"), "--tests", self.at("tests.json"),
                                   "--facts", self.at("facts"), "--pre-ci", self.at("pre-ci"), "--feeds", self.at("feeds")])
        lines = [line for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1, lines)                                                   # one line a tick, whatever the steps printed
        return code, json.loads(lines[0])

    def events(self, ticket="1712"):
        con = self.sweep.open_read_only(self.path)
        try:
            return [(k, json.loads(b)) for k, b in con.execute("SELECT kind, body FROM event_log WHERE ticket = ? ORDER BY id", (ticket,))]
        finally:
            con.close()

    def test_one_tick_sweeps_and_the_ledger_has_the_measure(self):
        code, said = self.run_tick(T0)
        self.assertEqual(code, 0, said)
        measured = [b["measures"] for k, b in self.events() if k == "BUILD_PROGRESS_MEASURED"]
        self.assertEqual([(m["branch_exists"], m["tests_passing"], m["head"]) for m in measured], [(True, 0, self.base)])
        self.assertEqual([s["step"] for s in said["steps"]], ["take in", "build", "sweep", "take in", "retro feed"])

    def test_ticks_with_no_movement_stop_the_build_with_its_bundle(self):
        for hours in (0, 2, 4):
            self.run_tick(T0 + hours * H)
        stops = [b for k, b in self.events() if k == "BUILD_STOPPED"]
        self.assertEqual([(b["stop"], b["branch"], b["delete_branch"]) for b in stops], [("first", "row-1712", True)])
        self.assertTrue(os.path.isfile(stops[0]["bundle"]), stops[0])

    def test_a_facts_file_is_checked_once_and_put_away(self):
        head = "a" * 40
        self.file("facts/exit/1712.json", {"ticket": "1712", "head": head, "base_sha": self.base, "ready_for_qa": {"head": head, "pr": 2500, "ticket": "1712"},
                                           "named_tests": NAMED, "tests_in_change": NAMED, "base_run": {"sha": self.base, "results": {t: "fail" for t in NAMED}},
                                           "scan": {"head": head, "result": "clean"}})
        self.file("pre-ci/%s.json" % head, {"head": head, "result": "pass"})
        code, said = self.run_tick(T0)
        self.assertEqual(code, 0, said)
        self.run_tick(T0 + 60)
        self.assertEqual([b["result"] for k, b in self.events() if k == "BUILD_EXIT_CHECKED"], ["pass"])      # once, not at every tick
        self.assertEqual(os.listdir(self.at("facts", "exit")), [])
        self.assertEqual(len(os.listdir(self.at("facts", "done"))), 1)

    def test_after_0400_dubai_the_retro_feed_of_the_day_is_written_once(self):
        cut = self.sweep.feed_cut(T0)                                                            # the 04:00 Dubai that closes the day T0 is in
        gw = _tick_seed.gateway(self.path, lambda: T0 + 600)
        got = gw.append({"ticket": "1712", "seq": gw.last_seq("1712") + 1, "source": "sweep", "source_id": "1712:x:ESCALATED", "event": {"kind": "ESCALATED", "to": ["Wanda"], "why": "test"},
                         "stage": 2, "actor": "sweep", "role": "Sweep", "ts": T0 + 300})
        gw.close()
        self.assertEqual(got["status"], "accepted", got)
        self.run_tick(cut - 60)
        before = set(os.listdir(self.at("feeds")))                                               # before the cut: the feed of the day before, not of this day
        _, said = self.run_tick(cut + 60)
        names = sorted(set(os.listdir(self.at("feeds"))) - before)
        self.assertEqual(len(names), 1, names)
        lines = Path(self.at("feeds", names[0])).read_text().splitlines()
        self.assertIn("1712:x:ESCALATED", "".join(lines))
        Path(self.at("feeds", names[0])).write_text("kept\n")
        self.run_tick(cut + H)
        self.assertEqual(Path(self.at("feeds", names[0])).read_text(), "kept\n")                 # written once: a later tick of the day leaves the file alone

    def test_a_step_that_cannot_run_is_said_and_the_others_still_run(self):
        env = {"ticket": "1712", "source": "engine", "source_id": "1712-hold", "event": {"kind": "HOLD_SET", "reason": "waiting"}, "actor": "dume-bot", "role": "Engine", "ts": T0}
        self.assertEqual(self.dume.queue_out(self.path, env, T0), "queued")
        code, said = self.run_tick(T0, repo=self.at("no-such-clone"))
        self.assertEqual(code, 2, said)
        self.assertEqual({s["step"]: s["exit"] for s in said["steps"] if s["step"] == "sweep"}, {"sweep": 2})
        self.assertIn("HOLD_SET", [k for k, _ in self.events()])                                 # what waited was taken in all the same

    def exit_facts(self, name, head, ticket="1712"):
        self.file("facts/exit/%s.json" % name, {"ticket": ticket, "head": head, "base_sha": self.base, "ready_for_qa": {"head": head, "pr": 2500, "ticket": ticket},
                                                "named_tests": NAMED, "tests_in_change": NAMED, "base_run": {"sha": self.base, "results": {t: "fail" for t in NAMED}},
                                                "scan": {"head": head, "result": "clean"}})
        self.file("pre-ci/%s.json" % head, {"head": head, "result": "pass"})

    def test_a_file_no_step_can_read_does_not_stop_the_clock(self):
        """Own review 1: a facts file of 100000 "[" raised past every step: no summary line, and the same again at every later tick."""
        Path(self.at("facts", "exit")).mkdir(parents=True)
        Path(self.at("facts", "exit", "bad.json")).write_text("[" * 100000)
        code, said = self.run_tick(T0)
        self.assertEqual((code, {s["step"]: s["exit"] for s in said["steps"]}["build"]), (2, 2), said)
        self.assertIn("BUILD_PROGRESS_MEASURED", [k for k, _ in self.events()])                  # the sweep and the take-in after it ran all the same

    def test_no_feed_is_written_by_a_tick_that_could_not_take_in(self):
        """Own review 2: the feed was written empty by a tick whose take-in failed, and never written again."""
        from unittest import mock
        cut = self.sweep.feed_cut(T0)
        self.run_tick(cut - 60)
        before = set(os.listdir(self.at("feeds")))
        with mock.patch.object(self.tick, "take_in", side_effect=sqlite3.OperationalError("database is locked")):
            code, said = self.run_tick(cut + 60)
        self.assertEqual((code, [s for s in said["steps"] if s["step"] == "retro feed"][0]["exit"]), (2, 2), said)
        self.assertEqual(set(os.listdir(self.at("feeds"))), before)
        self.run_tick(cut + H)
        self.assertEqual(len(set(os.listdir(self.at("feeds"))) - before), 1)                     # the next tick that takes in writes it

    def test_a_checked_file_that_cannot_be_put_away_keeps_the_counts_and_the_other_files(self):
        """Own review 4: one failed move dropped the step's counts and left the files after it unchecked."""
        gw = _tick_seed.gateway(self.path, lambda: T0)                                           # a second ticket at stage 2 by the engine's own moves: one build exit per ticket
        got = gw.append({"ticket": "1713", "seq": 1, "source": "engine", "source_id": "1713-1", "event": {"kind": "TICKET_CREATED"}, "actor": "dume-bot", "role": "Engine", "ts": T0 - 10})
        self.assertEqual(got["status"], "accepted", got)
        _tick_seed.to_stage_2(gw, "1713", T0 - 9)
        gw.close()
        self.exit_facts("a", "a" * 40)
        self.exit_facts("b", "b" * 40, ticket="1713")
        Path(self.at("facts", "done")).write_text("in the way")
        code, said = self.run_tick(T0)
        step = [s for s in said["steps"] if s["step"] == "build"][0]
        self.assertEqual((code, step["exit"], step["passed"]), (2, 2, 2), said)
        self.assertEqual([b["result"] for k, b in self.events() + self.events("1713") if k == "BUILD_EXIT_CHECKED"], ["pass", "pass"])       # both checked, both in the ledger

    def test_a_time_no_clock_can_show_is_refused_before_anything_is_written(self):
        """Own review 5: --now 10**18 ran every step, wrote the ledger with that time, then raised with no summary line."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = self.tick.main([self.path, "--now", str(10 ** 18), "--repo", self.repo, "--bundles", self.at("bundles")])
        self.assertEqual((code, out.getvalue()), (2, ""))
        self.assertEqual([k for k, _ in self.events()], ["TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BRANCH_CREATED"])      # the seed alone

    def test_now_10_to_the_11_minus_1_is_a_time_a_clock_can_show_and_10_to_the_11_is_not(self):
        def tick(now):
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = self.tick.main([self.path, "--now", str(now), "--repo", self.repo, "--bundles", self.at("bundles")])
            return code, err.getvalue()
        code, err = tick(10 ** 11)
        self.assertEqual(code, 2)
        self.assertEqual(err.strip(), f"ValueError: --now {10 ** 11} is not a time a clock can show")
        self.assertEqual([k for k, _ in self.events()], ["TICKET_CREATED", "READY_CHECK_PASSED", "BUILD_ENTRY_CHECKED", "BRANCH_CREATED"])      # nothing was run
        code, err = tick(10 ** 11 - 1)
        self.assertNotIn("a clock can show", err)
        self.assertEqual(code, 0, err)                                                           # the steps ran


if __name__ == "__main__":
    unittest.main()
