"""Row 1890 piece B: tools/release_tick.py --kv --cut --state --send --apply is the live writer of release_driver.drive_release on the KV.
A fake bucket and a fake guard stand in for the live KV (nothing is opened for real, no git, no GitHub): the rows move only through KVLedger.move (one guarded write each),
the publish request, the filing and the alert are only appended to the send file for the head."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, release_driver  # noqa: E402
import release_tick as rt  # noqa: E402
import ready_fix_tick  # noqa: E402  # row 2361: the apply path loads the dume client
from fake_stage_sender import FakeStageSender  # noqa: E402

SHA1, SHA2, SHA3, TAG = "a" * 40, "b" * 40, "c" * 40, "v2.0.1"
CUT = {"tag": TAG, "ubuntu": "pass", "macos": "pass", "published": False, "skipped": False, "actor": "bot", "when": "2026-12-01T00:00:00+04:00"}


def row(stage=5, sha=SHA1, **kw):
    r = {"stage": stage, "stage_numbering": 2, **kw}
    if sha is not None:
        r["gh_state"] = {"merge_sha": sha}
    return r


class Entry:
    def __init__(self, v, rev):
        self.value, self.revision = json.dumps(v).encode(), rev


class Bucket:
    def __init__(self, rows):
        self.rows, self.rev = {str(k): v for k, v in rows.items()}, 7

    async def keys(self):
        return list(self.rows)

    async def get(self, k):
        return Entry(self.rows[k], self.rev)


class Guard:
    """Records every write and applies it to the bucket, so a second run sees the moved row."""
    def __init__(self):
        self.writes = []

    async def write(self, b, key, new, **kw):
        self.writes.append((key, new, kw))
        b.rows[key] = new
        b.rev += 1
        return b.rev


class Git:
    """returncode by merge sha: 0 = in the tag, 1 = not in the tag."""
    def __init__(self, notin=()):
        self.notin, self.calls = set(notin), []

    def run(self, cmd, **kw):
        self.calls.append(cmd)
        return type("R", (), {"returncode": 1 if cmd[5] in self.notin else 0})()


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.state = os.path.join(self.d.name, "s.json")
        self.send = os.path.join(self.d.name, "send.jsonl")

    def cut(self, **kw):
        path = os.path.join(self.d.name, "cut.json")
        with open(path, "w") as f:
            json.dump({**CUT, **kw}, f)
        return path

    def kvl(self, rows):
        self.guard, self.bucket = Guard(), Bucket(rows)
        self.live = kv_ledger.KVLedger(self.bucket, self.guard, by="release-tick", stage_sender=FakeStageSender(self.bucket, self.guard))
        return self.live

    def reopen(self):
        """a new KVLedger over the same bucket and guard (the tool closes its ledger after each run)"""
        self.live = kv_ledger.KVLedger(self.bucket, self.guard, by="release-tick", stage_sender=FakeStageSender(self.bucket, self.guard))

    def apply(self, git=None, cut=None, extra=(), kvl=None):
        out, err = [], io.StringIO()
        kvl = kvl or self.live
        args = ["--kv", "--cut", cut or self.cut(), "--state", self.state, "--send", self.send, "--apply"] + list(extra)
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: kvl), mock.patch.object(ready_fix_tick, "load_dume", lambda *a, **k: (lambda *x, **y: {"status": "done"})), contextlib.redirect_stderr(err):
            rc = rt.main(args, out=out.append, git=git or Git())
        return rc, out, err.getvalue()

    def sent(self):
        if not os.path.exists(self.send):
            return []
        with open(self.send) as f:
            return [x for x in (json.loads(y) for y in f) if x["kind"] != "request"]

    def requests(self):
        if not os.path.exists(self.send):
            return []
        with open(self.send) as f:
            return [x["request"] for x in (json.loads(y) for y in f) if x["kind"] == "request"]

    def stages(self):
        return {k: v["stage"] for k, v in self.bucket.rows.items()}


class Events(Base):
    def test_gate_pass_moves_each_stage_5_row_to_6_and_a_shut_gate_moves_none(self):
        self.kvl({"1": row(5), "2": row(5, sha=SHA2), "3": row(3)})
        rc, out, err = self.apply()
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(self.stages(), {"1": 6, "2": 6, "3": 3})
        self.assertEqual([(k, kw["cmd"], kw["reason"], kw["mode"]) for k, new, kw in self.guard.writes],
                         [("1", "release-tick", "RELEASE_CHECK_PASSED " + TAG, "update"), ("2", "release-tick", "RELEASE_CHECK_PASSED " + TAG, "update")])
        self.assertTrue(all(kw["by"] == "release-tick" and isinstance(kw["last"], int) and kw["old"]["stage"] == 5 for k, new, kw in self.guard.writes))
        self.assertIn("moves=2", out[-1])
        for ubuntu in ("fail", None, ""):
            self.kvl({"1": row(5), "2": row(5, sha=SHA2)})
            git = Git()
            os.path.exists(self.state) and os.remove(self.state)
            rc, out, err = self.apply(git, cut=self.cut(ubuntu=ubuntu))
            self.assertEqual((self.guard.writes, self.stages(), git.calls), ([], {"1": 5, "2": 5}, []), ubuntu)
            self.assertIn("not_checked: 1 the Ubuntu gate did not pass: no event, no board move, no close", out)
            self.assertIn("moves=0", out[-1])

    def test_not_in_tag_and_no_sha_stay_at_5(self):
        self.kvl({"1": row(5), "2": row(5, sha=SHA2), "3": row(5, sha=None)})
        rc, out, err = self.apply(Git(notin=[SHA2]))
        self.assertEqual(self.stages(), {"1": 6, "2": 5, "3": 5})
        self.assertEqual([k for k, new, kw in self.guard.writes], ["1"])
        self.assertIn("DONE event: 2 RELEASE_CHECK_FAILED " + TAG, out)
        self.assertIn("NOT CHECKED: ticket 3: no merge sha", out)
        self.assertEqual(rc, 2)
        self.kvl({"1": row(5, sha=None), "2": row(5, sha=SHA2)})      # the only row in the tag has no sha, the other is not in the tag: no row moves
        os.remove(self.state)
        rc, out, err = self.apply(Git(notin=[SHA2]))
        self.assertEqual((self.guard.writes, self.stages()), ([], {"1": 5, "2": 5}))
        self.assertTrue(all("RELEASE_CHECK_PASSED" not in x for x in out), out)

    def test_rerun_writes_nothing(self):
        self.kvl({"1": row(5), "2": row(5, sha=SHA2)})
        git = Git(notin=[SHA2])
        rc, out, err = self.apply(git)
        first_writes, first_sent = len(self.guard.writes), self.sent()
        self.assertEqual((first_writes, len(first_sent)), (1, 1))      # the publish request is asked once
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual(st["done"], [["1", TAG], ["2", TAG]])
        self.assertEqual(st["decided"], [["publish", TAG]])
        self.reopen()
        rc, out, err = self.apply(git)      # same state file, same rows
        self.assertEqual((len(self.guard.writes), self.sent()), (first_writes, first_sent))
        self.assertIn("writes=0 moves=0 sent=0", out[-1])
        os.remove(self.state)      # state lost: the moved row is at Released and is not stage 5 any more, nothing is moved twice
        self.reopen()
        self.apply(git)
        self.assertEqual(len(self.guard.writes), first_writes)

    def test_a_row_that_left_merged_between_read_and_write_is_not_moved(self):
        kvl = self.kvl({"1": row(5)})
        with mock.patch.object(kvl, "get", lambda t: ({"stage": 3, "stage_numbering": 2}, 9)):
            rc, out, err = self.apply()
        self.assertEqual(self.guard.writes, [])
        self.assertIn("not_checked: 1 the event was not written: RuntimeError: the row is no longer at Merged, nothing written", out)
        with open(self.state) as f:
            self.assertEqual(json.load(f)["done"], [])      # a failed write is not marked done: taken again next run


class Items(Base):
    def test_publish_filing_and_alert_go_to_the_head_and_macos_never_blocks(self):
        self.kvl({"1": row(5)})
        rc, out, err = self.apply(cut=self.cut(macos="fail"))
        sent = self.sent()
        self.assertEqual([x["kind"] for x in sent], ["publish", "filing"])
        self.assertEqual(sent[0]["tag"], TAG)
        self.assertEqual((sent[1]["board_release"], sent[1]["release"], sent[1]["macos"]), ("Tech Debt - Priority", "none", "fail"))
        self.assertEqual(self.stages(), {"1": 6})      # the macOS failure blocked nothing
        self.assertEqual(len(self.guard.writes), 1)      # the only guarded write is the row: nothing else was executed
        self.assertIn("sent=2", out[-1])
        self.kvl({"1": row(5)})      # macOS not run (no result): filed as "not run"
        os.remove(self.state)
        os.remove(self.send)
        rc, out, err = self.apply(cut=self.cut(macos=None))
        self.assertEqual([(x["kind"], x.get("macos")) for x in self.sent()], [("publish", None), ("filing", "not run")])
        self.assertEqual(self.stages(), {"1": 6})
        self.kvl({"1": row(5)})      # macOS pass: no filing
        os.remove(self.state)
        os.remove(self.send)
        self.apply(cut=self.cut(macos="pass"))
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])
        self.kvl({"1": row(5)})      # a shut gate: one alert for the head, no publish, the row stays
        os.remove(self.state)
        os.remove(self.send)
        self.apply(cut=self.cut(ubuntu="fail"))
        al = self.sent()
        self.assertEqual([(x["kind"], x["reason"], x["to"]) for x in al], [("alert", "cut_failed", release_driver.TO)])
        self.assertEqual((self.stages(), self.guard.writes), ({"1": 5}, []))
        self.reopen()
        self.apply(cut=self.cut(ubuntu="fail"))      # the same cut again: the alert is not asked twice
        self.assertEqual(len(self.sent()), 1)

    def test_a_published_cut_asks_for_no_publish(self):
        self.kvl({"1": row(5)})
        self.apply(cut=self.cut(published=True))
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.stages(), {"1": 6})


class Cli(Base):
    def test_apply_needs_cut_state_and_the_send_file(self):
        def boom(*a, **k):
            raise AssertionError("opened")
        msg = "NOT CHECKED: --kv --apply needs --cut, --state and --send FILE, nothing opened"
        cut = self.cut()
        for args in (["--kv", "--apply", "--state", self.state, "--send", self.send],
                     ["--kv", "--apply", "--cut", cut, "--send", self.send],
                     ["--kv", "--apply", "--cut", cut, "--state", self.state],
                     ["--kv", "--apply", "--published", cut, "--state", self.state, "--send", self.send]):
            err = io.StringIO()
            with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
                rc = rt.main(args, out=boom)
            self.assertEqual((rc, err.getvalue().strip()), (2, msg), args)
        self.assertFalse(os.path.exists(self.state) or os.path.exists(self.send))
        err = io.StringIO()      # --send without --apply, and a cut without a read time, are refused too
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
            self.assertEqual(rt.main(["--kv", "--cut", cut, "--send", self.send], out=boom), 2)
        self.assertIn("--send is only used with --apply", err.getvalue())
        nowhen = self.cut(when=None)
        out = []
        with mock.patch.object(kv_ledger, "open_live", boom):
            rc = rt.main(["--kv", "--cut", nowhen, "--state", self.state, "--send", self.send, "--apply"], out=out.append)
        self.assertEqual((rc, out), (2, ["NOT CHECKED: the --cut file has no read time (when): nothing written"]))
        self.kvl({"1": row(5)})      # all three given: it runs, exit 0
        rc, out, err = self.apply()
        self.assertEqual((rc, self.stages()), (0, {"1": 6}))
        self.assertIn("release_cut kv applied", out[-1])

    def test_dry_is_the_default_and_writes_nothing(self):
        self.kvl({"1": row(5)})
        out = []
        with mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None, stage_sender=None: self.live):  # row 2361: open_live takes stage_sender
            rc = rt.main(["--kv", "--cut", self.cut(), "--state", self.state], out=out.append, git=Git())
        self.assertEqual((rc, self.guard.writes, os.path.exists(self.state), os.path.exists(self.send)), (0, [], False, False))
        self.assertIn("dry-run", out[-1])

    def test_a_failed_move_is_not_checked_listed_and_not_done(self):
        kvl = self.kvl({"1": row(5), "2": row(5, sha=SHA2)})

        async def write(b, key, new, **kw):
            if key == "1":
                raise RuntimeError("refused")
            return await Guard.write(self.guard, b, key, new, **kw)
        self.guard.write = write
        rc, out, err = self.apply()
        self.assertEqual(self.stages(), {"1": 5, "2": 6})
        self.assertTrue(any(x.startswith("not_checked: 1 the event was not written: RuntimeError") for x in out), out)
        self.assertEqual(rc, 1)
        with open(self.state) as f:
            self.assertEqual(json.load(f)["done"], [["2", TAG]])


class Decides(Base):
    def two(self):
        return self.kvl({"1": row(5), "2": row(5, sha=SHA2)})

    def test_a_failed_read_of_one_ticket_blocks_the_publish(self):
        kvl = self.two()
        real = kvl.get

        def get(t):
            if str(t) == "2":
                raise kv_ledger.NotChecked("NOT CHECKED: read of ticket 2 failed: X")
            return real(t)
        with mock.patch.object(kvl, "get", get):
            rc, out, err = self.apply()
        self.assertEqual(self.sent(), [])
        self.assertTrue(any("publish was not written: RuntimeError: publish not sent: 1 event writes not done" in x for x in out), out)
        with open(self.state) as f:
            st = json.load(f)
        self.assertNotIn(["publish", TAG], st["decided"])
        self.assertIn(rc, (1, 2))

    def test_a_row_with_a_changed_sha_or_left_merged_is_not_released(self):
        kvl = self.kvl({"1": row(5), "2": row(5, sha=SHA2)})
        real = kvl.get

        def get(t):
            r = real(t)
            if str(t) == "1":
                return {**r[0], "gh_state": {"merge_sha": SHA3}}, r[1]
            return r
        with mock.patch.object(kvl, "get", get):
            rc, out, err = self.apply()
        self.assertEqual(self.stages(), {"1": 5, "2": 6})
        self.assertTrue(any("merge sha of the row changed" in x for x in out), out)
        self.assertEqual(self.sent(), [])

    def test_a_refused_numbering_2_move_blocks_the_publish(self):
        kvl = self.two()

        async def write(b, key, new, **kw):
            raise kv_ledger.NotChecked("NOT CHECKED: numbering 2 refused")
        self.guard.write = write
        rc, out, err = self.apply()
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.stages(), {"1": 5, "2": 5})
        self.assertTrue(any("publish not sent: 2 event writes not done" in x for x in out), out)

    def test_a_publish_whose_write_fails_is_owed_and_sent_on_the_next_run(self):
        self.kvl({"1": row(5)})
        real = rt.append_send

        def boom(path, item):
            raise OSError("disk")
        with mock.patch.object(rt, "append_send", boom):
            rc, out, err = self.apply()
        self.assertEqual(rc, 2)
        self.assertEqual(self.stages(), {"1": 6})
        with open(self.state) as f:
            st = json.load(f)
        self.assertIn("publish", [x["kind"] for x in st["owed"]])
        self.assertNotIn(["publish", TAG], st["decided"])
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual([x["kind"] for x in self.sent()].count("publish"), 1)
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual(st["owed"], [])
        self.assertIn(["publish", TAG], st["decided"])

    def test_the_owed_item_is_sent_once(self):
        self.kvl({"1": row(5)})
        with mock.patch.object(rt, "append_send", mock.Mock(side_effect=OSError("disk"))):
            self.apply()
        for _ in range(3):
            self.reopen()
            self.apply()
        self.assertEqual([x["kind"] for x in self.sent()].count("publish"), 1)

    def test_a_still_failing_owed_send_stays_owed_and_exits_2(self):
        self.kvl({"1": row(5)})
        with mock.patch.object(rt, "append_send", mock.Mock(side_effect=OSError("disk"))):
            self.apply()
            self.reopen()
            rc, out, err = self.apply()
        self.assertEqual(rc, 2)
        self.assertTrue(any("NOT SENT publish" in x for x in out), out)
        with open(self.state) as f:
            self.assertTrue(json.load(f)["owed"])

    def unreadable(self, bad="2"):
        real = self.bucket.get
        state = {"on": True}

        async def get(k):
            if state["on"] and k == bad:
                raise RuntimeError("boom")
            return await real(k)
        self.bucket.get = get
        return state

    def test_a_ticket_unreadable_in_the_first_read_blocks_the_publish_and_it_is_kept(self):
        self.two()
        st = self.unreadable()
        rc, out, err = self.apply()
        self.assertEqual((rc, self.sent(), self.stages()["1"]), (2, [], 6))
        with open(self.state) as f:
            s1 = json.load(f)
        self.assertEqual([(x["kind"], x.get("blocked")) for x in s1["owed"] if x["kind"] != "request"], [("publish", True)])
        st["on"] = False
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])
        self.assertEqual(self.stages(), {"1": 6, "2": 6})
        with open(self.state) as f:
            s2 = json.load(f)
        self.assertEqual(s2["owed"], [])
        self.assertIn(["publish", TAG], s2["decided"])
        self.reopen()
        self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])

    def test_a_blocked_publish_is_sent_when_the_blocking_row_left_merged_between_runs(self):
        self.two()
        self.unreadable()
        self.apply()
        self.assertEqual(self.sent(), [])
        self.bucket.get = type(self.bucket).get.__get__(self.bucket)
        self.bucket.rows["2"] = row(6, sha=SHA2)
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])
        self.assertFalse(any("NOT CHECKED" in x for x in out if "owed" in x), out)

    def test_a_blocked_publish_stays_blocked_while_the_first_read_is_not_clean(self):
        self.two()
        self.unreadable()
        self.apply()
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual((rc, self.sent()), (2, []))
        with open(self.state) as f:
            self.assertEqual([x["kind"] for x in json.load(f)["owed"] if x["kind"] != "request"], ["publish"])

    def test_the_three_requests_are_sent_after_a_move_and_once_only(self):
        self.kvl({"1": row(5)})
        rc, out, err = self.apply()
        want = [{"kind": "board", "ticket": "1", "field": "release", "value": TAG}, {"kind": "board", "ticket": "1", "field": "status", "value": release_driver.RELEASED},
                {"kind": "issue_close", "ticket": "1", "tag": TAG, "comment": "Released in %s." % TAG}]
        self.assertEqual(self.requests(), want)
        self.assertEqual(sum(1 for x in out if x.startswith("SENT request:")), 3)
        self.assertIn("requests=3", out[-1])
        self.reopen()
        self.apply()
        self.assertEqual(self.requests(), want)
        os.remove(self.state)
        self.reopen()
        self.apply()
        self.assertEqual(self.requests(), want)

    def test_requests_whose_append_fails_are_owed_not_sent_and_sent_next_run(self):
        self.kvl({"1": row(5)})
        real = rt.append_send

        def only_requests_fail(path, items):
            if isinstance(items, list):
                raise OSError("disk")
            return real(path, items)
        with mock.patch.object(rt, "append_send", only_requests_fail):
            rc, out, err = self.apply()
        self.assertEqual(rc, 2)
        self.assertEqual(self.requests(), [])
        self.assertEqual(sum(1 for x in out if "NOT SENT request:" in x), 3)
        self.assertFalse(any(x.startswith("SENT request:") for x in out))
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual(len(self.requests()), 3)
        self.reopen()
        self.apply()
        self.assertEqual(len(self.requests()), 3)
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual(st["owed"], [])
        self.assertIn(["request", "1", TAG], st["requests_sent"])

    def test_no_requests_for_a_row_whose_move_failed(self):
        self.two()

        async def write(b, key, new, **kw):
            if key == "1":
                raise RuntimeError("refused")
            return await Guard.write(self.guard, b, key, new, **kw)
        self.guard.write = write
        self.apply()
        self.assertEqual({r["ticket"] for r in self.requests()}, {"2"})

    def held_state(self):
        """run 1: ticket 2 unreadable, ticket 1 moved, the publish is kept owed as blocked; returns the switch that makes ticket 2 readable again"""
        self.two()
        st = self.unreadable()
        self.apply()
        self.assertEqual(self.sent(), [])
        st["on"] = False
        self.reopen()
        return st

    def owed_publish(self):
        with open(self.state) as f:
            return [x for x in json.load(f)["owed"] if x["kind"] == "publish"]

    def test_a_blocked_publish_is_not_sent_when_the_next_ubuntu_gate_fails(self):
        self.held_state()
        rc, out, err = self.apply(cut=self.cut(ubuntu="fail"))
        self.assertEqual(self.sent(), [{"kind": "alert", "reason": "cut_failed", "tag": TAG, "to": release_driver.TO, "text": self.sent()[0]["text"]}])
        self.assertEqual(len(self.owed_publish()), 1)
        self.assertEqual(rc, 2)
        self.assertTrue(any("is held, not sent" in x for x in out), out)
        self.reopen()
        rc, out, err = self.apply()      # the next clean run with a passing gate sends it
        self.assertEqual([x["kind"] for x in self.sent()].count("publish"), 1)

    def test_a_blocked_publish_is_not_sent_when_the_in_tag_check_is_not_gathered(self):
        self.held_state()

        class Bad:
            def run(self, cmd, **kw):
                return type("R", (), {"returncode": 128})()
        rc, out, err = self.apply(git=Bad())
        self.assertEqual([x for x in self.sent() if x["kind"] == "publish"], [])
        self.assertEqual(len(self.owed_publish()), 1)
        self.assertEqual(rc, 2)
        self.reopen()
        self.apply()
        self.assertEqual([x["kind"] for x in self.sent()].count("publish"), 1)

    def test_an_owed_item_of_another_tag_stays_owed(self):
        st = self.held_state()
        st["on"] = True      # the read of the later cut is not clean: the older tag's line stays owed
        rc, out, err = self.apply(cut=self.cut(tag="v2.0.2"))
        self.assertEqual([x for x in self.sent() if x["kind"] == "publish" and x["tag"] == TAG], [])
        self.assertEqual([x["tag"] for x in self.owed_publish()], [TAG])
        self.assertTrue(any("is held, not sent: the read of this run is not clean" in x for x in out), out)
        st["on"] = False
        self.reopen()
        self.apply(cut=self.cut(tag="v2.0.2"))      # a clean read of a later tag sends the older tag's line once: a later tag never holds it
        self.assertEqual([x["tag"] for x in self.sent() if x["kind"] == "publish" and x["tag"] == TAG], [TAG])
        self.assertEqual(self.owed_publish(), [])

    def test_an_unwritable_send_gives_one_publish_line_and_one_owed_entry(self):
        self.kvl({"1": row(5)})
        with open(self.state, "w") as f:
            json.dump({"done": [], "moved": [], "decided": [], "owed": [{"kind": "publish", "tag": TAG}]}, f)
        real = rt.append_send

        tries = []

        def no_publish(path, items):
            if any(x["kind"] == "publish" for x in (items if isinstance(items, list) else [items])):
                tries.append(1)
            if any(x["kind"] != "request" for x in (items if isinstance(items, list) else [items])):
                raise OSError("disk")
            return real(path, items)
        with mock.patch.object(rt, "append_send", no_publish):
            rc, out, err = self.apply()
        self.assertEqual(rc, 2)
        self.assertEqual(sum(1 for x in out if "NOT SENT publish" in x), 1, out)
        self.assertEqual(len(tries), 1)      # no second attempt for the same publish in one run
        self.assertEqual(len(self.owed_publish()), 1)
        self.assertEqual(self.sent(), [])
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])
        self.assertEqual(self.owed_publish(), [])
        self.reopen()
        self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])

    def test_a_publish_blocked_by_a_no_sha_row_is_kept_and_sent_later(self):
        self.kvl({"1": row(5), "2": row(5, sha=None)})
        rc, out, err = self.apply()
        self.assertEqual((rc, self.sent(), self.stages()), (2, [], {"1": 6, "2": 5}))
        self.assertEqual([x.get("blocked") for x in self.owed_publish()], [True])
        self.bucket.rows["2"] = row(5, sha=SHA2)
        self.reopen()
        rc, out, err = self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])
        self.assertEqual(self.owed_publish(), [])
        self.reopen()
        self.apply()
        self.assertEqual([x["kind"] for x in self.sent()], ["publish"])

    def publish_lines(self):
        if not os.path.exists(self.send):
            return 0
        with open(self.send) as f:
            return sum(1 for y in f if json.loads(y)["kind"] == "publish")

    def seed(self, **kw):
        with open(self.state, "w") as f:
            json.dump({"done": [], "moved": [], "decided": [], **kw}, f)

    def test_a_changed_sha_that_is_not_in_the_tag_releases_nothing_and_asks_no_publish(self):
        kvl = self.kvl({"1": row(5)})
        real = kvl.get

        def get(t):
            r = real(t)
            return {**r[0], "gh_state": {"merge_sha": SHA3}}, r[1]
        with mock.patch.object(kvl, "get", get):
            self.apply()
        self.assertEqual((self.guard.writes, self.publish_lines()), ([], 0))
        self.bucket.rows["1"] = row(5, sha=SHA3)
        self.reopen()
        rc, out, err = self.apply(Git(notin=[SHA3]))
        self.assertEqual((self.stages(), self.publish_lines()), ({"1": 5}, 0))
        self.reopen()
        self.apply(Git(notin=[SHA3]))
        self.assertEqual(self.publish_lines(), 0)

    def test_a_row_that_left_merged_alone_asks_no_publish_and_a_rerun_does_not_either(self):
        kvl = self.kvl({"1": row(5)})
        with mock.patch.object(kvl, "get", lambda t: ({"stage": 3, "stage_numbering": 2}, 9)):
            self.apply()
        self.bucket.rows["1"] = row(6)      # left Merged by someone else
        for _ in range(2):
            self.reopen()
            rc, out, err = self.apply()
            self.assertEqual((self.publish_lines(), self.guard.writes), (0, []))

    def test_publish_needs_a_ticket_released_by_this_tool_for_the_tag(self):
        self.kvl({"1": row(6)})
        self.seed(owed=[{"kind": "publish", "tag": TAG}])
        rc, out, err = self.apply()
        self.assertEqual(self.publish_lines(), 0)
        self.assertEqual(rc, 2)
        self.assertTrue(any("no ticket of tag %s released: publish not asked" % TAG in x for x in out), out)
        self.assertEqual(len(self.owed_publish()), 1)
        self.seed(owed=[{"kind": "publish", "tag": TAG}], released_tags={TAG: ["1"]})
        self.reopen()
        self.apply()
        self.assertEqual(self.publish_lines(), 1)
        self.assertEqual(self.owed_publish(), [])
        with open(self.state) as f:
            self.assertEqual(json.load(f)["released_tags"], {TAG: ["1"]})

    def test_two_identical_owed_entries_send_one_line(self):
        self.kvl({"1": row(6)})
        self.seed(owed=[{"kind": "publish", "tag": TAG}, {"kind": "publish", "tag": TAG, "blocked": True}, {"kind": "publish", "tag": TAG}], released_tags={TAG: ["1"]})
        self.apply()
        self.assertEqual(self.publish_lines(), 1)
        self.assertEqual(self.owed_publish(), [])

    def test_an_unwritable_send_then_a_fixed_one_gives_exactly_one_publish_line(self):
        self.kvl({"1": row(5)})
        self.seed(owed=[{"kind": "publish", "tag": TAG, "blocked": True}, {"kind": "publish", "tag": TAG}])
        with mock.patch.object(rt, "append_send", mock.Mock(side_effect=OSError("disk"))):
            self.apply()
        self.assertEqual(len(self.owed_publish()), 1)
        self.reopen()
        self.apply()
        self.assertEqual(self.publish_lines(), 1)
        self.assertEqual(self.owed_publish(), [])
        self.reopen()
        self.apply()
        self.assertEqual(self.publish_lines(), 1)

    def lose_reply(self):
        """guard.write applies the move, then the reply is lost"""
        real = self.guard.write

        async def write(b, key, new, **kw):
            await real(b, key, new, **kw)
            raise TimeoutError("reply lost")
        self.guard.write = write

    def test_a_move_applied_then_a_lost_reply_still_sends_the_publish(self):
        self.kvl({"1": row(5)})
        self.lose_reply()
        rc, out, err = self.apply()
        self.assertEqual(self.stages(), {"1": 6})
        self.assertEqual(self.publish_lines(), 1)
        self.assertEqual(len(self.requests()), 3)
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual(st["released_tags"], {TAG: ["1"]})
        self.assertIn(["1", TAG, "applied, reply lost"], st["moved"])
        self.reopen()
        self.apply()
        self.assertEqual(self.publish_lines(), 1)

    def test_a_lost_reply_and_a_failed_reread_keeps_the_publish_owed_and_the_rerun_sends_it(self):
        kvl = self.kvl({"1": row(5)})
        self.lose_reply()
        real, calls = kvl.get, []

        def get(t):
            calls.append(t)
            if len(calls) >= 3:      # the writer read, the move read, then the re-read fails
                raise kv_ledger.NotChecked("NOT CHECKED: read of ticket 1 failed: X")
            return real(t)
        with mock.patch.object(kvl, "get", get):
            rc, out, err = self.apply()
        self.assertEqual((self.stages(), self.publish_lines(), rc), ({"1": 6}, 0, 2))
        self.assertTrue(any("move reply lost and the row could not be re-read: publish kept owed" in x for x in out), out)
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual(st["tried"], {TAG: ["1"]})
        self.assertEqual([x.get("blocked") for x in st["owed"] if x["kind"] == "publish"], [True])
        self.reopen()
        self.apply()
        self.assertEqual(self.publish_lines(), 1)
        self.reopen()
        self.apply()
        self.assertEqual(self.publish_lines(), 1)

    def test_a_row_released_by_someone_else_still_asks_no_publish(self):
        self.kvl({"1": row(6)})
        self.seed(owed=[{"kind": "publish", "tag": TAG, "blocked": True}], tried={"v9.9.9": ["1"]})
        self.apply()
        self.assertEqual([x for x in self.sent() if x["kind"] == "publish" and x["tag"] == TAG], [])
        self.assertIn(TAG, [x["tag"] for x in self.owed_publish()])      # the tried ticket of another tag is credited to THAT tag only
        self.seed(owed=[{"kind": "publish", "tag": TAG, "blocked": True}], tried={TAG: ["2"]})
        self.reopen()
        self.apply()
        self.assertEqual([x for x in self.sent() if x["kind"] == "publish" and x["tag"] == TAG], [])

    def killed_after_the_write(self):
        real = self.guard.write

        async def write(b, key, new, **kw):
            await real(b, key, new, **kw)
            raise KeyboardInterrupt()
        self.guard.write = write

    def test_a_lost_reply_and_a_failed_reread_keeps_publish_and_requests_owed_and_sends_both_once(self):
        kvl = self.kvl({"1": row(5)})
        self.lose_reply()
        real, calls = kvl.get, []

        def get(t):
            calls.append(t)
            if len(calls) >= 3:
                raise kv_ledger.NotChecked("NOT CHECKED: read of ticket 1 failed: X")
            return real(t)
        with mock.patch.object(kvl, "get", get):
            self.apply()
        self.assertEqual((self.publish_lines(), self.requests()), (0, []))
        with open(self.state) as f:
            owed = json.load(f)["owed"]
        self.assertEqual(sorted(x["kind"] for x in owed), ["publish", "request", "request", "request"])
        for _ in range(3):
            self.reopen()
            self.apply()
        self.assertEqual(self.publish_lines(), 1)
        self.assertEqual(len(self.requests()), 3)

    def test_a_process_killed_after_an_applied_move_is_credited_on_rerun_and_sends_once(self):
        self.kvl({"1": row(5)})
        self.killed_after_the_write()
        with self.assertRaises(KeyboardInterrupt):
            self.apply()
        self.assertEqual(self.stages(), {"1": 6})
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual(st["tried"], {TAG: ["1"]})      # the intent was saved before the write
        self.assertEqual((self.publish_lines(), self.requests()), (0, []))
        with open(self.state, "w") as f:      # nothing but the intent survived the kill
            json.dump({"tried": {TAG: ["1"]}}, f)
        for _ in range(3):
            self.reopen()
            self.guard.write = type(self.guard).write.__get__(self.guard)
            self.apply()
        self.assertEqual(self.publish_lines(), 1)
        self.assertEqual(len(self.requests()), 3)
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual((st["released_tags"], st["tried"], st["owed"]), ({TAG: ["1"]}, {}, []))

    def refuse_then_foreign_release(self):
        """the row is released by another writer between the read and the write: the compare-and-set refuses"""
        kvl = self.kvl({"1": row(5)})
        real = kvl.get
        n = []

        def get(t):
            r = real(t)
            n.append(1)
            if len(n) == 1:      # the writer's read; then another writer releases the row before the move
                self.bucket.rows["1"] = {**r[0], "stage": 6}
                self.bucket.rev += 1
            return r
        with mock.patch.object(kvl, "get", get):
            return self.apply()

    def test_a_refused_cas_released_by_another_writer_is_not_ours_no_publish_no_requests(self):
        rc, out, err = self.refuse_then_foreign_release()
        self.assertEqual((self.publish_lines(), self.requests(), self.guard.writes), (0, [], []))
        self.assertEqual(rc, 2)
        self.assertTrue(any("released by another writer" in x for x in out), out)
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual((st.get("released_tags"), st["tried"]), ({}, {}))

    def test_a_refusal_clears_tried_so_a_later_foreign_release_is_not_ours(self):
        kvl = self.kvl({"1": row(5)})

        async def write(b, key, new, **kw):
            raise RuntimeError("wrong last sequence")
        self.guard.write = write
        self.apply()
        with open(self.state) as f:
            self.assertEqual(json.load(f)["tried"], {})
        self.bucket.rows["1"] = row(6)      # another writer releases it later
        for _ in range(2):
            self.reopen()
            self.apply()
        self.assertEqual((self.publish_lines(), self.requests()), (0, []))

    def kinds(self):
        """every line of the send file as (kind, request kind or None, ticket or None, tag)"""
        if not os.path.exists(self.send):
            return []
        out = []
        with open(self.send) as f:
            for y in f:
                x = json.loads(y)
                r = x.get("request") or {}
                out.append((x["kind"], r.get("kind"), r.get("ticket"), x.get("tag")))
        return out

    def count(self, kind, ticket=None):
        return sum(1 for k in self.kinds() if k[0] == kind and (ticket is None or k[2] == ticket))

    def kill_at_key(self, key, applied):
        real = self.guard.write

        async def write(b, k, new, **kw):
            if k == key:
                if applied:
                    await real(b, k, new, **kw)
                raise KeyboardInterrupt()
            return await real(b, k, new, **kw)
        self.guard.write = write

    def test_a_not_applied_move_with_a_lost_reply_and_a_failed_reread_sends_nothing_for_a_row_not_released(self):
        for variant in ("not in the tag", "at KV stage 3"):
            for f in (self.state, self.send):
                if os.path.exists(f):
                    os.remove(f)
            kvl = self.kvl({"1": row(5)})

            async def write(b, key, new, **kw):
                raise TimeoutError("reply lost, nothing written")
            self.guard.write = write
            real, calls = kvl.get, []

            def get(t):
                calls.append(t)
                if len(calls) >= 3:
                    raise kv_ledger.NotChecked("NOT CHECKED: read of ticket 1 failed: X")
                return real(t)
            with mock.patch.object(kvl, "get", get):
                self.apply()
            self.assertEqual(self.stages(), {"1": 5}, variant)
            if variant == "at KV stage 3":
                self.bucket.rows["1"] = row(3)
            for _ in range(2):
                self.reopen()
                self.apply(Git(notin=[SHA1]))
            self.assertEqual(self.kinds(), [], variant)

    def test_a_kill_at_the_second_row_never_repeats_a_line_of_the_first(self):
        for applied in (False, True):
            for f in (self.state, self.send):
                if os.path.exists(f):
                    os.remove(f)
            self.kvl({"1": row(5), "2": row(5, sha=SHA2)})
            self.kill_at_key("2", applied)
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
            for _ in range(3):
                self.reopen()
                self.guard.write = type(self.guard).write.__get__(self.guard)
                self.apply()
            self.assertEqual(self.stages(), {"1": 6, "2": 6}, applied)
            self.assertEqual((self.count("publish"), self.count("request", "1"), self.count("request", "2")), (1, 3, 3), applied)

    def test_a_row_moved_but_killed_before_its_requests_and_a_second_kill_still_sends_them_once(self):
        self.kvl({"1": row(5), "2": row(5, sha=SHA2)})
        real = rt.append_send
        state = {"die": True}

        def append(path, items):
            if state["die"] and isinstance(items, list) and items[0]["kind"] == "request":
                state["die"] = False
                raise KeyboardInterrupt()
            return real(path, items)
        with mock.patch.object(rt, "append_send", append):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
        self.assertEqual(self.stages(), {"1": 6, "2": 5})
        self.reopen()
        self.kill_at_key("2", False)
        with self.assertRaises(KeyboardInterrupt):
            self.apply()
        for _ in range(2):
            self.reopen()
            self.guard.write = type(self.guard).write.__get__(self.guard)
            self.apply()
        self.assertEqual((self.count("publish"), self.count("request", "1"), self.count("request", "2")), (1, 3, 3))

    def test_published_with_a_macos_failure_files_the_tech_debt_row_once_and_holds_nothing(self):
        self.kvl({"1": row(6)})
        self.seed(tried={TAG: ["1"]})
        cut = self.cut(published=True, macos="fail")
        rcs = []
        for _ in range(3):
            self.reopen()
            rcs.append(self.apply(cut=cut)[0])
        self.assertEqual(rcs, [0, 0, 0])
        self.assertEqual((self.count("publish"), self.count("filing"), self.count("request", "1")), (0, 1, 3))
        with open(self.state) as f:
            self.assertEqual(json.load(f)["owed"], [])

    def test_a_later_tag_never_holds_the_old_tags_lines_after_a_kill_or_an_unwritable_send(self):
        self.kvl({"1": row(5)})
        self.kill_at_key("1", True)
        with self.assertRaises(KeyboardInterrupt):
            self.apply()
        rcs = []
        for _ in range(2):
            self.reopen()
            self.guard.write = type(self.guard).write.__get__(self.guard)
            rcs.append(self.apply(cut=self.cut(tag="v2.0.2"))[0])
        self.assertLessEqual(max(rcs), 1)      # 1 = the later cut has no row of its own at Merged; 2 would be a held line
        self.assertEqual([(self.count("publish"), self.count("request", "1"))], [(1, 3)])
        self.assertEqual({k[3] for k in self.kinds() if k[0] == "publish"}, {TAG})
        with open(self.state) as f:
            self.assertEqual(json.load(f)["owed"], [])
        for f in (self.state, self.send):
            os.remove(f)
        self.kvl({"1": row(5)})
        with mock.patch.object(rt, "append_send", mock.Mock(side_effect=OSError("disk"))):
            self.apply()
        for _ in range(2):
            self.reopen()
            self.apply(cut=self.cut(tag="v2.0.2"))
        self.assertEqual((self.count("publish"), self.count("request", "1")), (1, 3))
        with open(self.state) as f:
            self.assertEqual(json.load(f)["owed"], [])

    def kill_on_append(self, kind, after=True):
        """patch rt.append_send: the append of the first item of `kind` lands (after) or not, then the process is killed; yields the patcher"""
        real = rt.append_send
        state = {"die": True}

        def append(path, items):
            its = items if isinstance(items, list) else [items]
            if state["die"] and its[0]["kind"] == kind:
                state["die"] = False
                if after:
                    real(path, items)
                raise KeyboardInterrupt()
            return real(path, items)
        return mock.patch.object(rt, "append_send", append)

    def rerun_until_stable(self, n=4, **kw):
        for _ in range(n):
            self.reopen()
            self.guard.write = type(self.guard).write.__get__(self.guard)
            self.apply(**kw)

    def test_a_kill_after_the_requests_and_before_the_publish_still_sends_the_publish_once(self):
        self.kvl({"1": row(5)})
        with self.kill_on_append("publish", after=False):
            with self.assertRaises(KeyboardInterrupt):
                self.apply()
        self.assertEqual((self.count("request", "1"), self.count("publish")), (3, 0))
        self.rerun_until_stable()
        self.assertEqual((self.count("request", "1"), self.count("publish")), (3, 1))
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual((st["tried"], st["owed"]), ({}, []))

    def test_a_kill_before_the_filing_still_files_it_once(self):
        self.kvl({"1": row(5)})
        with self.kill_on_append("filing", after=False):
            with self.assertRaises(KeyboardInterrupt):
                self.apply(cut=self.cut(macos="fail"))
        self.assertEqual((self.count("publish"), self.count("filing")), (1, 0))
        self.rerun_until_stable(cut=self.cut(macos="fail"))
        self.assertEqual((self.count("publish"), self.count("filing"), self.count("request", "1")), (1, 1, 3))
        self.rerun_until_stable(cut=self.cut(tag="v2.0.2"))      # a later tag changes nothing
        self.assertEqual((self.count("publish"), self.count("filing")), (1, 1))

    def test_published_with_a_macos_failure_and_a_no_sha_row_files_it_when_the_next_tag_reads_clean(self):
        self.kvl({"1": row(5), "2": row(5, sha=None)})
        rc, out, err = self.apply(cut=self.cut(published=True, macos="fail"))
        self.assertEqual((self.stages(), self.count("filing"), self.count("request", "1")), ({"1": 6, "2": 5}, 0, 3))
        self.bucket.rows["2"] = row(5, sha=SHA2)
        for _ in range(3):
            self.reopen()
            self.apply(cut=self.cut(tag="v2.0.2"))
        self.assertEqual([k[3] for k in self.kinds() if k[0] == "filing"], [TAG])
        self.assertEqual(self.count("publish"), 1)      # the tag of the cut file was published already: only the next tag's publish
        with open(self.state) as f:
            self.assertEqual(json.load(f)["owed"], [])

    def test_a_kill_after_the_filing_is_recorded_does_not_file_it_twice(self):
        self.kvl({"1": row(5)})
        real_save, state = rt.save_state, {"filed": False, "saves": 0}
        real_append = rt.append_send

        def append(path, items):
            real_append(path, items)
            its = items if isinstance(items, list) else [items]
            if its[0]["kind"] == "filing":
                state["filed"] = True

        def save(*a, **k):
            if state["filed"]:
                state["saves"] += 1
                if state["saves"] == 2:      # the first save after the append records it; the process dies at the next one
                    raise KeyboardInterrupt()
            return real_save(*a, **k)
        with mock.patch.object(rt, "append_send", append), mock.patch.object(rt, "save_state", save):
            with self.assertRaises(KeyboardInterrupt):
                self.apply(cut=self.cut(macos="fail", published=True))
        self.assertEqual(self.count("filing"), 1)
        self.rerun_until_stable(cut=self.cut(macos="fail", published=True))
        self.assertEqual(self.count("filing"), 1)

    def test_a_kill_at_every_effect_never_loses_and_never_repeats_a_line(self):
        rows = {"1": row(5), "2": row(5, sha=SHA2)}
        cut = self.cut(macos="fail")
        want = {"publish": 1, "filing": 1, ("request", "1"): 3, ("request", "2"): 3}

        def tally():
            return {"publish": self.count("publish"), "filing": self.count("filing"), ("request", "1"): self.count("request", "1"), ("request", "2"): self.count("request", "2")}

        def run(kill_at, applied):
            for f in (self.state, self.send):
                if os.path.exists(f):
                    os.remove(f)
            self.kvl(rows)
            log = []
            real_write, real_append, real_save = self.guard.write, rt.append_send, rt.save_state

            def hit(kind):
                log.append(kind)
                return kill_at is not None and len(log) == kill_at

            async def write(b, k, new, **kw):
                if hit("write") and not applied:
                    raise KeyboardInterrupt()
                await real_write(b, k, new, **kw)
                if log and log[-1] == "write" and kill_at == len(log) and applied:
                    raise KeyboardInterrupt()

            def append(path, items):
                if hit("append"):
                    raise KeyboardInterrupt()
                return real_append(path, items)

            def save(*a, **k):
                if hit("save"):
                    raise KeyboardInterrupt()
                return real_save(*a, **k)
            self.guard.write = write
            with mock.patch.object(rt, "append_send", append), mock.patch.object(rt, "save_state", save):
                try:
                    self.apply(cut=cut)
                except KeyboardInterrupt:
                    pass
            self.rerun_until_stable(cut=cut)
            return log
        full = run(None, False)
        n = len(full)
        self.assertGreater(n, 10)
        self.assertEqual(tally(), want)
        for k in range(1, n + 1):
            for applied in ((False, True) if full[k - 1] == "write" else (False,)):
                run(k, applied)
                got = tally()
                for key, w in want.items():
                    self.assertEqual(got[key], w, (k, applied, full[k - 1], key, got))      # no allowed double: a line already in the send file is never written again
                self.assertEqual(self.stages(), {"1": 6, "2": 6}, (k, applied))

    def test_a_kill_between_an_append_and_the_state_save_never_repeats_a_line(self):
        for kind in ("publish", "request", "filing"):
            for f in (self.state, self.send):
                if os.path.exists(f):
                    os.remove(f)
            self.kvl({"1": row(5)})
            cut = self.cut(macos="fail")
            with self.kill_on_append(kind, after=True):
                with self.assertRaises(KeyboardInterrupt):
                    self.apply(cut=cut)
            self.rerun_until_stable(cut=cut)
            got = (self.count("publish"), self.count("request", "1"), self.count("filing"))
            self.assertEqual(got, (1, 3, 1), (kind, got))

    def test_a_kill_after_the_alert_line_is_written_does_not_send_the_alert_again(self):
        self.kvl({"1": row(5)})
        cut = self.cut(ubuntu="fail")
        with self.kill_on_append("alert", after=True):
            with self.assertRaises(KeyboardInterrupt):
                self.apply(cut=cut)
        self.assertEqual(self.count("alert"), 1)
        self.rerun_until_stable(cut=cut)
        self.assertEqual(self.count("alert"), 1)

    def test_a_disk_full_in_the_middle_of_a_line_leaves_no_fragment_and_the_publish_is_sent_once_later(self):
        import errno
        self.kvl({"1": row(5)})
        real_open, send = open, self.send

        class Half:
            def __init__(self, f):
                self.f = f

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

            def write(self, data):
                if '"kind": "publish"' in data:
                    self.f.write(data[:len(data) // 2])
                    self.f.flush()
                    raise OSError(errno.ENOSPC, "No space left on device")
                return self.f.write(data)

            def __getattr__(self, name):
                return getattr(self.f, name)

        def fake_open(path, mode="r", *a, **k):
            f = real_open(path, mode, *a, **k)
            return Half(f) if path == send and mode == "a" else f
        with mock.patch.object(rt, "open", fake_open, create=True):
            rc, out, err = self.apply()
        self.assertEqual(rc, 2)
        with open(self.send) as f:
            text = f.read()
        self.assertTrue(text.endswith("\n"), text)
        self.assertEqual([json.loads(x)["kind"] for x in text.splitlines()], ["request"] * 3)
        self.rerun_until_stable()
        with open(self.send) as f:
            self.assertEqual([json.loads(x)["kind"] for x in f.read().splitlines()].count("publish"), 1)
        with open(self.state) as f:
            self.assertEqual(json.load(f)["owed"], [])

    def test_a_fragment_already_in_the_send_file_is_cut_off_before_the_next_line(self):
        with open(self.send, "w") as f:
            f.write(json.dumps({"kind": "publish", "tag": "v0.0.1"}) + '\n{"kind": "publ')
        rt.append_send(self.send, [{"kind": "publish", "tag": TAG}])
        with open(self.send) as f:
            self.assertEqual([json.loads(x)["tag"] for x in f.read().splitlines()], ["v0.0.1", TAG])

    def test_a_row_released_with_another_sha_than_this_tool_saw_is_not_ours(self):
        self.kvl({"1": row(5)})
        self.kill_at_key("1", False)
        with self.assertRaises(KeyboardInterrupt):
            self.apply()
        self.bucket.rows["1"] = row(6, sha=SHA2)      # released by someone else, with another merge sha
        self.rerun_until_stable()
        self.assertEqual((self.count("publish"), self.count("request", "1")), (0, 0))
        with open(self.state) as f:
            st = json.load(f)
        self.assertEqual((st["tried"], st["owed"]), ({}, []))

    def test_a_later_tag_never_asks_the_publish_of_a_cut_already_published(self):
        self.kvl({"1": row(5)})
        self.kill_at_key("1", True)
        with self.assertRaises(KeyboardInterrupt):
            self.apply(cut=self.cut(published=True))      # the cut file says the publish is done; the process is killed after the move
        self.bucket.rows["2"] = row(5, sha=SHA2)
        self.rerun_until_stable(cut=self.cut(tag="v2.0.2"))
        self.assertEqual([k[3] for k in self.kinds() if k[0] == "publish"], ["v2.0.2"])
        self.assertEqual(self.count("request", "1"), 3)

    def test_an_owed_publish_of_a_tag_whose_rows_proved_not_released_is_cleared_not_held_for_ever(self):
        kvl = self.kvl({"1": row(5)})

        async def write(b, key, new, **kw):
            raise TimeoutError("lost, nothing written")
        self.guard.write = write
        real, calls = kvl.get, []

        def get(t):
            calls.append(t)
            if len(calls) >= 3:
                raise kv_ledger.NotChecked("NOT CHECKED: read of ticket 1 failed: X")
            return real(t)
        with mock.patch.object(kvl, "get", get):
            self.apply()
        with open(self.state) as f:
            self.assertIn("publish", [x["kind"] for x in json.load(f)["owed"]])
        self.bucket.rows["1"] = row(3)
        rcs = []
        for _ in range(2):
            self.reopen()
            rcs.append(self.apply(Git(notin=[SHA1]))[0])
        self.assertLessEqual(max(rcs), 1, rcs)
        with open(self.state) as f:
            self.assertEqual(json.load(f)["owed"], [])
        self.assertEqual(self.kinds(), [])

    def test_move_with_if_rev_refuses_a_changed_revision(self):
        kvl = self.kvl({"1": row(5)})
        with self.assertRaises(kv_ledger.NotChecked):
            kvl.move("1", "6", cmd="t", reason="r", apply=True, if_rev=3)
        self.assertEqual(self.guard.writes, [])
        res = kvl.move("1", "6", cmd="t", reason="r", apply=True, if_rev=self.bucket.rev)
        self.assertTrue(res["applied"])


if __name__ == "__main__":
    unittest.main()
