"""Row 2209: feed_events --kv --apply --live-flag FILE, the live intake with an explicit allow-list (a FLOOR, the label Bifrost 2.0, merged PRs of the code repo).
Fakes only (the recording guard, stub KVLedger, fake events.list and Dum-E send of test_g11_feed_intake); tmp dirs; nothing live, no network."""
import contextlib
import io
import json
import os
import re
import sys
import time
import unittest
from unittest import mock

import test_g11_feed_intake as base
import dume_create_fake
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
        self.stored = {}      # ticket text -> the stored copy the stub store reader gives (default: unreadable); never the real dume_store.py, never NATS
        self.reads = []
        self.store_reader = self._read_store

    def _read_store(self, t):
        self.reads.append(str(t))
        v = self.stored.get(str(t))
        if isinstance(v, Exception):
            raise v
        return v

    def run_main(self, args, fetch=None, send=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=fetch, send=dume_create_fake.wrap(send, self.kvl) if send else send, store_reader=self.store_reader)
        return rc, out.getvalue(), err.getvalue()

    def entry_config(self):
        return dume_create_fake.label_config(self.d.name)      # row 2261: the label gate of these tests is now a config value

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
        args = ["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, *(["--floor", floor] if floor else []), *extra, *([] if "--entry-config" in extra else ["--entry-config", self.entry_config()])]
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
        watch = {"id": "9", "type": "MemberEvent", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "started"}}
        rc, out, err = self.run_live([watch, dict(watch, id="8")])
        self.assertEqual(rc, 2, out)
        self.assertEqual(len(self.feed_lines(out)), 1, out)
        self.assertIn("NOT CHECKED: events=0 from a source with 2 new items", out)
        self.assertEqual(len(self.kvl.guard.calls), 1)
        self.assertEqual(base_json(self.state), {"last_id": 1})      # the poll state is NOT saved: the 2 events are read again, none lost

    def test_a_gap_in_events_list_keeps_the_poll_state(self):
        self.set_flag()

        def fetch(repo, etag, page, per=None):
            n = page or 1
            items = [opened(1000 + n * 30 + i, 5) for i in range(30)]
            items = [i for sub in items for i in (sub if isinstance(sub, list) else [sub])]
            return {"status": 200, "items": items, "next_page": n + 1, "count": len(items), "etag": "e%d" % n}
        rc, out, err = self.run_live([], fetch=fetch)
        self.assertIn("events.list gap", out + err)
        self.assertEqual(base_json(self.state), {"last_id": 1}, out)      # not saved: the events between the polls are read again

    def test_an_empty_allow_list_writes_nothing_and_old_numbers_are_skipped(self):
        self.set_flag()
        # row 2261 (R4): the old `assertEqual(fe.FLOOR, 2196)` and the fe.FLOOR swap cannot pass: the ticket removed FLOOR from code (the floor is a config value); the rest of the old test is kept as it was
        self.assertFalse(hasattr(fe, "FLOOR") or hasattr(fe, "LABEL"))
        rc, out, err = self.run_live([opened(2, 12)], floor=None, fetch=self.boom, send=self.boom, extra=("--entry-config", self.empty_entry()))      # the empty list: no floor named
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: the allow-list is empty", out)
        self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []))
        rc, out, err = self.run_live([opened(2, 12)], floor="0", fetch=self.boom, send=self.boom)
        self.assertEqual((rc, self.store), (1, {}))
        rc, out, err = self.run_live([opened(2, 9)], floor="10")
        self.assertEqual((rc, self.store), (0, {}), out)
        self.assertIn("ticket 9 below floor 10", out)

    def empty_entry(self):
        p = os.path.join(self.d.name, "empty-entry.json")
        base_write(p, json.dumps({"labels": ["Bifrost 2.0"]}))      # labels but no min_number
        return p

    def test_row_2261_no_entry_config_and_no_floor_is_not_checked_and_an_unreadable_config_too(self):
        self.set_flag()
        base_write(self.state, json.dumps({"last_id": 1}))
        rc, out, err = self.run_main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag], fetch=self.boom, send=self.boom)      # no --entry-config, no --floor
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: the allow-list is empty", out)
        self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []))
        for extra in (("--entry-config", self.empty_entry()),):      # a missing entry rule never enters every new issue
            rc, out, err = self.run_live([opened(2, 12)], floor=None, fetch=self.boom, send=self.boom, extra=extra)
            self.assertEqual(rc, 2, out)
            self.assertIn("NOT CHECKED: the allow-list is empty", out)
            self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []))
        bad = os.path.join(self.d.name, "bad-entry.json")
        base_write(bad, "[1]")
        rc, out, err = self.run_live([opened(2, 12)], floor=None, fetch=self.boom, send=self.boom, extra=("--entry-config", bad))      # an unreadable entry rule: nothing polled
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: the --entry-config file is not an object", out)
        self.assertEqual((self.ops, self.store, self.kvl.guard.calls), ([], {}, []))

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



def popped_send(test, op, repo, target, *a, **k):
    """issue.get as the real consumer sends it: _data popped, only the summary row (title) is left."""
    test.ops.append(op)
    return {"status": "done", "detail": {"rows": [{"row": int(target), "title": "Title of %s" % target, "comments": 0, "body_sha": "abc"}]}}


def stored_doc(t, labels=("Bifrost 2.0",), **kw):
    d = {"row": int(t), "repo": PLAN, "title": "Title of %s" % t, "state": "open", "labels": list(labels), "body": "x", "comments": [], "fetched_at": time.time() + 60, "body_sha": "abc"}
    d.update(kw)
    return d


