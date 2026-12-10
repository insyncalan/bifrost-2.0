"""G11 row R1 (plan row 1886): tools/merge_tick_run.py, the hourly entry poll -> pending events file -> merge_tick --kv -> board sweep. A fake events.list, a fake KV bucket under the real KVLedger, a fake board file and a fake client; nothing real is opened, sent or installed."""
import datetime
import fcntl
import json
import os
import re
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
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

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

    def again(self):
        """the poll feed offers the two events once more (a fresh feed and a reset poll state), as a first run would see them"""
        self.put("poll.json", {"last_id": 50})
        self.fetch = Fake(EVENTS[:2], per_page=30)

    def pending(self):
        return json.loads(Path(self.sd, "merge-events.json").read_text())

    def reopen(self, by):
        n = with_fake_sender(fk.kv_ledger.KVLedger(self.kv.bucket, self.kv.guard, by="t"))
        n.bucket = self.kv.bucket
        return n

    def run_it(self, extra=(), fetch=None, now=None):
        lines = []
        rc = merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--no-done-check"] + list(extra), fetch=fetch or self.fetch, opener=self.reopen, client=self.client, out=lines.append, now=now)
        return rc, "\n".join(lines)

    def test_poll_lines_become_a_list_and_the_status_line_is_dropped(self):
        rc, out = self.run_it()
        self.assertEqual(self.pending(), [])      # the recorded MERGED event and the event nothing reads are both dropped after the tick
        self.assertIn("poll=ok events=2 written=1", out)
        self.again()
        rc, out = self.run_it()      # the same two events offered again: the row is merged, 0 written, nothing left over
        self.assertIn("events=2 written=0", out)
        self.assertEqual(self.pending(), [])
        p = []
        for e in EVENTS[:2]:
            merge_tick_run.add_event(p, {"event_id": e.get("event_id", e.get("id")), "name": "X"})
        n = len(p)
        merge_tick_run.add_event(p, dict(p[0]))
        self.assertEqual(len(p), n)      # dedup on event_id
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
        # row 1965: a numbering-2 row is no longer refused (written to stage 5, see below); the refusal is now shown by a row whose pr is not the event's
        self.kv = fk.kvl({"7": krow(pr=99)})      # the KV refuses the merge: the pr does not name this row
        rc, out = self.run_it()
        self.assertEqual((rc, self.kv.bucket.updates), (2, []))
        self.assertIn("NOT CHECKED: ticket 7", out)
        self.assertEqual(sum(e["name"] == "MERGED" for e in self.pending()), 1)      # still offered next run
        self.kv = fk.kvl({"7": krow(stage=4, stage_numbering=2, pr=11)})      # a numbering-2 row: written to stage 5 now, and the event is dropped
        rc, out = self.run_it()
        self.assertEqual((rc, self.kv.bucket.updates, self.kv.bucket.row("7")["stage"], self.kv.bucket.row("7")["stage_numbering"]), (0, ["7"], 5, 2))
        self.assertNotIn("NOT CHECKED: ticket 7", out)
        self.assertEqual(sum(e["name"] == "MERGED" for e in self.pending()), 0)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.again()      # the poll offers the events once more
        rc, out = self.run_it()
        self.assertIn("written=1", out)
        rev = self.kv.bucket.rev
        rc, out = self.run_it()
        self.assertIn("written=0", out)
        self.assertEqual(self.kv.bucket.rev, rev)

    def test_the_cap_never_drops_a_merged_event(self):
        merged = {"event_id": "m1", "name": "MERGED", "source": "github", "ticket": "7"}
        p = []
        merge_tick_run.add_event(p, merged)
        for i in range(merge_tick_run.KEEP):
            merge_tick_run.add_event(p, {"event_id": "c%d" % i, "name": "CI_RESULT", "source": "github"})
        self.assertIn(merged, p)
        self.assertEqual(len(p), merge_tick_run.KEEP + 1)      # the MERGED event is not counted by the cap

    def test_a_refused_merged_event_survives_a_full_pending_file(self):
        self.kv = fk.kvl({"7": krow(pr=99)})      # run 1: the KV refuses the row, the event stays
        rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertEqual(sum(e["name"] == "MERGED" for e in self.pending()), 1)
        p = self.pending()      # the next feed gives KEEP other events
        for i in range(merge_tick_run.KEEP):
            merge_tick_run.add_event(p, {"event_id": "c%d" % i, "name": "CI_RESULT", "source": "github"})
        self.put("merge-events.json", p)
        self.assertEqual(sum(e["name"] == "MERGED" for e in p), 1)
        self.kv = fk.kvl({"7": krow(pr=11)})      # the row can take the merge now
        self.put("poll.json", {"last_id": 99999})
        self.fetch = Fake([], per_page=30)
        rc, out = self.run_it()
        self.assertIn("written=1", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)

    def test_the_cap_drops_the_oldest_other_events(self):
        p = []
        for i in range(505):
            merge_tick_run.add_event(p, {"event_id": "c%d" % i, "name": "CI_RESULT", "source": "github"})
        self.assertEqual((len(p), p[0]["event_id"]), (500, "c5"))
        p = []
        added = []
        for i in range(505):
            e = {"event_id": "c%d" % i, "name": "CI_RESULT", "source": "github"}
            merge_tick_run.add_event(p, e)
            added.append(e)
            if i in (100, 200, 300):
                m = {"event_id": "m%d" % i, "name": "MERGED", "source": "github", "ticket": str(i)}
                merge_tick_run.add_event(p, m)
                added.append(m)
        self.assertEqual(len(p), 503)
        others = [e for e in p if e["name"] != "MERGED"]
        self.assertEqual((len(others), others[0]["event_id"]), (500, "c5"))
        self.assertEqual(p, [e for e in added if e in p])      # the order added is kept

    def test_the_install_document_says_merged_is_never_capped(self):
        doc = (Path(HERE).parents[1] / "docs" / "merge-tick-install.md").read_text()
        self.assertRegex(doc, r"(?i)limit of 500[^\n]*does not count[^\n]*MERGED")

    def test_no_send_flag_is_dry_and_a_stray_file_does_nothing(self):
        rc, out = self.run_it(["--status-field", str(FIELD)])
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("board sweep dry-run orders=1 sent=0", out)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.again()
        Path(self.sd, "merge-tick.send").write_text("")      # a stray file of that name is not read: still dry, still exit 0, merges recorded
        rc, out = self.run_it(["--status-field", str(FIELD)])
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("board sweep dry-run orders=1 sent=0", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)
        rc, out = self.run_it()      # (a) no --send and no --status-field: not refused, exit 0
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.client.calls, [])
        self.assertEqual(merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--no-such-flag", "x"], out=lambda x: None), 1)      # an unknown flag: argparse refuses

    def send_back(self, stage, sub):
        row = self.kv.bucket.row("7")
        row["stage"] = stage
        row.pop("sub_state", None)
        if sub:
            row["sub_state"] = sub
        self.kv.bucket.rev += 1
        self.kv.bucket.d["7"] = (json.dumps(row).encode(), self.kv.bucket.rev)

    def test_a_row_sent_back_after_its_merge_is_not_written_merged_again(self):
        for stage, sub in ((4, "rework"), (2, None)):      # rework in Ready to Merge (engine 4: the table takes it to 5), and plain stage 2 (engine 2)
            with self.subTest(stage=stage):
                self.kv = fk.kvl({"7": krow(pr=11)})      # stage 4 row
                self.again()
                rc, out = self.run_it()      # the MERGED event is recorded
                self.assertIn("written=1", out)
                self.assertEqual(self.kv.bucket.row("7")["stage"], 5)
                self.send_back(stage, sub)      # rework by hand
                before = self.kv.bucket.row("7")
                rc, out = self.run_it(fetch=Fake([], per_page=30))      # the next hour: the feed has nothing new
                self.assertEqual(rc, 0, out)
                self.assertIn("written=0", out)
                self.assertEqual(self.kv.bucket.row("7"), before)      # not Merged again
                self.assertEqual(self.pending(), [])
                rc, out = self.run_it(fetch=Fake([], per_page=30))
                self.assertEqual((rc, self.kv.bucket.row("7")), (0, before))

    def test_a_hand_merge_event_for_a_row_merged_without_a_merge_sha_is_dropped_and_not_written_after_a_send_back(self):
        base = {"source": "github", "actor": "m", "time": "2026-12-01T10:00:00+00:00", "result": "pass", "outside_pipeline": True}
        hand = dict(base, event_id="h1", name="MERGED", ticket="7", pr=11, evidence=SHA8, source_id="a", head_sha="%040x" % 7)
        self.kv = fk.kvl({"7": krow(stage=5, sub=None, pr=11)})      # merged (KV 5), no gh_state.merge_sha
        self.put("merge-events.json", [hand])
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertIn("written=0", out)
        self.assertEqual(self.pending(), [])      # the row is merged: the event is dropped though no merge sha is on the row
        self.send_back(2, None)
        before = self.kv.bucket.row("7")
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertIn("written=0", out)
        self.assertEqual(self.kv.bucket.row("7"), before)

    def test_a_hand_merge_event_for_a_row_merged_and_sent_back_to_2_is_dropped_and_writes_nothing_the_second_time(self):
        """row 1886 marker A: the row's merge_event marker (never cleared) says the event was recorded, at stage 2 too."""
        base = {"source": "github", "actor": "m", "time": "2026-12-01T10:00:00+00:00", "result": "pass", "outside_pipeline": True}
        hand = dict(base, event_id="h1", name="MERGED", ticket="7", pr=11, evidence=SHA8, source_id="a", head_sha="%040x" % 7)
        self.kv = fk.kvl({"7": krow(stage=2, sub=None, pr=11)})      # no merge sha on the row: the hand merge writes it
        self.put("merge-events.json", [hand])
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertIn("written=1", out)
        self.assertEqual((self.kv.bucket.row("7")["stage"], self.pending()), (5, []))
        self.send_back(2, None)
        before = self.kv.bucket.row("7")
        self.assertEqual(before["merge_event"]["pr"], 11)
        self.put("merge-events.json", [hand])      # the same event offered again
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertIn("written=0", out)
        self.assertEqual((self.kv.bucket.row("7"), self.pending()), (before, []))
        # prune alone: the marker equals the event at stage 2
        done = merge_tick_run.merge_event.kv_done(self.kv.rows())
        self.assertEqual(merge_tick_run.prune([hand], done, ()), [])
        self.assertEqual(merge_tick_run.prune([dict(hand, pr=12)], done, ()), [dict(hand, pr=12)])      # a different pr is a new identity: kept

    def test_the_pending_file_keeps_only_what_the_kv_did_not_take(self):
        sha = lambda n: "%040x" % n      # noqa: E731
        base = {"source": "github", "actor": "m", "time": "2026-12-01T10:00:00+00:00", "result": "pass", "outside_pipeline": False}
        done = dict(base, event_id="m1", name="MERGED", ticket="7", pr=11, evidence=SHA8, source_id="a", head_sha=sha(7))
        undone = dict(base, event_id="m2", name="MERGED", ticket="9", pr=12, evidence=sha(9), source_id="b", head_sha=sha(10))      # no KV row for ticket 9: not taken
        ci_done, ci_undone, ci_early = (dict(base, event_id=i, name="CI_RESULT", head_sha=h, check="c") for i, h in (("c1", sha(7)), ("c2", sha(10)), ("c3", sha(99))))
        other = {"event_id": "o1", "name": "RELEASE_PUBLISHED", "source": "github"}
        self.put("merge-events.json", [done, undone, ci_done, ci_undone, ci_early, other])
        rc, out = self.run_it(fetch=Fake([], per_page=30))
        self.assertEqual(sorted(e["event_id"] for e in self.pending()), ["c2", "c3", "m2"])      # recorded merge, its CI and the unread event name go; the untaken merge, its CI and a CI that may be early stay
        self.assertEqual(rc, 2)
        rc, out = self.run_it(fetch=Fake([], per_page=30))      # nothing changes on the next run
        self.assertEqual(sorted(e["event_id"] for e in self.pending()), ["c2", "c3", "m2"])

    def test_a_kv_that_cannot_be_read_after_the_tick_drops_nothing(self):
        rc, out = self.run_it()
        self.again()
        self.kv = fk.kvl({"7": krow(pr=11)})
        real = merge_tick_run.merge_event.kv_done
        calls = []

        def flaky(rows):
            calls.append(1)
            if len(calls) > 1:      # the tick's own read works, the one after it fails
                raise RuntimeError("kv gone")
            return real(rows)
        with mock.patch.object(merge_tick_run.merge_event, "kv_done", flaky):
            rc, out = self.run_it()
        self.assertEqual(sum(e["name"] == "MERGED" for e in self.pending()), 1)

    def test_with_send_an_old_board_items_file_skips_the_sweep_and_a_fresh_one_does_not(self):
        board = os.path.join(self.sd, "items.json")
        now = datetime.datetime.now(merge_tick_run.DUBAI)
        os.utime(board, (now.timestamp() - 91 * 60,) * 2)
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)], now=now)
        self.assertEqual((rc, self.client.calls), (2, []))
        self.assertIn("NOT CHECKED: board items file is 91 min old (max 90): sweep skipped, merges still recorded", out)
        self.assertIn("written=1", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)
        self.assertNotIn("board sweep", out)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.again()
        os.utime(board, (now.timestamp() - 90 * 60,) * 2)      # exactly the max is still fresh
        rc, out = self.run_it(["--send", "--status-field", str(FIELD)], now=now)
        self.assertEqual((rc, len(self.client.calls)), (0, 1))
        self.assertIn("board sweep send orders=1 sent=1", out)
        self.kv = fk.kvl({"7": krow(pr=11)})
        self.again()
        os.utime(board, (now.timestamp() - 200 * 60,) * 2)      # a bigger flag lets the old file through
        rc, out = self.run_it(["--send", "--status-field", str(FIELD), "--max-board-age-min", "300"], now=now)
        self.assertEqual(rc, 0, out)
        self.assertEqual(merge_tick_run.main(["--repo", PLAN, "--state-dir", self.sd, "--max-board-age-min", "0"], out=lambda x: None), 1)

    def test_a_dry_sweep_reads_an_old_board_file_and_prints_its_age(self):
        board = os.path.join(self.sd, "items.json")
        now = datetime.datetime.now(merge_tick_run.DUBAI)
        os.utime(board, (now.timestamp() - 30 * 24 * 60 * 60,) * 2)
        rc, out = self.run_it(now=now)
        self.assertEqual((rc, self.client.calls), (0, []))
        self.assertIn("board items file is 43200 min old (dry sweep, no max applied)", out)
        self.assertIn("board sweep dry-run orders=1 sent=0", out)

    def test_no_text_about_a_file_switch_is_left_in_the_runner(self):
        text = Path(merge_tick_run.__file__).read_text()
        self.assertEqual([ln for ln in text.splitlines() if re.search(r"send.fil[e]|SEND_BY_FIL[E]", ln, re.I)], [])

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
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)
        self.assertEqual(len(self.fetch.calls) > 0, True)      # it did poll

    def test_a_send_with_an_empty_or_missing_options_file_records_merges_and_skips_the_sweep(self):
        for opts in ({}, "[1]", None):
            self.kv = fk.kvl({"7": krow(pr=11)})
            self.again()
            if opts is None:
                os.remove(os.path.join(self.sd, "board-options.json"))
            else:
                self.put("board-options.json", opts)
            rc, out = self.run_it(["--send", "--status-field", str(FIELD)])
            self.assertEqual((rc, self.client.calls), (2, []), out)
            self.assertIn("REFUSED: sweep not sent", out)
            self.assertIn("written=1", out)
            self.assertEqual(self.kv.bucket.row("7")["stage"], 5)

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

        def boom(argv, fetch=None, out=print):
            raise RuntimeError("boom")
        with mock.patch.object(merge_tick_run.poll_events, "main", boom):
            rc, out = self.run_it()
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: poll crashed (RuntimeError)", out)
        self.assertEqual(self.pending(), [])      # recorded, so dropped
        self.assertIn("written=1", out)
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)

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
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)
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
        self.assertEqual(self.kv.bucket.row("7")["stage"], 5)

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
        self.assertEqual((rc, lines), (0, ["# once, by hand, before installing the line below: mkdir -p /l", "2-57/5 * * * * flock -n /s/merge-tick.cron.lock timeout -k 10 600 python3 /c/tools/merge_tick_run.py --repo o/r --state-dir /s >> /l/merge-tick.out 2>&1 || echo \"NOT CHECKED: merge-tick did not run or did not finish (lock held, timeout or error)\" >> /l/merge-tick.out"]))
        self.assertNotIn("--send", lines[1])
        lines.clear()
        merge_tick_run.main(["--print-cron", "--repo", "o/r", "--state-dir", "/s", "--checkout", "/c"], out=lines.append)      # default logs dir = STATE/logs, named in the mkdir comment
        self.assertTrue(lines[0].endswith("mkdir -p /s/logs") and ">> /s/logs/merge-tick.out 2>&1" in lines[1])
        lines.clear()
        self.assertEqual(sorted(os.listdir(self.sd)), before)
        self.assertEqual(merge_tick_run.main(["--bogus"], out=lines.append), 1)


if __name__ == "__main__":
    unittest.main()
