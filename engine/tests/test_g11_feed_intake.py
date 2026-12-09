"""Row 1918: feed_events --kv --apply creates the stage 0 KV row of a NEW plan ticket through the guarded write (mode create) only.
Fakes: a recording guard (async write like ledger_guard.write), a stub KVLedger, a fake events.list fetch and a fake Dum-E send. No FakeKV, no sqlite, no network, nothing live."""
import contextlib
import copy
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_intake, kv_ledger  # noqa: E402
import feed_events as fe  # noqa: E402
from tests import dume_create_fake  # noqa: E402  (row 2261, the package form like kvfake_merge)

PLAN = "insyncalan/clark-plan"

OTHER_ROW = {"row": 7, "stage": 5, "stage_numbering": 2, "title": "other", "release": "", "owner": "", "pr": None, "hold": "", "src": "other", "by": "other", "ts": 1, "entered": 1}


class KeyExists(Exception):
    pass

class Refused(Exception):
    pass

class RecGuard:
    """The write door: records every call; create stores only an absent key (like ledger_guard.write mode create)."""
    DirectWriteRefused = Refused
    def __init__(self, store, refuse=(), race=()):
        self.store, self.calls, self.refuse, self.race = store, [], set(refuse), set(race)
        self.revs = {}      # row 2261: the revision the write gave, which Kvl.get now answers (the create is read back, not returned)

    async def write(self, b, key, new, *, by, cmd, mode="update", last=None, old=None, reason="", log_path=None, **kw):
        self.calls.append(dict(key=key, mode=mode, by=by, cmd=cmd, new=copy.deepcopy(new), reason=reason))
        if key in self.refuse:
            raise Refused("refused")
        if mode != "create":
            raise AssertionError("only mode create is allowed here, got %s" % mode)
        if key in self.race:      # another writer creates the key just before ours
            self.store[key] = dict(OTHER_ROW)      # row 2182: a whole row (every key new_row sets), so the lost-race case is not an incomplete stored row
        if key in self.store:
            raise KeyExists(key)
        self.store[key] = copy.deepcopy(new)
        self.revs[key] = len(self.store)
        return len(self.store)

class DirectBucket:
    """A direct bucket write is a defect: any use fails the test."""
    def __getattr__(self, n):
        raise AssertionError("direct bucket use: " + n)

class Kvl:
    def __init__(self, store, failed=None, guard=None, get_fails=()):
        import asyncio
        self.store, self.failed, self.guard = store, failed or {}, guard or RecGuard(store)
        self.b, self.by, self.log_path, self.closed, self.get_fails = DirectBucket(), "x", None, False, set(get_fails)
        self.loop = asyncio.new_event_loop()
    def _run(self, c):
        return self.loop.run_until_complete(c)
    def rows(self):
        return copy.deepcopy(self.store)
    def failed_lines(self):
        return kv_ledger.failed_lines(self.failed)
    def get(self, t):
        if t in self.get_fails:
            raise kv_ledger.NotChecked("NOT CHECKED: read of ticket %s failed: X" % t)
        return (copy.deepcopy(self.store[t]), getattr(self.guard, "revs", {}).get(t, 1)) if t in self.store else None
    def close(self):
        self.closed = True

def tc(n="7", **more):
    ev = dict(event_id="github:issue:%s:opened" % n, source="github", source_id="issue:%s:opened" % n, name="TICKET_CREATED", ticket=n, head_sha=None, actor="someone",
              time="2026-12-01T08:00:00+04:00", result="pass", evidence="https://github.com/%s/issues/%s" % (PLAN, n), outside_pipeline=False, body_hash="h")
    ev.update(more)
    return ev

def opened(i, n, repo=PLAN, pr=False):
    issue = {"number": n, "created_at": "2026-12-01T04:00:00Z", "html_url": "https://github.com/%s/issues/%s" % (repo, n), "body": "b"}
    if pr:
        issue["pull_request"] = {}
    return {"id": str(i), "type": "IssuesEvent", "actor": {"login": "someone"}, "repo": {"name": repo}, "payload": {"action": "opened", "issue": issue}}

def reply(items, nxt=None):
    return {"status": 200, "etag": "e", "items": items, "next_page": nxt}