class StoredLabels(Live):
    def go(self, t=12, **kw):
        self.set_flag()
        return self.run_live([opened(2, t)], send=lambda *a, **k: popped_send(self, *a, **k), **kw)

    def test_labels_from_the_stored_copy_only_write_the_stage_0_row(self):
        self.stored["12"] = stored_doc(12)
        rc, out, err = self.go()
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(self.store["12"]["stage"], 0)
        self.assertEqual(self.reads, ["12"])
        self.assertEqual(self.store["12"]["title"], "Title of 12")

    def test_stored_labels_may_be_name_dicts(self):
        self.stored["12"] = stored_doc(12, labels=[{"name": "Bifrost 2.0"}])
        rc, out, err = self.go()
        self.assertEqual((rc, sorted(self.store)), (0, ["12"]), out + err)

    def test_stored_copy_of_another_row_is_not_checked(self):
        self.stored["12"] = stored_doc(13)
        rc, out, err = self.go()
        self.assertEqual(rc, 2)
        self.assertEqual(self.store, {})
        self.assertIn("NOT CHECKED: ticket 12", out)

    def test_row_must_be_ascii_digits_equal_to_the_ticket(self):
        for bad in ("012", "1\u0662", " 12", True, None, 12.0, [12]):
            with self.subTest(row=bad):
                self.store.clear()
                self.stored["12"] = stored_doc(12, row=bad)
                rc, out, err = self.go()
                self.assertEqual((rc, self.store), (2, {}), out + err)

    def test_stale_fetched_at_is_not_checked(self):
        self.stored["12"] = stored_doc(12, fetched_at=time.time() - 3600)
        rc, out, err = self.go()
        self.assertEqual((rc, self.store), (2, {}), out + err)

    def test_non_numeric_fetched_at_is_not_checked(self):
        self.stored["12"] = stored_doc(12, fetched_at="soon")
        rc, out, err = self.go()
        self.assertEqual((rc, self.store), (2, {}), out + err)

    def test_a_stored_copy_without_a_usable_fetched_at_is_not_trusted(self):
        for bad in ("missing", float("nan"), float("inf"), float("-inf"), 0, "1796612550", True, None, time.time() + 10 ** 6):
            d = stored_doc(12)
            if bad == "missing":
                del d["fetched_at"]
            else:
                d["fetched_at"] = bad
            self.stored["12"] = d
            rc, out, err = self.go()
            self.assertEqual((rc, self.store), (2, {}), "%r: %s%s" % (bad, out, err))

    def test_stored_labels_without_the_label_are_skipped_and_named(self):
        self.stored["12"] = stored_doc(12, labels=["bug", "Bifrost 2.0 later"])
        rc, out, err = self.go()
        self.assertEqual((rc, self.store), (0, {}), out + err)
        self.assertIn("ticket 12 not labelled Bifrost 2.0", out)

    def test_unreadable_store_is_not_checked_and_writes_nothing(self):
        for v in (None, "text", [], {"row": 12}, {"row": 12, "labels": [1]}, {"row": 12, "labels": "Bifrost 2.0"}, RuntimeError("boom")):
            with self.subTest(v=v):
                self.stored["12"] = v
                rc, out, err = self.go()
                self.assertEqual((rc, self.store, self.kvl.guard.calls), (2, {}, []), out + err)
                self.assertIn("NOT CHECKED: ticket 12", out)

    def test_data_path_still_works_when_the_store_is_unreadable(self):
        self.set_flag()
        rc, out, err = self.run_live([opened(2, 12)])      # the Live.send reply carries _data labels; the store gives None
        self.assertEqual((rc, sorted(self.store)), (0, ["12"]), out + err)
        self.assertEqual(self.reads, ["12"])

    def test_failed_issue_get_does_not_read_the_store(self):
        self.set_flag()
        rc, out, err = self.run_live([opened(2, 12)], send=lambda op, *a, **k: {"status": "error"})
        self.assertEqual((rc, self.reads), (2, []), out + err)


class DefaultReader(unittest.TestCase):
    def test_hostile_store_output_is_none(self):
        import subprocess
        def run(r):
            with mock.patch.object(fe.os.path, "isfile", return_value=True), mock.patch.object(fe.subprocess, "run", side_effect=r if isinstance(r, Exception) else None, return_value=None if isinstance(r, Exception) else r):
                return fe.default_store_reader(12)
        ok = lambda out, rc=0: mock.Mock(returncode=rc, stdout=out)
        self.assertEqual(run(ok('{"row": 12}')), {"row": 12})
        self.assertIsNone(run(ok('{"row": 12}', rc=1)))
        self.assertIsNone(run(ok(b'{"row": 12}')))
        self.assertIsNone(run(ok("not json")))
        self.assertIsNone(run(ok("[1]")))
        self.assertIsNone(run(ok("[" * 100000)))
        self.assertIsNone(run(ok(" " * (fe.MAX_DOC_BYTES + 1))))
        self.assertIsNone(run(subprocess.TimeoutExpired("x", 120)))
        self.assertIsNone(run(OSError("x")))

    def test_uses_sys_executable_get_and_timeout(self):
        with mock.patch.object(fe.os.path, "isfile", return_value=True), mock.patch.object(fe.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="{}")) as m:
            fe.default_store_reader(12)
        args, kw = m.call_args
        self.assertEqual((args[0][0], args[0][2:], kw["timeout"]), (sys.executable, ["get", "12"], 120))

    def test_missing_store_file_is_none(self):
        with mock.patch.dict(os.environ, {"BIFROST_WO": "/nonexistent-wo"}):
            self.assertIsNone(fe.default_store_reader(12))


if __name__ == "__main__":
    unittest.main()
