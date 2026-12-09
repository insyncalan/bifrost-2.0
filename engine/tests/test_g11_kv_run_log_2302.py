"""Row 2302: feed_events --kv --apply (and --live-flag) writes the feed run log the exit tick reads, and keeps the PR-to-ticket map between polls.
With an optional --run-log FILE one successful poll that saw a READY_FOR_QA or PICKUP_REQUESTED event appends ONE json line {ts, poll, trigger, trigger_log} (the shape of
feed.py run_once, so exit_tick and exit_facts read it unchanged). The state file keeps pr_row ({PR number: ticket}), so a READY_FOR_QA whose PR_OPENED came in an
earlier poll still has its ticket. Dry runs write nothing. A run log that is not a regular 0600 file, or a failed write, is NOT CHECKED rc 2 and the cursor does not move.
Reuses the fakes of test_g11_feed_intake.py (Env): no sqlite, no network, no live KV."""
import json
import os
import unittest
from unittest import mock

from test_g11_feed_intake import Env
import exit_tick  # noqa: E402
import feed_events as fe  # noqa: E402

CODE = "insyncalan/bifrost-2.0"
HEAD = "a" * 40
KEYS = {"name", "ticket", "head_sha", "actor", "time", "evidence", "event_id"}
HERE = os.path.dirname(os.path.abspath(__file__))


def pr_event(i, n, action, head=HEAD, branch="row-7"):
    url = "https://github.com/%s/pull/%d" % (CODE, n)
    pull = {"number": n, "head": {"sha": head, "ref": branch}, "title": "t", "body": "", "updated_at": "2026-12-01T04:00:00Z", "html_url": url, "user": {"login": "insyncalan"}}
    return {"id": str(i), "type": "PullRequestEvent", "actor": {"login": "insyncalan"}, "repo": {"name": CODE}, "payload": {"action": action, "pull_request": pull}}


class RunLog(Env):
    def setUp(self):
        super().setUp()
        self.log = os.path.join(self.d.name, "feed-runs.jsonl")

    def poll(self, items, last_id=1, log=True, extra=()):
        if not os.path.exists(self.state):
            with open(self.state, "w") as f:
                json.dump({"last_id": last_id}, f)
        args = ["--kv", "--apply", "--state-file", self.state, "--repo", CODE, *(["--run-log", self.log] if log else []), *extra]
        return self.run_main(args, fetch=self.fetch_of(items), send=self.send_ok)

    def lines(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(x) for x in f.read().splitlines()]

    def state_text(self):
        with open(self.state) as f:
            return f.read()


class Writer(RunLog):
    def test_kv_apply_writes_one_run_log_line(self):      # AP1
        rc, out, err = self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])
        self.assertEqual((rc, err), (0, ""), out)
        lines = self.lines()
        self.assertEqual(len(lines), 1)      # 1 poll = 1 line
        line = lines[0]
        self.assertTrue({"ts", "poll", "trigger", "trigger_log"} <= set(line), line)
        self.assertEqual(line["trigger"], {"READY_FOR_QA": 1})
        self.assertEqual(len(line["trigger_log"]), 1)
        self.assertEqual(set(line["trigger_log"][0]), KEYS)      # 7 keys, the shape of feed.py run_once
        self.assertEqual(line["trigger_log"][0]["ticket"], "7")
        self.assertEqual(line["trigger_log"][0]["head_sha"], HEAD)
        self.assertEqual(os.stat(self.log).st_mode & 0o777, 0o600)      # a new run log is private

    def test_a_poll_with_no_trigger_event_writes_no_line(self):      # the log holds the trigger polls only, so a once-a-minute cron cannot push a ready line out of the exit tick's read window
        rc, out, err = self.poll([pr_event(2, 9, "opened")])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(self.lines(), [])

    def test_ticket_filled_across_two_polls(self):      # AP2
        rc, out, err = self.poll([pr_event(2, 9, "opened")])
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(self.state_text())["pr_row"], {"9": "7"})      # the map is saved in the KV state file, text keys like the --db state
        rc, out, err = self.poll([pr_event(3, 9, "ready_for_review")])
        self.assertEqual((rc, err), (0, ""), out)
        lines = self.lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["trigger_log"][0]["ticket"], "7")      # not None: the PR_OPENED of the earlier poll mapped it
        self.assertEqual(json.loads(self.state_text())["pr_row"], {"9": "7"})

    def test_a_bad_pr_row_in_the_state_is_not_checked(self):
        for bad in ([], "x", {"nine": "7"}, {"9": 7}):
            with open(self.state, "w") as f:
                json.dump({"last_id": 1, "pr_row": bad}, f)
            before = self.state_text()
            rc, out, err = self.poll([pr_event(2, 9, "ready_for_review")])
            self.assertEqual(rc, 2, (bad, out))
            self.assertIn("NOT CHECKED", out)
            self.assertIn("pr_row", out)
            self.assertEqual((self.state_text(), self.lines()), (before, []), bad)

    def test_a_run_without_run_log_behaves_as_before(self):      # the flag is optional: the intake cron line keeps working unchanged
        rc, out, err = self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")], log=False)
        self.assertEqual((rc, err), (0, ""), out)
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(json.loads(self.state_text())["last_id"], 3)

    def test_a_second_run_does_not_write_the_same_event_twice(self):
        self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])
        rc, out, err = self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])      # the same events again: the cursor is past them
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.lines()), 1)