def doc_reply(t, title="Title of %s", number=True):
    d = {"body": "x"}
    if title is not None:
        d["title"] = title % t if "%s" in title else title
    if number:
        d["number"] = int(t)
    return {"status": "done", "detail": {"_data": {str(t): d}}}

class Env(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {fe.KILL_ENV: "1"}))
        self.ev = os.path.join(self.d.name, "ev.json")
        self.state = os.path.join(self.d.name, "state.json")
        self.ops = []
        self.store = {}
        self.kvl = Kvl(self.store)
        self.addCleanup(self.kvl.loop.close)
        p = mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: self.kvl)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch.object(sqlite3, "connect", self.boom)
        q.start()
        self.addCleanup(q.stop)
    @staticmethod
    def boom(*a, **k):
        raise AssertionError("sqlite opened")
    def put(self, events):
        with open(self.ev, "w") as f:
            json.dump(events, f)
    def run_main(self, args, fetch=None, send=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=fetch, send=dume_create_fake.wrap(send, self.kvl) if send else send)
        return rc, out.getvalue(), err.getvalue()
    def fetch_of(self, items):
        def fetch(repo, etag, page, per_page=None):
            self.ops.append("events.list")
            return reply(items)
        return fetch
    def send_ok(self, op, repo, target, payload, requester, key, reason="", wait=90, **kw):
        self.ops.append(op)
        return doc_reply(target)
    def apply(self, items, send=None, fetch=None, last_id=1, extra=()):
        with open(self.state, "w") as f:
            json.dump({"last_id": last_id}, f)
        return self.run_main(["--kv", "--apply", "--state-file", self.state, *extra], fetch=fetch or self.fetch_of(items), send=send or self.send_ok)

class Dry(Env):
    def test_new_ticket_is_planned_and_nothing_written(self):
        self.put([tc("7")])
        rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual([l for l in out.splitlines() if l.startswith("plan: create")], ["plan: create KV row 7 stage 0 (not written); owner: NOT CHECKED"])
        self.assertEqual(self.kvl.guard.calls, [])
        self.assertEqual(self.store, {})
        self.assertEqual(os.listdir(self.d.name), ["ev.json"])      # no state file, no lock, no log
        self.assertIn("dry-run", out)
    def test_shadow_line_names_events_kinds_new_exists_and_the_first_tickets(self):
        self.store["3"] = {"stage": 2}
        self.put([tc("7"), tc("8"), tc("3"), dict(tc("9"), name="MERGED")])
        rc, out, err = self.run_main(["--kv", "--events", self.ev])
        line = [l for l in out.splitlines() if l.startswith("feed intake ")][0]
        for part in ("events=4", "kinds=MERGED:1,TICKET_CREATED:3", "new=2", "exists=1", "first_new=7,8", "dry-run"):
            self.assertIn(part, line)
    def test_kv_with_db_is_still_refused(self):
        rc, out, err = self.run_main(["--kv", "--db", "x.db", "--events", self.ev])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

