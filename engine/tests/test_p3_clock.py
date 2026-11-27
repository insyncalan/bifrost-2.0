"""P3 clock: one command a clock starts every hour (bifrost/tick.py): what waits is taken in, the Build checks that have facts are run, the sweep is run with
its measures, its envelopes are taken in, and after 04:00 Dubai the retro feed of the day is written. One test per done box of docs/p3-clock/done.json.
The repo, the ledger and the facts are made here; nothing reads GitHub and no clock is installed."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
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
        gw = dume.Gateway(self.path, now=lambda: T0)
        for seq, (kind, ts, stage, body) in enumerate((("TICKET_CREATED", T0 - 10, 0, {}), ("BRANCH_CREATED", T0, 2, {"branch": "row-1712", "base": self.base})), 1):
            got = gw.append({"ticket": "1712", "seq": seq, "source": "engine", "source_id": "1712-%d" % seq, "event": dict(body, kind=kind), "stage": stage,
                             "actor": "dume-bot", "role": "Engine", "ts": ts})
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

    def events(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [(k, json.loads(b)) for k, b in con.execute("SELECT kind, body FROM event_log WHERE ticket = '1712' ORDER BY id")]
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
        gw = self.dume.Gateway(self.path, now=lambda: T0 + 600)
        got = gw.append({"ticket": "1712", "seq": 3, "source": "sweep", "source_id": "1712:x:ESCALATED", "event": {"kind": "ESCALATED", "to": ["Wanda"], "why": "test"},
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


if __name__ == "__main__":
    unittest.main()
