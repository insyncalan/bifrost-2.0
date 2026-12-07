"""Row 2209: feed_events --kv --apply --live-flag FILE, the live intake with an explicit allow-list (a FLOOR, the label Bifrost 2.0, merged PRs of the code repo).
Fakes only (the recording guard, stub KVLedger, fake events.list and Dum-E send of test_g11_feed_intake); tmp dirs; nothing live, no network."""
import json
import os
import re
import sys
import unittest
from unittest import mock

import test_g11_feed_intake as base
from test_g11_feed_intake import opened, reply, PLAN
import feed_events as fe

CODE = "insyncalan/bifrost-2.0"
LINE = re.compile(r"^feed live events=(\d+) writes=(\d+) skipped=(\d+)", re.M)


def merged_pr(i, n, repo=CODE):
    pr = {"number": n, "head": {"sha": "a" * 40, "ref": "row-%d" % n}, "title": "T", "body": "", "merged": True, "merged_by": {"login": "mergify[bot]"}, "merge_commit_sha": "b" * 40,
          "merged_at": "2026-12-07T04:00:00Z", "updated_at": "2026-12-07T04:00:00Z", "html_url": "https://github.com/%s/pull/%d" % (repo, n), "user": {"login": "x"}}
    return {"id": str(i), "type": "PullRequestEvent", "actor": {"login": "mergify[bot]"}, "repo": {"name": repo}, "payload": {"action": "closed", "pull_request": pr}}


def base_json(path):
    with open(path) as f:
        return json.load(f)


def base_write(path, text):
    with open(path, "w") as f:
        f.write(text)


