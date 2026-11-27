"""P5 wiring: the Build checks run from the command line and reach Dum-E through the outbox. One test per done box of docs/p5-wire/done.json.
The repo, the ledger and every fact file are made here (fixtures): nothing reads GitHub."""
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
T0 = 1795000000
H, DAY = 3600, 86400
NAMED = ["tests/test_a.py::test_one", "tests/test_a.py::test_two"]


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Wired(unittest.TestCase):
    def setUp(self):
        from bifrost import build, dume, sweep
        self.build, self.dume, self.sweep = build, dume, sweep
        self.dir = tempfile.TemporaryDirectory(prefix="p5w-")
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
        self.now, self.seq = T0, 0
        self.gw = dume.Gateway(self.path, now=lambda: self.now)
        self.addCleanup(self.gw.close)
        self.put("TICKET_CREATED", T0 - 10, 0)

    def at(self, *parts):
        return os.path.join(self.dir.name, *parts)

    def put(self, kind, ts, stage, **body):
        self.seq += 1
        self.now = max(self.now, ts)
        got = self.gw.append({"ticket": "1712", "seq": self.seq, "source": "engine", "source_id": "1712-%d" % self.seq, "event": dict(body, kind=kind), "stage": stage,
                              "actor": "dume-bot", "role": "Engine", "ts": ts})
        self.assertEqual(got["status"], "accepted", got)

    def file(self, name, content):
        Path(self.at(name)).parent.mkdir(parents=True, exist_ok=True)
        Path(self.at(name)).write_text(json.dumps(content), encoding="utf-8")
        return self.at(name)

    def call(self, main, *args):
        """Run a command's main. -> (exit code, the envelopes it printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main([str(a) for a in args])
        return code, [json.loads(line) for line in out.getvalue().splitlines() if line.startswith("{")]

    def waiting(self):
        con = sqlite3.connect(self.path)
        try:
            return con.execute("SELECT count(*) FROM outbox").fetchone()[0]
        finally:
            con.close()

    def take_in(self, ts):
        """Dum-E takes in what waits in the outbox. -> the ticket's events, oldest first, as (kind, body)."""
        self.now = max(self.now, ts)
        self.gw.replay()
        return [(k, json.loads(b)) for k, b in self.gw.con.execute("SELECT kind, body FROM event_log WHERE ticket = '1712' ORDER BY id")]

    def sweep_at(self, hours, *more):
        ts = T0 + hours * H
        code, out = self.call(self.sweep.main, self.path, "--now", ts, "--repo", self.repo, "--bundles", self.at("bundles"), "--tests", self.tests, *more)
        self.assertEqual(code, 0, out)
        return out, self.take_in(ts)

    def test_sweep_command_measures_by_script(self):
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        self.tests = self.file("tests.json", {"1712": 0})
        printed, events = self.sweep_at(0)
        self.assertEqual(self.waiting(), 0)                                                      # without --queue it prints and writes nothing
        self.assertNotIn("BUILD_PROGRESS_MEASURED", [k for k, _ in events])
        got = [e for e in printed if e["event"]["kind"] == "BUILD_PROGRESS_MEASURED"]
        self.assertEqual(len(got), 1, printed)
        self.assertNotEqual(got[0].get("result"), "not checked", got[0])
        self.assertEqual({k: got[0]["event"]["measures"][k] for k in ("branch_exists", "tests_passing", "head")}, {"branch_exists": True, "tests_passing": 0, "head": self.base})
        _, events = self.sweep_at(0, "--queue")
        self.assertEqual([b["measures"]["head"] for k, b in events if k == "BUILD_PROGRESS_MEASURED"], [self.base])     # through the outbox, in the ledger

    def test_sweep_command_stops_with_the_bundle(self):
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        self.tests = self.file("tests.json", {"1712": 0})
        for hours in (0, 2, 4):
            _, events = self.sweep_at(hours, "--queue")
        stops = [b for k, b in events if k == "BUILD_STOPPED"]
        self.assertEqual(len(stops), 1, [k for k, _ in events])
        self.assertEqual((stops[0]["stop"], stops[0]["branch"], stops[0]["head"], stops[0]["delete_branch"]), ("first", "row-1712", self.base, True))
        self.assertTrue(os.path.isfile(stops[0]["bundle"]), stops[0])

    def entry_facts(self, **ticket):
        t = dict({"id": "1712", "priority": "P1", "release": "1.4", "depends_on": ["1700"], "files": ["src/a.py"], "ready_since": T0 - DAY, "hash": "v1a2b3c4d",
                  "ready_hash": "v1a2b3c4d", "owners": ["Cap"]}, **ticket)
        return {"now": T0, "main_sha": self.base, "ticket": t, "queue": [{"id": "1712", "priority": "P1", "release": "1.4"}], "merged": ["1700"],
                "in_flight": [{"ticket": "1650", "files": ["src/b.py"]}], "main_changed": ["src/z.py"], "lint": None}

    def test_entry_command_orders_the_branch(self):
        self.put("READY_PASSED", T0 - 5, 1)
        code, _ = self.call(self.build.main, self.path, "entry", self.file("two.json", self.entry_facts(owners=["Cap", "Banner"])), "--now", T0, "--queue")
        events = self.take_in(T0)
        self.assertEqual(code, 1)                                                                # refused: something to tell
        self.assertEqual([(b["result"], [x["check"] for x in b["failing"]]) for k, b in events if k == "BUILD_ENTRY_CHECKED"], [("fail", ["one_owner"])])
        self.assertNotIn("BRANCH_ORDERED", [k for k, _ in events])
        code, _ = self.call(self.build.main, self.path, "entry", self.file("one.json", self.entry_facts()), "--now", T0 + 60, "--queue")
        events = self.take_in(T0 + 60)
        self.assertEqual(code, 0)
        self.assertEqual([(b["branch"], b["base"]) for k, b in events if k == "BRANCH_ORDERED"], [("row-1712", self.base)])

    def test_exit_command_reads_the_pre_ci_record(self):
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        head, old = "a" * 40, "b" * 40
        facts = self.file("exit.json", {"ticket": "1712", "head": head, "base_sha": self.base, "ready_for_qa": {"head": head, "pr": 2500, "ticket": "1712"},
                                        "named_tests": NAMED, "tests_in_change": NAMED, "base_run": {"sha": self.base, "results": {t: "fail" for t in NAMED}},
                                        "scan": {"head": head, "result": "clean"}})
        self.file("pre-ci/%s.json" % old, {"head": old, "result": "pass"})                     # green, on an older head
        for n in (1, 2, 3):
            code, _ = self.call(self.build.main, self.path, "exit", facts, "--pre-ci", self.at("pre-ci"), "--now", T0 + n * 60, "--queue")
            self.assertEqual(code, 1)
            events = self.take_in(T0 + n * 60)
            self.assertEqual([k for k, _ in events].count("BUILD_ROUND_LIMIT_HIT"), 1 if n == 3 else 0, n)     # the third failed round, not before
        self.assertEqual([[x["check"] for x in b["failing"]] for k, b in events if k == "BUILD_EXIT_CHECKED"], [["pre_ci_green"]] * 3)
        self.file("pre-ci/%s.json" % head, {"head": head, "result": "pass"})
        code, printed = self.call(self.build.main, self.path, "exit", facts, "--pre-ci", self.at("pre-ci"), "--now", T0 + 600, "--queue")
        self.assertEqual((code, [e["event"]["result"] for e in printed]), (0, ["pass"]))


    def rejected(self):
        return self.gw.con.execute("SELECT count(*) FROM rejected").fetchone()[0]

    def test_an_answer_the_queue_refuses_is_not_a_pass(self):
        """Review finding 1: a second entry check of the same second with other facts has the same id; the outbox refuses it, and then no branch is ordered."""
        self.put("READY_PASSED", T0 - 5, 1)
        self.call(self.build.main, self.path, "entry", self.file("two.json", self.entry_facts(owners=["Cap", "Banner"])), "--now", T0, "--queue")
        code, _ = self.call(self.build.main, self.path, "entry", self.file("one.json", self.entry_facts()), "--now", T0, "--queue")
        self.assertEqual(code, 2)                                                                # not queued: it did not run to the end
        self.assertNotIn("BRANCH_ORDERED", [k for k, _ in self.take_in(T0)])

    def test_the_round_limit_counts_what_waits_in_the_outbox_and_is_said_once(self):
        """Review findings 2 and 3: five refused exits with no replay between them: the limit at the third, one escalation, nothing in the refused list."""
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        head = "a" * 40
        facts = self.file("exit.json", {"ticket": "1712", "head": head, "base_sha": self.base, "ready_for_qa": {"head": head, "pr": 2500, "ticket": "1712"},
                                        "named_tests": NAMED, "tests_in_change": NAMED, "base_run": {"sha": self.base, "results": {t: "fail" for t in NAMED}},
                                        "scan": {"head": head, "result": "clean"}})
        said = []
        for n in range(1, 6):
            code, printed = self.call(self.build.main, self.path, "exit", facts, "--pre-ci", self.at("pre-ci"), "--now", T0 + n * 60, "--queue")
            self.assertEqual(code, 1, n)
            said.append([e["event"]["kind"] for e in printed].count("BUILD_ROUND_LIMIT_HIT"))
        self.assertEqual(said, [0, 0, 1, 0, 0])
        self.assertEqual([k for k, _ in self.take_in(T0 + 600)].count("BUILD_ROUND_LIMIT_HIT"), 1)
        self.assertEqual(self.rejected(), 0)

    def test_what_cannot_be_read_exits_2_and_queues_nothing(self):
        """Review findings 5 and 6: an option with no value does not take the next option as its value; facts of the wrong shape are not a refusal."""
        self.put("BRANCH_CREATED", T0, 2, branch="row-1712", base=self.base)
        head = "a" * 40
        good = {"ticket": "1712", "head": head, "named_tests": NAMED}
        runs = [(self.build.main, self.path, "exit", self.file("e.json", good), "--pre-ci", "--queue"),
                (self.build.main, self.path, "exit", self.file("e.json", good), "--now", T0, "--now", T0 + 1, "--queue"),
                (self.build.main, self.path, "exit", self.file("list.json", dict(good, ticket=["1712"])), "--queue"),
                (self.build.main, self.path, "entry", self.file("q.json", dict(self.entry_facts(), queue=[1])), "--now", T0, "--queue"),
                (self.sweep.main, self.path, "--now", T0, "--repo", self.repo, "--bundles", "--queue")]
        for run in runs:
            self.assertEqual(self.call(*run)[0], 2, run[2:])
        self.assertEqual(self.waiting(), 0)


if __name__ == "__main__":
    unittest.main()