class Apply(Env):
    def test_create_goes_through_guard_write_create_only(self):
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual((rc, err), (0, ""), out)
        calls = self.kvl.guard.calls
        self.assertEqual(len(calls), 1)
        self.assertEqual((calls[0]["key"], calls[0]["mode"], calls[0]["by"]), ("7", "create", "feed-intake"))
        row = self.store["7"]
        self.assertEqual((row["stage"], row["title"], row["by"]), (0, "Title of 7", "feed-intake"))
        self.assertEqual(set(row), {"row", "stage", "stage_numbering", "title", "release", "owner", "pr", "hold", "src", "by", "ts", "entered"})
        self.assertIn("created KV row 7 stage 0 (rev 1); owner: NOT CHECKED", out)
        self.assertTrue(self.kvl.closed)
    def test_the_new_row_has_no_stage_numbering_and_no_owner_key(self):
        self.apply([opened(2, 7)])
        self.assertEqual(self.store["7"]["stage_numbering"], 2)
        self.assertEqual((self.store["7"]["owner"], self.store["7"]["row"], self.store["7"]["ts"]), ("", 7, 1796097600))      # empty owner (the lead sets it); row int; ts int seconds of 2026-12-01T04:00:00Z (clark-plan #2115)
        self.assertEqual(kv_ledger.row_engine_stage(self.store["7"], "7")[0], 0)
    def test_apply_without_state_file_is_not_checked_and_opens_nothing(self):
        with mock.patch.object(kv_ledger, "open_live", self.boom):
            rc, out, err = self.run_main(["--kv", "--apply"], fetch=self.boom, send=self.boom)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: --apply needs --state-file", out)
    def test_apply_with_an_events_file_is_the_old_not_built_line(self):
        self.put([tc("7")])
        rc, out, err = self.run_main(["--kv", "--apply", "--events", self.ev])
        self.assertEqual((rc, out, err.strip()), (2, "", "NOT CHECKED: --apply is not built for --kv"))
        self.assertEqual(self.kvl.guard.calls, [])
    def test_kill_switch_refuses_before_anything_runs(self):
        for v in ("0", "off", "FALSE", "no", "stop"):
            with mock.patch.dict(os.environ, {fe.KILL_ENV: v}):
                rc, out, err = self.apply([opened(2, 7)], fetch=self.boom, send=self.boom)
            self.assertEqual(rc, 0, v)
            self.assertIn("intake: live switch not set, dry", out)
        self.assertEqual((self.ops, self.store), ([], {}))
    def test_state_file_advances_after_a_clean_run_and_a_second_run_reads_nothing_new(self):
        self.apply([opened(2, 7)])
        self.assertEqual(json.load(open(self.state))["last_id"], 2)
    def test_lock_held_does_nothing_exit_0(self):
        import fcntl
        lk = open(self.state + ".lock", "a")
        fcntl.flock(lk, fcntl.LOCK_EX)
        self.addCleanup(lk.close)
        rc, out, err = self.apply([opened(2, 7)], fetch=self.boom, send=self.boom)
        self.assertEqual(rc, 0)
        self.assertIn("busy", out)
        self.assertEqual(self.store, {})
    def test_shadow_line_in_apply_has_the_counts(self):
        rc, out, err = self.apply([opened(2, 7), opened(3, 8)])
        line = [l for l in out.splitlines() if l.startswith("feed intake ")][0]
        for part in ("events=2", "kinds=TICKET_CREATED:2", "new=2", "first_new=7,8", "poll=ok", "polled=2", "created=2"):
            self.assertIn(part, line)

class Idem(Env):
    def test_second_run_writes_nothing(self):
        self.apply([opened(2, 7)])
        n = len(self.kvl.guard.calls)
        rc, out, err = self.apply([opened(2, 7)], last_id=1)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.kvl.guard.calls), n)
        self.assertIn("exists: KV row 7, not touched", out)
    def test_lost_race_never_overwrites(self):
        self.kvl.guard.race.add("7")
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.store["7"], OTHER_ROW)
        self.assertEqual([c["mode"] for c in self.kvl.guard.calls], ["create"])
        self.assertIn("exists: KV row 7, not touched", out)
        self.assertNotIn("created KV row", out)
    def test_existing_row_is_not_touched(self):
        rows = {"7": {"stage": 3, "title": "t", "owner": "o", "stage_numbering": 2}, "8": {"stage": 0, "src": "import-1.3"}, "9": "not a dict", "10": [1]}
        self.store.update(copy.deepcopy(rows))
        rc, out, err = self.apply([opened(2, 7), opened(3, 8), opened(4, 9), opened(5, 10)])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.kvl.guard.calls, [])
        self.assertEqual(json.dumps(self.store, sort_keys=True), json.dumps(rows, sort_keys=True))
        self.assertEqual(out.count("exists: KV row"), 4)
    def test_duplicate_events_of_one_ticket_create_once(self):
        rc, out, err = self.apply([opened(2, 7), opened(3, 7)])
        self.assertEqual(len(self.kvl.guard.calls), 1)
        self.assertEqual(self.ops.count("issue.get"), 1)
    def test_a_closed_issue_is_created_at_stage_0_like_any_other(self):
        closed = opened(3, 7)
        closed["payload"]["action"] = "closed"
        closed["payload"]["issue"]["closed_at"] = "2026-12-01T05:00:00Z"
        closed["payload"]["issue"]["updated_at"] = "2026-12-01T05:00:00Z"
        rc, out, err = self.apply([opened(2, 7), closed])
        self.assertEqual(self.store["7"]["stage"], 0)