class Nothing(RunLog):
    def test_dry_run_writes_nothing(self):      # AP3
        self.put([])
        rc, out, err = self.run_main(["--kv", "--events", self.ev, "--run-log", self.log])      # dry: no --apply
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.listdir(self.d.name), ["ev.json"])      # no run log, no state, no lock
        self.enterContext(mock.patch.dict(os.environ))
        os.environ.pop(fe.KILL_ENV)      # --apply with the live switch unset is dry too
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        rc, out, err = self.run_main(["--kv", "--apply", "--state-file", self.state, "--repo", CODE, "--run-log", self.log], fetch=self.fetch_of([pr_event(2, 9, "ready_for_review")]), send=self.send_ok)
        self.assertEqual(rc, 0, out)
        self.assertIn("live switch not set, dry", out)
        self.assertFalse(os.path.exists(self.log))


class Failed(RunLog):
    def check(self, why):
        before = self.state_text()
        rc, out, err = self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])
        self.assertEqual(rc, 2, (why, out))
        self.assertIn("NOT CHECKED", out, why)
        self.assertIn(self.log, out, why)      # the line names the file
        self.assertEqual(self.state_text(), before, why)      # the cursor did not move: the events are read again, never lost

    def start(self):
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)

    def test_failed_write_keeps_state_rc_2(self):      # AP4
        self.start()
        target = os.path.join(self.d.name, "target.jsonl")
        open(target, "w").close()
        os.symlink(target, self.log)
        self.check("a symlink")
        os.unlink(self.log)
        os.mkdir(self.log)
        self.check("a directory")
        os.rmdir(self.log)
        with open(self.log, "w"):
            pass
        os.chmod(self.log, 0o644)
        self.check("mode 0644")
        os.unlink(self.log)
        self.log = os.path.join(self.d.name, "nodir", "feed-runs.jsonl")
        self.check("a missing parent directory")
        self.assertFalse(os.path.exists(self.log))

    def test_a_failed_write_after_the_poll_is_not_checked_and_keeps_the_state(self):
        self.start()
        before = self.state_text()
        real = fe._append_run_log

        def boom(*a, **k):
            raise OSError("disk full")
        fe._append_run_log = boom
        try:
            rc, out, err = self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])
        finally:
            fe._append_run_log = real
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED", out)
        self.assertEqual(self.state_text(), before)

    def test_the_next_run_after_a_failed_one_writes_the_line_once(self):
        self.start()
        os.mkdir(self.log)
        self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])
        os.rmdir(self.log)
        rc, out, err = self.poll([pr_event(2, 9, "opened"), pr_event(3, 9, "ready_for_review")])
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.lines()[0]["trigger_log"][0]["ticket"], "7")


class ExitTick(RunLog):
    def test_exit_tick_reads_the_kv_line(self):      # AP5
        self.poll([pr_event(2, 9, "opened")])
        self.poll([pr_event(3, 9, "ready_for_review")])
        found = exit_tick._runlog_events(self.log)
        self.assertEqual(list(found), ["7"])      # 1 READY_FOR_QA ticket found
        signal, why = exit_tick._signal_of(found["7"], "7")
        self.assertIsNone(why)
        self.assertEqual((signal["head"], signal["pr"], signal["ticket"]), (HEAD, 9, "7"))


class Doc(unittest.TestCase):
    def test_feed_install_doc_names_the_run_log_flag(self):      # AP6
        with open(os.path.join(HERE, "..", "..", "docs", "feed-install.md")) as f:
            text = f.read()
        line = [x for x in text.splitlines() if "`--run-log FILE` (row 2302" in x]
        self.assertEqual(len(line), 1)      # 1 doc line
        for part in ("--kv --apply", "--run-log <STATE_DIR>/feed-runs.jsonl", "cron line"):
            self.assertIn(part, line[0])
        self.assertIn("`--run-log FILE` (row 2302", text)      # the flag is named where the --kv --apply cron is described
        self.assertIn("feed-runs.jsonl", text)


if __name__ == "__main__":
    unittest.main()
