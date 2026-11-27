"""P7 D2 wiring: the hourly tick (bifrost/tick.py) calls the QUEUE_AGAIN executor (bifrost/queue_again.py). The order is the one merge_path.requeue_order gives for a MERGE_INTERRUPTED
event of the ledger (ticket in stage 4, on no hold); the tick executes it once with the caller's injected gh (tick.main(argv, gh=...), --gh-repo OWNER/NAME) and records the result as one
QUEUE_AGAIN_RESULT event. No gh injected: no executor runs and the step says 'NOT CHECKED: executor not live'. The gh here is a fake in memory: no live call."""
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
from tests.test_p7_queue_again import REAL, FakeGitHub, bot, H      # the real comment of the dequeued PR and the fake queue

T0 = 1795000000
LEFT = "2026-11-27T08:34:02.616981+00:00"
STEP = "queue again"


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid")
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Boom(FakeGitHub):
    def pr(self, repo, number):
        raise RuntimeError("boom")


class P7D2Wire(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, sweep, tick
        self.dume, self.sweep, self.tick = dume, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p7d2-")
        self.addCleanup(self.dir.cleanup)
        self.repo = os.path.join(self.dir.name, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.path = os.path.join(self.dir.name, "ledger.db")
        self.now = T0
        self.put("TICKET_CREATED", 0)
        self.put("MERGE_INTERRUPTED", 4, pr=7, head_sha=H, left_at=LEFT, dequeue_code="CHECKS_INTERRUPTED")

    def put(self, kind, stage, ticket="9", **body):
        self.now += 1
        gw = self.dume.Gateway(self.path, now=lambda: self.now)
        try:
            got = gw.append({"ticket": ticket, "seq": gw.last_seq(ticket) + 1, "source": "engine", "source_id": "%s-%d" % (ticket, self.now), "event": dict(body, kind=kind, ticket=ticket),
                             "stage": stage, "actor": "dume-bot", "role": "Engine", "ts": self.now})
        finally:
            gw.close()
        self.assertEqual(got["status"], "accepted", got)

    def run_tick(self, gh=None, extra=("--gh-repo", "OWNER/clark")):
        self.now += 3600
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", os.path.join(self.dir.name, "bundles"), *extra], **({"gh": gh} if gh is not None else {}))
        lines = [x for x in out.getvalue().splitlines() if x.strip()]
        self.assertEqual(len(lines), 1, lines)
        return code, json.loads(lines[0])

    def results(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [json.loads(b) for (b,) in con.execute("SELECT body FROM event_log WHERE kind = 'QUEUE_AGAIN_RESULT' ORDER BY id")]
        finally:
            con.close()

    def step(self, said):
        return [s for s in said["steps"] if s["step"] == STEP]

    def test_1_the_order_is_executed_once_and_the_result_is_one_ledger_event(self):
        gh = FakeGitHub([bot(7213662373, REAL)], react=False)
        code, said = self.run_tick(gh)
        self.assertEqual(len([c for c in gh.calls if c[0] == "edit"]), 1)
        self.assertEqual(len(self.step(said)), 1, said)
        self.assertEqual(self.step(said)[0]["exit"], 0)
        got = self.results()
        self.assertEqual(len(got), 1, got)
        self.assertEqual((got[0]["status"], got[0]["ok"], got[0]["pr"], got[0]["head_sha"], got[0]["comment_id"]), ("ticked", True, 7, H, 7213662373))
        self.assertTrue(got[0]["order_key"].startswith("queue-again:9:%s:" % H))
        self.assertEqual(code, 0, said)

    def test_2_mergifys_answer_gives_requeue_requested(self):
        self.run_tick(FakeGitHub([bot(1, REAL)], react=True))
        self.assertEqual([r["status"] for r in self.results()], ["requeue_requested"])

    def test_3_the_next_tick_does_not_execute_the_same_order_again(self):
        gh = FakeGitHub([bot(1, REAL)], react=False)
        self.run_tick(gh)
        again = FakeGitHub([bot(1, REAL)], react=False)
        code, said = self.run_tick(again)
        self.assertEqual(again.calls, [])                       # not even read
        self.assertEqual(len(self.results()), 1)
        self.assertEqual(code, 0, said)

    def test_4_a_read_that_failed_or_an_edit_not_seen_is_recorded_as_such_never_as_ticked(self):
        lost = FakeGitHub([bot(1, REAL)], react=False)
        lost.edit_comment = lambda repo, cid, body: {"id": cid}      # the edit did not take
        _, said = self.run_tick(lost)
        self.assertEqual([r["status"] for r in self.results()], ["edit_not_seen"])
        self.assertEqual((self.results()[0]["ok"], self.step(said)[0]["exit"]), (False, 2))
        self.assertIn("edit_not_seen", json.dumps(self.step(said)))

    def test_5_a_failing_gh_is_named_the_other_steps_still_run_and_the_order_waits_for_the_next_tick(self):
        code, said = self.run_tick(Boom([bot(1, REAL)]))
        self.assertEqual(code, 2)
        self.assertIn("boom", json.dumps(self.step(said)))
        self.assertIn("not_checked", json.dumps(self.step(said)))
        self.assertEqual([r["status"] for r in self.results()], ["not_checked"])
        self.assertTrue({"take in", "sweep"} <= {s["step"] for s in said["steps"]}, said)
        gh = FakeGitHub([bot(1, REAL)], react=False)             # a read that checked nothing is tried again at the next tick
        self.run_tick(gh)
        self.assertEqual([r["status"] for r in self.results()], ["not_checked", "ticked"])

    def test_6_no_gh_injected_runs_no_executor_and_says_not_checked(self):
        code, said = self.run_tick()
        self.assertEqual(self.results(), [])
        self.assertIn("NOT CHECKED: executor not live", json.dumps(self.step(said)))
        self.assertEqual(code, 0, said)                          # not live is no failure of the clock

    def test_7_a_ticket_that_is_not_in_stage_4_or_has_no_interruption_gets_no_order(self):
        self.put("TICKET_CREATED", 0, ticket="10")
        gh = FakeGitHub([bot(1, REAL)], react=False)
        self.run_tick(gh)
        self.assertEqual([r["ticket"] for r in self.results()], ["9"])


if __name__ == "__main__":
    unittest.main()