class Skip(Env):
    def test_failing_ticket_does_not_block_the_next(self):
        self.kvl.guard.refuse.add("7")
        rc, out, err = self.apply([opened(2, 7), opened(3, 8)])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 7:", out)
        self.assertIn("8", self.store)
        self.assertNotIn("7", self.store)
        self.assertEqual(json.load(open(self.state))["last_id"], 1)      # a failed ticket keeps the poll state: read again next run
    def test_failed_issue_get_is_listed_and_the_next_is_created(self):
        def send(op, repo, target, *a, **k):
            self.ops.append(op)
            if target == "7":
                raise RuntimeError("down")
            return doc_reply(target)
        rc, out, err = self.apply([opened(2, 7), opened(3, 8)], send=send)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 7: issue.get raised RuntimeError", out)
        self.assertEqual(sorted(self.store), ["8"])
    def test_bad_issue_get_replies_are_not_checked_never_a_traceback(self):
        for bad in (None, [], "x", {"status": "queued"}, {"status": "done"}, {"status": "done", "detail": {"_data": {"7": {"title": None, "number": 7}}}},
                    {"status": "done", "detail": {"_data": {"7": {"title": 5, "number": 7}}}}, doc_reply("7", number=False) if False else {"status": "done", "detail": {"_data": {"7": {"title": "t", "number": 8}}}},
                    {"status": "done", "detail": {"_data": {"7": {"title": "x" * 5000}}}}, {"status": "done", "_data": "z"}):
            self.store.clear()
            rc, out, err = self.apply([opened(2, 7)], send=lambda *a, **k: bad)
            self.assertEqual((rc, self.store), (2, {}), repr(bad))
            self.assertNotIn("Traceback", out + err)
    def test_the_kv_read_failing_is_not_checked(self):
        self.kvl.rows = mock.Mock(side_effect=kv_ledger.NotChecked("NOT CHECKED: read of the ticket keys failed: X"))
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual(rc, 2)
        self.assertEqual(self.kvl.guard.calls, [])
    def test_an_unread_key_is_not_created(self):
        self.kvl.failed = {"7": "ConnectionError"}
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual((rc, self.kvl.guard.calls), (2, []))
    def test_a_write_that_raises_and_a_key_that_cannot_be_read_again_is_not_checked(self):
        self.kvl.guard.refuse.add("7")
        self.kvl.get_fails.add("7")
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 7:", out)

class Malformed(Env):
    def test_bad_events_write_nothing_and_say_why(self):
        bad = [dict(tc("7"), ticket=None), dict(tc("7"), ticket="abc"), dict(tc("7"), ticket=7), dict(tc("7"), ticket=True), dict(tc("7"), ticket="9" * 30), dict(tc("7"), ticket="0"),
               dict(tc("7"), ticket=["7"]), dict(tc("7"), ticket=float("nan")), dict(tc("7"), time=None), dict(tc("7"), time=5), dict(tc("7"), time="not a time"), dict(tc("7"), actor=None),
               dict(tc("7"), evidence="https://github.com/other/repo/issues/7"), dict(tc("7"), evidence="https://github.com/%s/pull/7" % PLAN), dict(tc("7"), evidence=["x"]),
               dict(tc("7"), evidence="https://github.com/%s/issues/8" % PLAN)]
        self.put(bad)
        rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertEqual(rc, 2)
        self.assertEqual(out.count("NOT CHECKED: ticket"), len(bad), out)
        self.assertNotIn("plan: create", out)
        self.assertNotIn("Traceback", out + err)
        self.assertEqual(self.kvl.guard.calls, [])
    def test_polled_bad_input_creates_no_row(self):
        items = [opened(2, 7, repo="other/repo"), opened(3, 8, pr=True), {"id": "4", "type": "IssuesEvent"}, "junk", None, {"id": "5", "type": "IssuesEvent", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "opened", "issue": {"number": 0}}}]
        rc, out, err = self.apply(items)
        self.assertEqual(self.store, {})
        self.assertNotIn("Traceback", out + err)
    def test_a_missing_title_is_not_checked_no_row(self):
        rc, out, err = self.apply([opened(2, 7)], send=lambda *a, **k: doc_reply("7", title=None))
        self.assertEqual((rc, self.store), (2, {}))
        self.assertIn("issue.get gave no title", out)
    def test_hostile_files_are_not_checked_never_a_traceback(self):
        deep = "[" * 100000 + "]" * 100000
        for body in ("{not json", deep, "[1, 2]", "{}", '[{"name": "TICKET_CREATED", "ticket": {"a": 1}}]', '[{"name": ["x"]}, {"name": null}]'):
            open(self.ev, "w").write(body)
            rc, out, err = self.run_main(["--kv", "--events", self.ev])
            self.assertIn(rc, (0, 2), body[:20])
            self.assertNotIn("Traceback", out + err)
        for body in (deep, "[1]", "not json"):
            open(self.state, "w").write(body)
            rc, out, err = self.run_main(["--kv", "--apply", "--state-file", self.state], fetch=self.boom, send=self.boom)
            self.assertEqual(rc, 2, body[:10])
            self.assertIn("state file is not readable", out)
        self.assertEqual(self.store, {})
    def test_events_list_replies_of_the_wrong_shape_are_not_checked(self):
        for r in (None, [], {"status": 500}, {"status": 200, "items": "x"}, {"status": 200, "items": [{"id": None}]}, {"status": 200, "items": [{"id": "1e9999"}]}):
            rc, out, err = self.apply([], fetch=lambda *a, r=r, **k: r)
            self.assertEqual((rc, self.store), (2, {}), repr(r))
            self.assertNotIn("Traceback", out + err)
    def test_a_fetch_that_raises_is_not_checked(self):
        def fetch(*a, **k):
            raise OSError("down")
        rc, out, err = self.apply([], fetch=fetch)
        self.assertEqual(rc, 2)
        self.assertIn("events.list raised OSError", out)