class Live(base.Env):
    def setUp(self):
        super().setUp()
        os.environ.pop(fe.KILL_ENV, None)      # the legacy env switch is not what is tested here
        self.flag = os.path.join(self.d.name, "live.flag")
        self.merge_file = os.path.join(self.d.name, "merge-events.json")
        self.labels = {}      # ticket text -> label names the fake issue.get gives

    def set_flag(self, text="live\n"):
        with open(self.flag, "w") as f:
            f.write(text)

    def send(self, op, repo, target, *a, **k):
        self.ops.append(op)
        r = base.doc_reply(target)
        r["detail"]["_data"][str(target)]["labels"] = [{"name": n} for n in self.labels.get(str(target), ["Bifrost 2.0"])]
        return r

    def run_live(self, items, floor="10", last_id=1, fetch=None, send=None, extra=(), keep_state=False):
        if not keep_state:
            with open(self.state, "w") as f:
                json.dump({"last_id": last_id}, f)
        args = ["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, *(["--floor", floor] if floor else []), *extra]
        return self.run_main(args, fetch=fetch or self.fetch_of(items), send=send or self.send)

    def feed_lines(self, out):
        return [l for l in out.splitlines() if l.startswith("feed live ")]


class Tests(Live):
    def test_live_mode_writes_only_allow_listed_ids(self):
        self.set_flag()
        self.labels = {"13": ["bug"]}
        rc, out, err = self.run_live([opened(4, 13), opened(3, 5), opened(2, 12)])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(sorted(self.store), ["12"])
        self.assertEqual([c["key"] for c in self.kvl.guard.calls], ["12"])
        self.assertIn("ticket 5 below floor 10", out)
        self.assertIn("ticket 13 not labelled Bifrost 2.0", out)
        self.assertEqual(self.ops.count("issue.get"), 2)      # the floor ticket is not even read

    def test_a_new_issue_becomes_a_stage_0_row_once(self):
        self.set_flag()
        rc, out, err = self.run_live([opened(2, 12)])
        self.assertEqual(rc, 0, out + err)
        row = self.store["12"]
        self.assertEqual((row["stage"], row["stage_numbering"], row["by"]), (0, 2, "feed-intake"))
        self.assertEqual([(c["mode"], c["key"]) for c in self.kvl.guard.calls], [("create", "12")])
        rc, out, err = self.run_live([opened(2, 12)])      # the state is put back: the same event is read again
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(self.kvl.guard.calls), 1)
        self.assertEqual(LINE.search(out).groups(), ("1", "0", "1"))
        self.assertIn("ticket 12 exists", out)

    def test_an_unreadable_source_is_not_checked_and_nothing_is_written(self):
        self.set_flag()
        bad = {
            "unreadable": lambda repo, etag, page, per=None: None,
            "short page": lambda repo, etag, page, per=None: reply([opened(2, 12)], nxt=2),
            "count mismatch": lambda repo, etag, page, per=None: dict(reply([opened(2, 12)]), count=5),
        }
        for name, f in bad.items():
            rc, out, err = self.run_live([], fetch=f)
            self.assertEqual(rc, 2, name + out)
            self.assertIn("NOT CHECKED", out, name)
            self.assertNotIn("events=0 OK", out)
            self.assertEqual((self.store, self.kvl.guard.calls), ({}, []), name)
            self.assertEqual(base_json(self.state), {"last_id": 1}, name)

    def test_dry_is_the_default_and_the_flag_is_checked_each_run(self):
        os.mkdir(os.path.join(self.d.name, "adir"))
        os.symlink(os.path.join(self.d.name, "target"), os.path.join(self.d.name, "link"))
        base_write(os.path.join(self.d.name, "target"), "live\n")
        base_write(os.path.join(self.d.name, "empty"), "")
        for name in ("missing", "adir", "link", "empty"):
            self.flag = os.path.join(self.d.name, name)
            rc, out, err = self.run_live([opened(2, 12)], fetch=self.boom, send=self.boom)
            self.assertEqual((rc, out.strip()), (0, fe.FLAG_TEXT), name)
        self.assertEqual((self.ops, self.store), ([], {}))
        self.flag = os.path.join(self.d.name, "live.flag")
        self.set_flag()
        rc, out, err = self.run_live([opened(2, 12)])
        self.assertEqual((rc, sorted(self.store)), (0, ["12"]), out)
        os.remove(self.flag)      # removing the file stops the writes at the next run
        rc, out, err = self.run_live([opened(3, 14)])
        self.assertEqual((rc, out.strip(), sorted(self.store)), (0, fe.FLAG_TEXT, ["12"]))

    def test_each_run_logs_one_line_and_zero_events_from_a_full_source_is_not_checked(self):
        self.set_flag()
        rc, out, err = self.run_live([opened(2, 12)])
        self.assertEqual(len(self.feed_lines(out)), 1, out)
        self.assertEqual(LINE.search(out).groups(), ("1", "1", "0"))
        watch = {"id": "9", "type": "WatchEvent", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "started"}}
        rc, out, err = self.run_live([watch, dict(watch, id="8")])
        self.assertEqual(rc, 2, out)
        self.assertEqual(len(self.feed_lines(out)), 1, out)
        self.assertIn("NOT CHECKED: events=0 from a source with 2 new items", out)
        self.assertEqual(len(self.kvl.guard.calls), 1)

    def test_an_empty_allow_list_writes_nothing_and_old_numbers_are_skipped(self):
        self.set_flag()
        self.assertEqual(fe.FLOOR, 2196)      # Jarvis 07-12 07:15 named the floor
        old, fe.FLOOR = fe.FLOOR, None      # the empty list: no floor named
        try:
            rc, out, err = self.run_live([opened(2, 12)], floor=None, fetch=self.boom, send=self.boom)
        finally:
            fe.FLOOR = old
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: the allow-list is empty", out)
        self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []))
        rc, out, err = self.run_live([opened(2, 12)], floor="0", fetch=self.boom, send=self.boom)
        self.assertEqual((rc, self.store), (1, {}))
        rc, out, err = self.run_live([opened(2, 9)], floor="10")
        self.assertEqual((rc, self.store), (0, {}), out)
        self.assertIn("ticket 9 below floor 10", out)

    def test_a_merged_pr_event_is_written_and_no_row_is_moved(self):
        self.set_flag()
        self.store["7"] = {"stage": 2, "stage_numbering": 2}
        extra = ("--repo", CODE, "--merge-events", self.merge_file)
        rc, out, err = self.run_live([merged_pr(2, 31)], extra=extra)
        self.assertEqual(rc, 0, out + err)
        evs = base_json(self.merge_file)
        self.assertEqual([(e["name"], e["pr"]) for e in evs], [("MERGED", 31)])
        self.assertEqual((self.kvl.guard.calls, self.store), ([], {"7": {"stage": 2, "stage_numbering": 2}}))
        self.assertIn("writes=1", out)
        rc, out, err = self.run_live([merged_pr(2, 31)], extra=extra)      # read again: not added twice
        self.assertEqual(len(base_json(self.merge_file)), 1)
        self.assertIn("writes=0", out)
        os.remove(self.merge_file)      # a PR of a repo that is not on the source set is skipped and named
        rc, out, err = self.run_live([merged_pr(2, 32, repo="someone/else")], extra=("--repo", "someone/else", "--merge-events", self.merge_file))
        self.assertFalse(os.path.exists(self.merge_file))
        self.assertIn("is not on the source set", out)


if __name__ == "__main__":
    unittest.main()
