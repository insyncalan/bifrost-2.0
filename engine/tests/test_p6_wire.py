"""P6 wiring: the QA entry and the QA verdict from the command line (python3 -m bifrost.qa), queued for Dum-E, and the hourly tick runs the QA facts files.
One test per done box of docs/p6-wire/done.json. The repo, the ledger and the facts are made here; nothing reads GitHub."""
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
T0 = 1795000000
BLOCKING = ("test_honesty", "scope", "ci", "read", "by_eye")


def git(repo, *args):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
               GIT_AUTHOR_DATE="%d +0000" % T0, GIT_COMMITTER_DATE="%d +0000" % T0)
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


class Wired(unittest.TestCase):
    def setUp(self):
        from bifrost import dume, qa, sweep, tick
        self.dume, self.qa, self.sweep, self.tick = dume, qa, sweep, tick
        self.dir = tempfile.TemporaryDirectory(prefix="p6w-")
        self.addCleanup(self.dir.cleanup)
        self.repo = self.at("repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "checkout", "-q", "-b", "row-1712")
        Path(self.repo, "page.html").write_text("<p>one</p>\n")           # a visible change on a ticket that declares risk "none"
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

    def result(self, check, result="pass", head=None, run=1):
        self.put("QA_CHECK_RESULT", check=check, head=head or self.head, result=result, run_id=run, finished_at=self.now)

    def run_qa(self, *args):
        """-> (exit code, the envelopes it printed)."""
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

    def events(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return [(k, json.loads(b)) for k, b in con.execute("SELECT kind, body FROM event_log WHERE ticket = '1712' ORDER BY id")]
        finally:
            con.close()

    def kinds(self):
        return [k for k, _ in self.events()]

    def waiting(self):
        con = self.sweep.open_read_only(self.path)
        try:
            return con.execute("SELECT count(*) FROM outbox WHERE status = 'pending'").fetchone()[0]
        finally:
            con.close()

    def test_entry_measures_the_clone_and_queues_the_raise_and_the_starts(self):
        code, envs = self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue")
        self.assertEqual(code, 0, envs)
        self.assertEqual(self.take_in()["applied"], len(envs))
        raised = [b for k, b in self.events() if k == "RISK_RAISED"]
        self.assertEqual([(b["risk"], b["computed"]["lines"]) for b in raised], [(["visible UI"], 1)])
        self.assertEqual(sorted(b["check"] for k, b in self.events() if k == "QA_CHECK_STARTED" and b["blocking"]), sorted(BLOCKING))

    def test_verdict_passes_when_every_blocking_result_is_on_the_head(self):
        self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue")
        self.take_in()
        for check in BLOCKING:
            self.result(check)
        code, envs = self.run_qa("verdict", self.file("v.json", {"ticket": "1712", "head": self.head}), "--queue")
        self.assertEqual((code, [e["event"]["kind"] for e in envs]), (0, ["QA_PASSED"]))
        self.take_in()
        self.assertEqual(self.kinds()[-1], "QA_PASSED")

    def test_verdict_owed_queues_nothing_and_a_fail_is_queued_as_failed(self):
        self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue")
        self.take_in()
        for check in BLOCKING[:-1]:
            self.result(check)
        self.result("by_eye", head="c" * 40)                                                     # the by-eye of another head is not this head's
        facts = self.file("v.json", {"ticket": "1712", "head": self.head})
        self.assertEqual(self.run_qa("verdict", facts, "--queue"), (3, []))                      # 3 = still owed
        self.assertEqual(self.waiting(), 0)
        self.result("by_eye", "fail", run=2)
        code, envs = self.run_qa("verdict", facts, "--queue")
        self.assertEqual((code, [(e["event"]["kind"], e["event"]["failed"]) for e in envs]), (1, [("QA_FAILED", ["by_eye"])]))

    def test_without_queue_nothing_is_written_and_what_cannot_run_is_exit_2(self):
        code, envs = self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo)
        self.assertEqual((code, len(envs) > 1, self.waiting()), (0, True, 0))
        self.assertEqual(self.run_qa("verdict", self.file("v.json", {"ticket": "1712", "head": self.head})), (2, []))      # no QA entry of this head in the ledger
        self.assertEqual(self.run_qa("entry", self.file("bad.json", ["not", "an", "object"]), "--repo", self.repo, "--queue"), (2, []))
        self.assertEqual(self.run_qa("entry", self.file("e2.json", dict(self.entry_facts, base_sha="d" * 40)), "--repo", self.repo, "--queue"), (2, []))      # a base git cannot read
        self.assertEqual(self.waiting(), 0)

    def test_the_tick_runs_the_qa_files_and_an_owed_verdict_waits(self):
        self.file("facts/qa-entry/1712.json", self.entry_facts)
        self.file("facts/qa-verdict/1712.json", {"ticket": "1712", "head": self.head})

        def tick():
            self.now += 60
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = self.tick.main([self.path, "--now", str(self.now), "--repo", self.repo, "--bundles", self.at("bundles"), "--facts", self.at("facts")])
            said = json.loads(out.getvalue())
            return code, [s for s in said["steps"] if s["step"] == "qa"][0]
        code, step = tick()
        self.assertEqual((code, step["exit"], step["owed"]), (0, 0, 1), step)
        self.assertIn("RISK_RAISED", self.kinds())
        self.assertEqual((os.listdir(self.at("facts", "qa-entry")), os.listdir(self.at("facts", "qa-verdict"))), ([], ["1712.json"]))      # checked and put away; owed stays
        for check in BLOCKING:
            self.result(check)
        code, step = tick()
        self.assertEqual((code, step["passed"], os.listdir(self.at("facts", "qa-verdict"))), (0, 1, []), step)
        self.assertEqual(self.kinds().count("QA_PASSED"), 1)

    def entered(self):
        self.assertEqual(self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue")[0], 0)
        self.take_in()
        return self.file("v.json", {"ticket": "1712", "head": self.head})

    def test_a_facts_file_cannot_say_the_read_and_the_by_eye_are_not_required(self):
        """Own review 1: "required": {"read": false, "by_eye": false} in the facts gave QA_PASSED with the read and the by-eye never run."""
        self.entered()
        for check in BLOCKING[:3]:
            self.result(check)
        skip = self.file("skip.json", {"ticket": "1712", "head": self.head, "required": {"read": False, "by_eye": False}})
        self.assertEqual(self.run_qa("verdict", skip, "--queue"), (2, []))
        self.assertEqual(self.waiting(), 0)

    def test_the_same_step_asked_again_later_is_not_a_failure_and_queues_nothing_more(self):
        """Own review 2: the entry or the verdict run again at another time had the same id with another time in it: refused by the outbox, exit 2 at every tick."""
        facts = self.entered()
        self.now += 600
        self.assertEqual(self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue")[0], 0)
        self.assertEqual(self.waiting(), 0)
        for check in BLOCKING:
            self.result(check)
        self.assertEqual(self.run_qa("verdict", facts, "--queue")[0], 0)
        self.now += 600                                                                          # asked again while the first still waits, then after it is in
        self.assertEqual((self.run_qa("verdict", facts, "--queue")[0], self.waiting()), (0, 1))
        self.take_in()
        self.assertEqual((self.run_qa("verdict", facts, "--queue")[0], self.waiting(), self.kinds().count("QA_PASSED")), (0, 0, 1))

    def test_a_head_has_one_verdict(self):
        """Own review 3: after QA_FAILED was taken in, a later pass on the same head queued a QA_PASSED behind it."""
        facts = self.entered()
        for check in BLOCKING[:-1]:
            self.result(check)
        self.result("by_eye", "fail")
        self.assertEqual(self.run_qa("verdict", facts, "--queue")[0], 1)
        self.take_in()
        self.result("by_eye", "pass", run=2)
        self.assertEqual((self.run_qa("verdict", facts, "--queue"), self.waiting()), ((1, []), 0))      # still failed: the rework brings a new head
        self.assertEqual([k for k in self.kinds() if k in ("QA_FAILED", "QA_PASSED")], ["QA_FAILED"])

    def test_a_git_that_does_not_answer_is_exit_2_not_a_failed_qa(self):
        """Own review 5: a git timeout left the command with a traceback and exit 1, which a verdict reads as QA_FAILED."""
        from unittest import mock
        with mock.patch.object(self.qa._build, "_git", side_effect=subprocess.TimeoutExpired("git", 120)):
            self.assertEqual(self.run_qa("entry", self.file("e.json", self.entry_facts), "--repo", self.repo, "--queue"), (2, []))


if __name__ == "__main__":
    unittest.main()