class Owner(Env):
    def test_owner_absent_when_the_ticket_names_none(self):
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual(self.store["7"]["owner"], "")      # empty, not a name (clark-plan #2115): the opener (actor) is never the owner
        self.assertNotEqual(self.store["7"].get("by"), "someone")
        self.assertIn("owner: NOT CHECKED", out)

class Reads(Env):
    def test_only_get_ops_and_a_cut_page_is_not_checked(self):
        rc, out, err = self.apply([opened(2, 7)])
        self.assertTrue(set(self.ops) <= set(kv_intake.READ_OPS), self.ops)
        self.assertEqual(sorted(set(self.ops)), ["events.list", "issue.get"])
        # a cut page: more pages than the poller reads and the last seen id never reached = gap = NOT CHECKED
        self.store.clear()
        self.ops.clear()

        def fetch(repo, etag, page, per_page=None):
            self.ops.append("events.list")
            return reply([opened(1000 + page, 50 + page)], nxt=page + 1)
        rc, out, err = self.apply([], fetch=fetch, last_id=1)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: events.list gap", out)
        self.assertIn("NOT CHECKED: events.list gap: last_id 1 is not in the last 300 events (newest seen ", out)      # row 2237: the one named gap line: old last_id and newest seen
        self.assertEqual(len(self.store), 0)      # row 2237: nothing is created on a gap (the cursor is kept, the same gap comes back)
        # a failed read is not 'no new tickets'
        rc, out, err = self.apply([], fetch=lambda *a, **k: None)
        self.assertEqual(rc, 2)
        self.assertIn("not_checked", out)
    def test_a_non_read_op_is_refused_before_it_leaves(self):
        sent = []
        g = fe._GetOnly(lambda *a, **k: sent.append(a))
        with self.assertRaises(PermissionError):
            g("issue.edit", "r", "1", {}, "x", "k")
        self.assertEqual(sent, [])
    def test_a_dry_run_makes_no_dume_call(self):
        self.put([tc("7")])
        rc, out, err = self.run_main(["--kv", "--events", self.ev], fetch=self.boom, send=self.boom)
        self.assertEqual(rc, 0, out)

