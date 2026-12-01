"""G11 row R1 (plan row 1886): tools/merge_tick_run.py, the hourly entry poll -> pending events file -> merge_tick --kv -> board sweep. A fake events.list, a fake KV bucket under the real KVLedger, a fake board file and a fake client; nothing real is opened, sent or installed."""
import fcntl
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import krow  # noqa: E402
from tests.test_w9_4b_poller import EVENTS, PLAN, Fake  # noqa: E402
import merge_tick_run  # noqa: E402

PLANREPO = "insyncalan/clark-plan"
FIELD, OPT = 4242, "OPT_MERGED"
OPTIONS = {"status": {"5 Merged": OPT}}
SHA8 = "%040x" % 8      # the merge sha of the fake pr 11 (ticket 7)


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": PLANREPO, "number": n}}


class Client:
    def __init__(self):
        self.calls = []

    def __call__(self, op, pl, key):
        self.calls.append((op, pl, key))
        return {"status": "done"}


class Runner(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.sd = d.name
        self.put("poll.json", {"last_id": 50})
        self.put("items.json", [item(7, "4 In Review")])
        self.put("board-options.json", OPTIONS)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.fetch = Fake(EVENTS[:2], per_page=30)
        self.client = Client()

    def put(self, name, data):
        Path(self.sd, name).write_text(json.dumps(data))

    def pending(self):
        return json.loads(Path(self.sd, "merge-events.json").read_text())

    def reopen(self, by):
        n = fk.kv_ledger.KVLedger(self.kv.bucket, self.kv.guard, by="t")
        n.bucket = self.kv.bucket
        return n

    def run_it(self, extra=(), fetch=None):
        lines = []
        rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd] + list(extra), fetch=fetch or self.fetch, opener=self.reopen, client=self.client, out=lines.append)
        return rc, "\n".join(lines)

    def test_poll_lines_become_a_list_and_the_status_line_is_dropped(self):
        rc, out = self.run_it()
        p = self.pending()
        self.assertIsInstance(p, list)
        self.assertEqual(sorted(e["name"] for e in p), ["MERGED", "RELEASE_PUBLISHED"])
        self.assertTrue(all(isinstance(e, dict) for e in p))
        self.assertIn("poll=ok events=2 written=1", out)
        self.run_it()      # the same poll again (etag unchanged) and the same events offered again: still 2, no duplicate
        self.assertEqual(len(self.pending()), 2)
        merge_tick_run.add_event(p, dict(p[0]))
        self.assertEqual(len(p), 2)      # dedup on event_id
        q = [{"event_id": "e%d" % i} for i in range(merge_tick_run.KEEP + 5)]
        r = []
        for e in q:
            merge_tick_run.add_event(r, e)
        self.assertEqual((len(r), r[0]["event_id"], r[-1]["event_id"]), (merge_tick_run.KEEP, "e5", "e%d" % (merge_tick_run.KEEP + 4)))

    def test_events_are_in_the_file_before_the_poll_state_is_saved(self):
        seen = {}

        def stub(argv, fetch=None, out=print):      # a poll that dies right after printing its first event, before it would save its state
            out(json.dumps({"event_id": "z1", "name": "CI_RESULT", "source": "github"}))
            seen["file"] = json.loads(Path(self.sd, "merge-events.json").read_text())
            raise SystemExit(9)
        with mock.patch.object(merge_tick_run.poll_events, "main", stub):
            with self.assertRaises(SystemExit):
                self.run_it()
        self.assertEqual([e["event_id"] for e in seen["file"]], ["z1"])      # already on disk when the process dies

    def test_a_refused_event_stays_and_a_merged_one_writes_zero(self):
        self.kv = fk.kvl({"7": krow(stage=4, stage_numbering=2, pr=11)})      # a numbering-2 row: the KV refuses the merge
        rc, out = self.run_it()
        self.assertEqual((rc, self.kv.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED: ticket 7", out)
        self.assertEqual(sum(e["name"] == "MERGED" for e in self.pending()), 1)      # still offered next run
        self.kv = fk.kvl({"7": krow(pr=11)})
        rc, out = self.run_it()
        self.assertIn("written=1", out)
        rev = self.kv.bucket.rev
        rc, out = self.run_it()
        self.assertIn("written=0", out)
        self.assertEqual(self.kv.bucket.rev, rev)

    def test_no_send_flag_is_dry_and_a_stray_send_file_does_nothing(self):
        rc, out = self.run_it(["--status-field", str(FIELD)])
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("board sweep dry-run orders=1 sent=0", out)
        self.kv = fk.kvl({"7": krow(pr=11)})
        Path(self.sd, "merge-tick.send").write_text("")      # the send file is gone as a switch: still dry, still exit 0, merges recorded
        rc, out = self.run_it(["--status-field", str(FIELD)])
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("board sweep dry-run orders=1 sent=0", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 7)
        rc, out = self.run_it()      # (a) a send file and no --status-field: not refused, merges recorded, exit 0
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.client.calls, [])
        self.assertEqual(merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--send-file", "x"], out=lambda x: None), 1)      # the flag is removed: argparse refuses

    def test_the_send_flag_sends_with_field_and_options(self):
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)])
        self.assertEqual((rc, [c[2] for c in self.client.calls]), (0, ["BOARD_SET:7:status:merged:" + SHA8[:8]]))
        self.assertIn("board sweep send orders=1 sent=1", out)

    def test_a_send_with_no_field_still_records_merges_skips_the_sweep_exit_2(self):
        rc, out = self.run_it(["--send"])
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("REFUSED: sweep not sent", out)
        self.assertNotIn("board sweep dry-run", out)
        self.assertIn("written=1", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 7)
        self.assertEqual(len(self.fetch.calls) > 0, True)      # it did poll

    def test_a_send_with_an_empty_or_missing_options_file_records_merges_and_skips_the_sweep(self):
        for opts in ({}, "[1]", None):
            self.kv = fk.kvl({"7": krow(pr=11)})
            if opts is None:
                os.remove(os.path.join(self.sd, "board-options.json"))
            else:
                self.put("board-options.json", opts)
            rc, out = self.run_it(["--send", "--status-field", str(FIELD)])
            self.assertEqual((rc, self.client.calls), (2, []), out)
            self.assertIn("REFUSED: sweep not sent", out)
            self.assertIn("written=1", out)
            self.assertEqual(self.kv.bucket.row("7")["stage"], 7)

    def test_bad_usage_is_still_refused_before_anything(self):
        gone = os.path.join(self.sd, "nope")
        lines = []
        rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", gone, "--send"], fetch=self.fetch, opener=self.reopen, client=self.client, out=lines.append)
        self.assertEqual((rc, self.fetch.calls, self.client.calls), (1, [], []))
        self.assertIn("REFUSED: --state-dir", lines[0])
        self.assertFalse(os.path.exists(gone))
        self.assertEqual(merge_tick_run.main(["--state-dir", self.sd], out=lines.append), 1)      # no --repo

    def test_a_poll_that_raises_is_not_checked_and_the_pending_file_still_records(self):
        ev = {"event_id": "x", "source": "github", "source_id": "pr:11:merged:%s" % SHA8, "name": "MERGED", "ticket": "7", "pr": 11, "evidence": SHA8,
              "actor": "m", "time": "2026-12-01T10:00:00+00:00", "head_sha": "%040x" % 7, "result": "pass", "outside_pipeline": False}
        self.put("merge-events.json", [ev])
        before = Path(self.sd, "merge-events.json").read_text()

        def boom(argv, fetch=None, out=print):
            raise RuntimeError("boom")
        with mock.patch.object(merge_tick_run.poll_events, "main", boom):
            rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: poll crashed (RuntimeError)", out)
        self.assertEqual(Path(self.sd, "merge-events.json").read_text(), before)
        self.assertIn("written=1", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 7)

    def test_an_empty_first_poll_writes_nothing_and_says_so(self):
        rev = self.kv.bucket.rev
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertEqual(rc, 0, out)
        self.assertIn("poll returned no events: nothing recorded", out)
        self.assertIn("events=0 written=0", out)
        self.assertEqual((self.kv.bucket.rev, self.pending()), (rev, []))
        keep = [{"event_id": "k1", "name": "CI_RESULT", "source": "github"}]
        self.put("merge-events.json", keep)      # an empty poll never wipes an existing pending file
        self.run_it(fetch=Fake([], per_page=30))
        self.assertEqual(self.pending(), keep)

    def test_the_default_logs_dir_is_made_and_a_given_one_is_not(self):
        self.run_it()
        self.assertTrue(os.path.isdir(os.path.join(self.sd, "logs")))
        other = os.path.join(self.sd, "elsewhere")
        merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--logs-dir", other], fetch=self.fetch, opener=self.reopen, client=self.client, out=lambda x: None)
        self.assertFalse(os.path.exists(other))

    def test_failed_board_read_still_writes_merges_and_exits_2(self):
        os.remove(os.path.join(self.sd, "items.json"))
        rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: board items not read, sweep skipped", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 7)
        self.assertNotIn("board sweep", out)
        self.put("items.json", {"not": "a list"})
        rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertIn("sweep skipped", out)

    def test_failed_poll_still_runs_the_pending_file(self):
        self.put("merge-events.json", [{"event_id": "x", "source": "github", "source_id": "pr:11:merged:%s" % SHA8, "name": "MERGED", "ticket": "7", "pr": 11, "evidence": SHA8,
                                                                       "actor": "m", "time": "2026-12-01T10:00:00+00:00", "head_sha": "%040x" % 7, "result": "pass", "outside_pipeline": False}])
        bad = Fake(EVENTS, per_page=30)
        bad.fail = True
        rc, out = self.run_it(fetch=bad)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: poll not_checked", out)
        self.assertIn("poll=not_checked", out)
        self.assertIn("written=1", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 7)

    def test_a_held_lock_does_nothing(self):
        f = open(os.path.join(self.sd, "merge-tick.lock"), "a")
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            rc, out = self.run_it()
        finally:
            f.close()
        self.assertEqual((rc, self.fetch.calls, self.kv.bucket.updates), (0, [], []))
        self.assertIn("busy", out)
        self.assertFalse(os.path.exists(os.path.join(self.sd, "merge-events.json")))
        rc, out = self.run_it()      # the lock is free again
        self.assertIn("written=1", out)

    def test_run_line_has_the_counters_and_no_env(self):
        with mock.patch.dict(os.environ, {"MTR_SECRET_X": "s3cr3t-value"}):
            rc, out = self.run_it()
        last = out.splitlines()[-1]
        self.assertRegex(last, r"^merge-tick-run \d{4}-\d\d-\d\d \d\d:\d\d poll=ok events=2 written=1 sweep_orders=1 sent=0 exit=0$")
        self.assertNotIn("s3cr3t-value", out)
        self.assertNotIn("MTR_SECRET_X", out)

    def test_a_bad_pending_file_is_not_overwritten(self):
        Path(self.sd, "merge-events.json").write_text("{not a list")
        rc, out = self.run_it()
        self.assertEqual((rc, self.fetch.calls, self.kv.bucket.updates), (2, [], []))
        self.assertEqual(Path(self.sd, "merge-events.json").read_text(), "{not a list")
        self.assertIn("exit=2", out)

    def test_print_cron_prints_the_line_and_installs_nothing(self):
        lines = []
        before = sorted(os.listdir(self.sd))
        rc = merge_tick_run.main(["--print-cron", "--repo", "o/r", "--state-dir", "/s", "--checkout", "/c", "--logs-dir", "/l"], out=lines.append)
        self.assertEqual((rc, lines), (0, ["# once, by hand, before installing the line below: mkdir -p /l", "7 * * * * flock -n /s/merge-tick.cron.lock python3 /c/tools/merge_tick_run.py --repo o/r --state-dir /s >> /l/merge-tick.out 2>&1"]))
        self.assertNotIn("--send", lines[1])
        lines.clear()
        merge_tick_run.main(["--print-cron", "--repo", "o/r", "--state-dir", "/s", "--checkout", "/c"], out=lines.append)      # default logs dir = STATE/logs, named in the mkdir comment
        self.assertTrue(lines[0].endswith("mkdir -p /s/logs") and ">> /s/logs/merge-tick.out 2>&1" in lines[1])
        lines.clear()
        self.assertEqual(sorted(os.listdir(self.sd)), before)
        self.assertEqual(merge_tick_run.main(["--bogus"], out=lines.append), 1)


if __name__ == "__main__":
    unittest.main()
