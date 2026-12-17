"""Row 2375 (Bifrost Defect): a built row never went S2 to S3 headless. The chain, one rig: a draft PR marked ready (the slim Events API object) -> feed_events writes READY_FOR_QA to the run log -> exit_facts_run holds a
40-hex head for the ticket -> exit_tick dry run passes the row -> exit_tick --apply alone moves it 2 to 3. Found on the way: add_pr_facts read only `opened` PRs, so a `ready_for_review` event (the way every draft PR of this team
becomes ready) gave no event at all. Fakes only: the Env rig of test_g11_feed_intake, kvfake_merge, temp dirs; no live KV, GitHub, Dum-E or crontab."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from test_defect_2345_ready_for_qa_on_open import Feed, prget_reply, HEAD  # noqa: E402
import exit_facts  # noqa: E402
import exit_facts_run  # noqa: E402
import exit_tick  # noqa: E402
import exit_tick_kv  # noqa: E402

T, PR = "7", 9
BODY = "Row 7\nDoD-1 | the chain | engine/tests/test_defect_ready_for_qa_reaches_exit.py::Chain::test_a"
GH = {T: {"ticket": T, "pr": PR, "head_sha": HEAD, "head8": HEAD[:8], "read_at": "2026-12-08T21:00:00+04:00", "repo": "insyncalan/bifrost-2.0",
          "approvals": {"pr": PR, "sha": HEAD, "tests": "pass", "scan": "pass", "read_approve_head": "not checked"}}}
ROWS = {T: {"stage": 2, "stage_numbering": 2, "owner": "parker", "builder": "parker", "gh_state": {"head_sha": HEAD}}}


class Chain(Feed):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.d.name, "feed-runs.jsonl")      # the ONE run-log path of the chain
        self.facts = os.path.join(self.d.name, "exit-facts.json")

    def ready_poll(self):
        """a draft PR marked ready: the slim Events API object (no updated_at, no draft key), ONE pr.get answers"""
        return self.poll([self.slim(2, PR, "ready_for_review")], self.prget_send(prget_reply(False)), self.log)

    def lines(self):
        with open(self.log) as f:
            return [json.loads(x) for x in f.read().splitlines()]

    def make_facts(self):
        gh = os.path.join(self.d.name, "gh-facts")
        os.makedirs(gh, exist_ok=True)
        with open(os.path.join(gh, "%s-%s.json" % (T, HEAD[:8])), "w") as fh:
            json.dump(GH, fh)

        def runner(argv, timeout, env):
            if os.path.basename(argv[1]) == "gh_facts_collect.py":
                return 0, ""
            lines = []
            rc = exit_facts.main(argv[2:], out=lines.append, changed_reader=lambda head: ["tests/test_defect_ready_for_qa_reaches_exit.py::test_a"], kv_opener=lambda by: fk.kvl(ROWS))
            return rc, "\n".join(lines)
        out = []
        rc = exit_facts_run.main(["--state-dir", self.d.name, "--runlog", self.log, "--kv", "--apply"], run=runner, out=out.append, read_body=lambda t: BODY)
        return rc, "\n".join(out)

    def run_exit_tick(self, apply, kv):
        # the feed rig forbids a real sqlite open, and a pass writes only the move (a fail writes a job row), so the outbox is a stand-in
        argv = ["--kv", "--runlog", self.log, "--facts", self.facts, "--done", os.path.join(self.d.name, "done.json")]
        if apply:
            argv += ["--apply", "--outbox", os.path.join(self.d.name, "outbox.sqlite")]
        buf = io.StringIO()
        with mock.patch.object(exit_tick_kv.kv_ledger, "cli_open", lambda by: kv), mock.patch.object(exit_tick_kv.kv_write_open, "open_for_write", lambda by: kv), mock.patch.object(exit_tick_kv.notifier, "open_outbox", lambda path: mock.MagicMock()), contextlib.redirect_stdout(buf):
            rc = exit_tick.main(argv)
        return rc, buf.getvalue()

    def test_feed_and_exit_tick_use_one_run_log_path(self):      # AP1
        self.ready_poll()
        events = exit_tick._runlog_events(self.log)      # the path the feed wrote is the path exit_tick reads
        self.assertEqual(sorted(events), [T])
        cron = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "tools", "exit_tick_run.py"), "--print-cron", "--state-dir", self.d.name, "--runlog", self.log, "--kv"], capture_output=True, text=True, env=dict(os.environ, BIFROST_HEARTBEATS="")).stdout
        self.assertIn("--runlog %s" % self.log, cron)      # 1 path on the exit tick cron line
        self.assertEqual(os.path.basename(self.log), "feed-runs.jsonl")

    def test_marked_ready_pr_adds_ready_for_qa_line(self):      # AP2
        rc, out, err = self.ready_poll()
        self.assertEqual((rc, self.ops.count("pr.get")), (0, 1), (out, err))      # 1 read
        got = self.lines()
        self.assertEqual(len(got), 1)      # 1 line
        e = got[0]["trigger_log"][0]
        self.assertEqual((e["name"], e["ticket"], e["head_sha"]), ("READY_FOR_QA", T, HEAD))
        self.assertIn("github:pr:%d:ready:" % PR, e["event_id"])      # the PR number
        self.assertTrue(e["evidence"].endswith("/pull/%d" % PR))
        rc, out, err = self.poll([self.slim(3, PR, "ready_for_review")], self.prget_send(prget_reply(True)), os.path.join(self.d.name, "again.jsonl"))
        self.assertFalse(os.path.exists(os.path.join(self.d.name, "again.jsonl")), "a PR that is a draft again gives no signal")
        rc, out, err = self.poll([self.slim(4, PR, "ready_for_review")], self.prget_send(None), os.path.join(self.d.name, "failed.jsonl"))      # a failed read: the event time stands in, evidence is missing
        self.assertEqual(json.loads(open(os.path.join(self.d.name, "failed.jsonl")).read())["trigger_log"][0]["name"], "READY_FOR_QA")

    def test_exit_facts_holds_40_hex_head_for_ticket(self):      # AP3
        self.ready_poll()
        rc, text = self.make_facts()
        self.assertEqual(rc, 0, text)
        with open(self.facts) as f:
            facts = json.load(f)
        self.assertEqual(sorted(facts), [T])      # 1 entry
        self.assertRegex(facts[T]["head"], r"^[0-9a-f]{40}\Z")      # 40 hex characters

    def test_exit_tick_dry_run_passes_ready_row(self):      # AP4
        self.ready_poll()
        self.make_facts()
        rc, text = self.run_exit_tick(False, fk.kvl(ROWS))
        self.assertNotIn("NOT CHECKED", text)      # 0 NOT CHECKED for the ticket
        self.assertIn("exit_tick tickets=1 checked=1 jobs=0 written=0 not_checked=0", text)      # 1 pass, nothing written (dry)

    def test_exit_tick_alone_moves_stage_2_to_3(self):      # AP5
        self.ready_poll()
        self.make_facts()
        kv = fk.kvl(ROWS)
        rc, text = self.run_exit_tick(True, kv)
        self.assertEqual((rc, kv.bucket.row(T)["stage"]), (0, 3), text)      # read-back stage 3
        self.assertEqual(kv.bucket.row(T)["owner"], "parker")


if __name__ == "__main__":
    unittest.main()
