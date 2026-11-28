"""P6 checks: the collector's CI lines become QA result lines, and the checks a QA entry started become work orders (python3 -m bifrost.qa results|starts,
and in the hourly tick). One test per done box of docs/p6-checks/done.json. The repo, the ledger and the GitHub facts are made here; nothing reads GitHub."""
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
from tests import _tick_seed  # noqa: E402
T0 = 1795000000                                                       # 27-11... the facts below finish before it
BLOCKING = ("test_honesty", "scope", "ci", "read", "by_eye")


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Checks(unittest.TestCase):
    def setUp(self):
        from bifrost import collector, dume, qa, sweep, tick
        self.collector, self.dume, self.qa, self.sweep, self.tick = collector, dume, qa, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p6c-")
        self.addCleanup(self.dir.cleanup)
        self.repo = self.at("repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "-b", "row-1712")
        Path(self.repo, "page.html").write_text("<p>one</p>\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "page")
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.path, self.now = self.at("ledger.db"), T0
        self.put("TICKET_CREATED", source="engine")
        for kind, body in _tick_seed.TO_STAGE_3:                                  # QA: the engine's own moves, as the tick now decides with the real engine
            self.put(kind, source="engine", **body)
        self.entry_facts = {"ticket": "1712", "head": self.head, "base_sha": self.base, "declared": {"size": "S", "risk": "none"}}

    def at(self, *parts):
        return os.path.join(self.dir.name, *parts)

    def file(self, name, content):
        Path(self.at(name)).parent.mkdir(parents=True, exist_ok=True)
        Path(self.at(name)).write_text(json.dumps(content), encoding="utf-8")
        return self.at(name)

    def put(self, kind, source="collector", stage=None, **body):
        self.now += 1
        gw = _tick_seed.gateway(self.path, lambda: self.now)
        try:
            env = {"ticket": "1712", "seq": gw.last_seq("1712") + 1, "source": source, "source_id": "1712-%d" % self.now, "event": dict(body, kind=kind),
                   "actor": "dume-bot", "role": "Engine", "ts": self.now}
            if stage is not None:
                env["stage"] = stage
            got = gw.append(env)
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def github(self, *runs):
        """The collector's own lines for finished check runs: (run id, name, conclusion, finished 'HH:MM' on 18-11 UTC[, app])."""
        facts = []
        c = self.collector.Collector(facts.append)
        for run, name, conclusion, at, *app in runs:
            c.ingest({"event": "check_run", "delivery": "d%d" % run, "payload": {"action": "completed", "sender": {"login": "github-actions[bot]"}, "check_run": {
                "id": run, "name": name, "status": "completed", "conclusion": conclusion, "head_sha": self.head, "completed_at": "2026-11-18T%s:00Z" % at,
                "html_url": "https://example.invalid/runs/%d" % run, "app": {"slug": app[0] if app else "github-actions"},
                "check_suite": {"head_branch": "row-1712"}, "pull_requests": [{"number": 2500}]}}})
        return facts

    def run_qa(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = self.qa.main([self.path, *args, "--now", str(self.now + 1)])
        return code, [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]

    def take_in(self):
        gw = _tick_seed.gateway(self.path, lambda: self.now + 2)
        try:
            return gw.replay()
        finally:
            gw.close()

    def results(self):
        con = self.sweep.open_read_only(self.path)
        try:
            got = [json.loads(b) for (b,) in con.execute("SELECT body FROM event_log WHERE ticket = '1712' AND kind = 'QA_CHECK_RESULT' ORDER BY id")]
        finally:
            con.close()
        return [(b["check"], b["result"], b["run_id"], b["head"]) for b in got]

    def kinds(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [k for (k,) in con.execute("SELECT kind FROM event_log WHERE ticket = '1712' ORDER BY id")]
        finally:
            con.close()

    def waiting(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return con.execute("SELECT count(*) FROM outbox WHERE status = 'pending'").fetchone()[0]
        finally:
            con.close()

    def entered(self):
        self.assertEqual(self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue")[0], 0)
        self.take_in()

    def test_a_ci_line_of_the_collector_becomes_the_result_line_of_its_check(self):
        facts = self.github((8001, "Tests passed", "success", "10:00"), (8002, "macOS shard 1", "failure", "10:01"), (8003, "lint", "success", "10:02"),
                            (8004, "Tests passed", "success", "10:03", "mergify"))
        code, envs = self.run_qa("results", self.file("r.json", facts), "--queue")
        self.assertEqual((code, len(envs)), (0, 2), envs)                                        # a check no rule names and Mergify's own line are not QA results
        self.take_in()
        self.assertEqual(self.results(), [("ci", "pass", 8001, self.head), ("mac", "fail", 8002, self.head)])

    def test_the_same_lines_given_again_later_queue_nothing_more(self):
        facts = self.file("r.json", self.github((8001, "Tests passed", "success", "10:00")))
        self.assertEqual(self.run_qa("results", facts, "--queue")[0], 0)
        self.now += 600
        self.assertEqual((self.run_qa("results", facts, "--queue")[0], self.waiting()), (0, 1))  # while the first still waits
        self.take_in()
        self.now += 600
        self.assertEqual((self.run_qa("results", facts, "--queue")[0], self.waiting(), len(self.results())), (0, 0, 1))

    def test_a_late_line_of_an_older_run_does_not_undo_the_pass(self):
        """P6 done box 3 through the wiring: the verdict counts the newest run of the head, whatever order the lines came in."""
        self.entered()
        for check in ("test_honesty", "scope", "read", "by_eye"):
            self.put("QA_CHECK_RESULT", check=check, head=self.head, result="pass", run_id=1, finished_at=self.now)
        self.run_qa("results", self.file("new.json", self.github((8002, "Tests passed", "success", "10:30"))), "--queue")
        self.take_in()
        self.run_qa("results", self.file("old.json", self.github((8001, "Tests passed", "failure", "10:00"))), "--queue")      # arrives late
        self.take_in()
        code, envs = self.run_qa("verdict", self.file("v.json", {"ticket": "1712", "head": self.head}))
        self.assertEqual((code, [(e["event"]["kind"], e["event"]["checks"]["ci"]) for e in envs]), (0, [("QA_PASSED", 8002)]))

    def test_the_checks_an_entry_started_become_orders_once(self):
        self.entered()
        code, said = self.run_qa("starts", "--orders", self.at("orders"))
        self.assertEqual(code, 0, said)
        made = sorted(str(p.relative_to(self.at("orders"))) for p in Path(self.at("orders")).rglob("*.json"))
        name = "1712-%s.json" % self.head
        self.assertEqual(made, ["by_eye/" + name, "read/" + name, "scope/" + name, "test_honesty/" + name])      # CI and the Mac run are started by the push, not by an order
        order = json.loads(Path(self.at("orders", "read", name)).read_text())
        self.assertEqual((order["ticket"], order["head"], order["check"], order["blocking"]), ("1712", self.head, "read", True))
        os.makedirs(self.at("orders", "read", "taken"))
        os.replace(self.at("orders", "read", name), self.at("orders", "read", "taken", name))    # the reader took its order
        os.remove(self.at("orders", "scope", name))                                              # an order that got lost
        self.put("QA_CHECK_RESULT", check="scope", head=self.head, result="pass", run_id=1, finished_at=self.now)
        self.assertEqual(self.run_qa("starts", "--orders", self.at("orders")), (0, []))          # taken: not ordered again; has its result: not ordered again
        self.assertEqual(sorted(str(p.relative_to(self.at("orders"))) for p in Path(self.at("orders")).rglob("*.json")),
                         ["by_eye/" + name, "read/taken/" + name, "test_honesty/" + name])

    def test_the_tick_takes_the_lines_in_before_the_verdict_and_writes_the_orders(self):
        self.file("facts/qa-entry/1712.json", self.entry_facts)
        self.file("facts/qa-verdict/1712.json", {"ticket": "1712", "head": self.head})

        def tick():
            self.now += 60
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", self.at("bundles"), "--facts", self.at("facts"),
                                       "--orders", self.at("orders")])
            return code, json.loads(out.getvalue())
        code, said = tick()
        self.assertEqual(code, 0, said)
        self.assertEqual(len(list(Path(self.at("orders")).rglob("*.json"))), 4)                  # the entry of this tick is ordered by this tick
        for check in ("test_honesty", "scope", "read", "by_eye"):
            self.put("QA_CHECK_RESULT", check=check, head=self.head, result="pass", run_id=1, finished_at=self.now)
        self.file("facts/qa-results/1.json", self.github((8001, "Tests passed", "success", "10:00")))
        code, said = tick()
        self.assertEqual(code, 0, said)
        self.assertEqual((self.kinds().count("QA_PASSED"), os.listdir(self.at("facts", "qa-results")), os.listdir(self.at("facts", "qa-verdict"))), (1, [], []))

    def test_a_failed_mac_shard_is_not_hidden_by_another_shard_that_passed(self):
        """Own review 1: two check runs of one QA check: the later pass replaced the earlier fail and the Mac failure was never listed for filing."""
        self.entered()
        for check in ("test_honesty", "scope", "read", "by_eye"):
            self.put("QA_CHECK_RESULT", check=check, head=self.head, result="pass", run_id=1, finished_at=self.now)
        lines = self.github((8001, "Tests passed", "success", "10:00"), (8002, "macOS shard 1", "failure", "10:01"), (8003, "macOS shard 2", "success", "10:02"))
        self.run_qa("results", self.file("r.json", lines), "--queue")
        self.take_in()
        code, envs = self.run_qa("verdict", self.file("v.json", {"ticket": "1712", "head": self.head}))
        self.assertEqual((code, [(d["check"], d["result"]) for d in envs[0]["event"]["tech_debt"]]), (0, [("mac", "fail")]))

    def test_a_line_the_outbox_refuses_does_not_lose_the_lines_after_it(self):
        """Own review 2 and 3: one refused line (a run id given before with another result) was exit 2 at every tick and the lines after it were never queued."""
        self.run_qa("results", self.file("a.json", self.github((7001, "Tests passed", "success", "10:00"))), "--queue")
        self.take_in()
        again = self.github((7001, "Tests passed", "failure", "10:00"), (7002, "Tests passed", "success", "10:05"))
        code, envs = self.run_qa("results", self.file("b.json", again), "--queue")
        self.assertEqual((code, [e["event"]["run_id"] for e in envs], self.waiting()), (1, [7002], 1))      # 1 = taken, with a line refused and said

    def test_a_line_that_finished_after_now_is_said_not_dropped_in_silence(self):
        """Own review 4: a finish time ahead of the clock was queued, exit 0, then refused at the take-in with nothing said by the command."""
        self.now = T0 - 30 * 86400                                                               # the clock is a month behind the line
        code, envs = self.run_qa("results", self.file("r.json", self.github((8001, "Tests passed", "success", "10:00"))), "--queue")
        self.assertEqual((code, envs, self.waiting()), (1, [], 0))

    def test_a_head_that_was_replaced_gets_no_orders(self):
        """Own review 5: after HEAD_CHANGED the four orders were still written for the old head."""
        self.entered()
        self.put("HEAD_CHANGED", head="e" * 40, **{"from": self.head})
        self.assertEqual(self.run_qa("starts", "--orders", self.at("orders")), (0, []))


if __name__ == "__main__":
    unittest.main()