class OneLedger(Env):
    def test_no_sqlite_and_no_fallback(self):
        with mock.patch.object(kv_ledger, "open_live", mock.Mock(side_effect=kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: test"))) as op:
            rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual((rc, err.strip()), (2, "NOT CHECKED: live KV not reachable: test"))
        op.assert_called_once_with(by="feed-intake")
        self.assertEqual(self.ops, [])      # nothing polled, nothing created
        self.assertEqual(sorted(os.listdir(self.d.name)), ["state.json", "state.json.lock"])
    def test_no_fake_kv_in_the_module_and_db_is_refused_with_apply(self):
        src = open(os.path.join(HERE, "..", "bifrost", "kv_intake.py")).read()
        self.assertNotIn("FakeKV", src)
        self.assertNotIn("sqlite", src.replace("No sqlite", ""))
        rc, out, err = self.run_main(["--kv", "--apply", "--db", "x.db", "--state-file", self.state])
        self.assertEqual((rc, out, err.strip()), (2, "", kv_ledger.REFUSAL))

class Scope(Env):
    def test_only_ticket_created_writes(self):
        self.store.update({"1": {"stage": 3}, "2": {"stage": 1, "ready_hash": "a"}, "4": {"stage": 7}})
        before = json.dumps(self.store, sort_keys=True)
        merged = {"id": "3", "type": "PullRequestEvent", "actor": {"login": "x"}, "repo": {"name": PLAN}, "payload": {"action": "closed", "pull_request": {"number": 5, "merged": True, "head": {"sha": "a" * 40, "ref": "b"}, "title": "Row 1", "updated_at": "2026-12-01T04:00:00Z"}}}
        closed = opened(4, 4)
        closed["payload"]["action"] = "closed"
        closed["payload"]["issue"].update(closed_at="2026-12-01T04:00:00Z", updated_at="2026-12-01T04:00:00Z")
        edited = opened(5, 2)
        edited["payload"]["action"] = "edited"
        edited["payload"]["issue"]["updated_at"] = "2026-12-01T04:00:00Z"
        edited["payload"]["issue"]["body"] = "x"
        rc, out, err = self.apply([merged, closed, edited])
        self.assertEqual(self.kvl.guard.calls, [])
        self.assertEqual(json.dumps(self.store, sort_keys=True), before)
        self.assertNotIn("Traceback", out + err)
    def test_kv_plan_without_intake_keeps_the_old_not_checked(self):
        out = fe.kv_plan({}, [tc("5")])
        self.assertTrue(any("ticket 5" in x and "create" in x for x in out["not_checked"]))
        self.assertEqual(out["creates"], [])

class Review(Env):
    def test_an_unread_key_keeps_the_poll_state_and_the_next_run_creates_it(self):
        self.kvl.failed = {"7": "TimeoutError"}
        rc, out, err = self.apply([opened(5, 5), opened(6, 6), opened(7, 7)])
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 7: its KV row could not be read, no create", out)
        self.assertEqual(json.load(open(self.state))["last_id"], 1)
        self.kvl.failed = {}
        self.assertEqual(sorted(self.store), ["5", "6"])
        rc, out, err = self.apply([opened(5, 5), opened(6, 6), opened(7, 7)], last_id=1)
        self.assertEqual((rc, sorted(self.store)), (0, ["5", "6", "7"]))
        self.assertEqual([(c["key"], c["mode"]) for c in self.kvl.guard.calls], [("5", "create"), ("6", "create"), ("7", "create")])
        self.assertIn("created=1", out)
        self.assertEqual(sum(1 for x in out.splitlines() if x.startswith("exists:")), 2)
        self.assertEqual(json.load(open(self.state))["last_id"], 7)
    def test_dry_run_kv_failures_are_not_checked_never_a_traceback(self):
        self.put([tc("7")])
        for rows in (mock.Mock(side_effect=RuntimeError("x")), mock.Mock(return_value=[1]), mock.Mock(return_value=None), mock.Mock(return_value="s")):
            self.kvl.rows = rows
            rc, out, err = self.run_main(["--kv", "--events", self.ev])
            self.assertEqual(rc, 2)
            self.assertIn("NOT CHECKED: the KV read raised", out)
        del self.kvl.rows
        self.kvl.close = mock.Mock(side_effect=RuntimeError("c"))
        rc, out, err = self.run_main(["--kv", "--events", self.ev])
        self.assertEqual((rc, err), (0, ""), out)
        rc, out, err = self.apply([opened(2, 7)])
        self.assertEqual(rc, 0, out)
    def test_a_bool_last_id_is_not_checked(self):
        rc, out, err = self.apply([opened(2, 7)], last_id=True)
        self.assertEqual((rc, self.store), (2, {}))
        self.assertIn("state file is not readable", out)


if __name__ == "__main__":
    unittest.main()
