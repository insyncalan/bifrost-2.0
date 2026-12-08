"""Row 2261 (bifrost side): intake creates a ledger row ONLY by sending the Dum-E op ledger.create; the entry rule is one config value; --replay N1,N2,... gives a dry plan then applies.
Fakes only: a fake KV (the dict of test_g11_feed_intake), a fake send that plays the Dum-E consumer, tmp dirs. Nothing live, no NATS, no GitHub.
NOT HERE (tower side, BLOCKED): the guard write of the consumer, wo/dume_cli.py, wo/ledger_cmds.py, wo/state/dume-allow.json (ticket AP1: test_ledger_create_writes_one_stage_0_row_only_through_the_guard and the allow entry)."""
import contextlib
import io
import json
import os
import re
import sys
import unittest
from unittest import mock

import test_g11_feed_intake as base
from test_g11_feed_intake import opened
import feed_events as fe
from bifrost import kv_intake, kv_ledger

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")


def read(rel):
    with open(os.path.join(ROOT, rel)) as f:
        return f.read()


class Mapping(unittest.TestCase):
    """AP1 (the intake side of the op) and AP6."""

    def run_one(self, res):
        calls = []

        def send(**kw):
            calls.append(kw)
            if isinstance(res, Exception):
                raise res
            return res
        row = {"row": 7, "title": "T", "src": "S", "by": "feed-intake"}
        return kv_intake.create_via_dume(send, "7", row, "feed-intake", "why"), calls

    def test_the_op_carries_title_src_by_and_a_stable_key_per_ticket(self):
        (state, _), calls = self.run_one({"status": "done"})
        self.assertEqual(state, "created")
        self.assertEqual(len(calls), 1)
        c = calls[0]
        self.assertEqual((c["op"], c["repo"], c["target"], c["requester"], c["key"]), ("ledger.create", "plan", "7", "feed-intake", "ledger-create-7"))
        self.assertEqual(c["payload"], {"title": "T", "src": "S", "by": "feed-intake"})

    def test_dume_op_mapping_done_noop_and_everything_else(self):
        self.assertEqual(self.run_one({"status": "done"})[0][0], "created")
        self.assertEqual(self.run_one({"status": "noop"})[0][0], "exists")
        for bad in ({"status": "queued"}, {"status": "error"}, {"status": "refused"}, {}, None, "done", RuntimeError("x")):
            (state, text), _ = self.run_one(bad)
            self.assertEqual(state, "not_checked", bad)
            self.assertTrue(text)

    def test_every_new_row_is_read_back_and_an_unreadable_one_is_not_counted(self):
        ev = base.tc("7")
        row = kv_intake.new_row(ev, "T")

        class K:
            def __init__(self, got):
                self.got = got

            def get(self, t):
                if isinstance(self.got, Exception):
                    raise self.got
                return self.got
        self.assertEqual(kv_intake.read_back(K((dict(row), 5)), "7", row), (None, 5))
        self.assertIsNotNone(kv_intake.read_back(K(None), "7", row)[0])
        self.assertIsNotNone(kv_intake.read_back(K(RuntimeError("x")), "7", row)[0])
        self.assertIn("title", kv_intake.read_back(K((dict(row, title="other"), 5)), "7", row)[0])
        for got, shown in ((None, "unreadable"), ((dict(row, title="x"), 1), "differs")):
            res = kv_intake.apply_creates(K(got), [("7", ev)], lambda t: base.doc_reply(t), create=lambda t, r, why: ("created", None))
            self.assertEqual((res["created"], len(res["not_checked"])), ([], 1), shown)
            self.assertIn("NOT CHECKED", res["not_checked"][0])


class Live(base.Env):
    def setUp(self):
        super().setUp()
        os.environ.pop(fe.KILL_ENV, None)
        self.flag = os.path.join(self.d.name, "live.flag")
        with open(self.flag, "w") as f:
            f.write("live\n")
        self.sent = []
        self.titles = {}
        self.closed = set()

    def consumer(self, op, repo, target, payload, requester, key, reason="", wait=90, **kw):
        """The fake Dum-E: issue.get answers; ledger.create stores the row itself (the consumer's job, never intake's)."""
        self.sent.append((op, str(target), payload, requester, key))
        if op == "issue.get":
            r = base.doc_reply(target, title=self.titles.get(str(target), "Title of %s"))
            r["detail"]["_data"][str(target)]["state"] = "closed" if str(target) in self.closed else "open"
            r["detail"]["_data"][str(target)]["labels"] = []
            if str(target) in getattr(self, "prs", ()):
                r["detail"]["_data"][str(target)]["pull_request"] = {"url": "x"}
            return r
        if op == "ledger.create":
            if str(target) in self.store:
                return {"status": "noop"}
            self.store[str(target)] = {"row": int(target), "stage": 0, "stage_numbering": 2, "title": payload["title"], "release": "", "owner": "", "pr": None, "hold": "", "src": payload["src"], "by": payload["by"], "ts": 1, "entered": 1}
            return {"status": "done"}
        raise AssertionError("unexpected op " + op)

    def creates(self):
        return [x for x in self.sent if x[0] == "ledger.create"]

    def run_main(self, args, fetch=None, send=None):      # no create wrapper here: the fake consumer below answers ledger.create itself
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=fetch, send=send, store_reader=lambda t: None)
        return rc, out.getvalue(), err.getvalue()

    def live(self, items, extra=(), floor=True):
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        named = floor and "--entry-config" not in extra      # the entry rule must name min_number (row 2261, the ruling): these tests name --floor 1 unless they test the refusal
        return self.run_main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, *(["--floor", "1"] if named else []), *extra], fetch=self.fetch_of(items), send=self.consumer)


class Intake(Live):
    def test_intake_sends_ledger_create_and_never_writes_in_process(self):
        rc, out, err = self.live([opened(2, 12)])
        self.assertEqual(rc, 0, out + err)
        self.assertEqual([(x[1], x[3], x[4]) for x in self.creates()], [("12", "feed-intake", "ledger-create-12")])
        self.assertEqual(self.kvl.guard.calls, [])      # 0 in-process create writes
        self.assertIn("12", self.store)
        self.assertEqual(kv_intake.create_row(self.kvl, "13", {}, "r")[0], "not_checked")      # the in-process create is refused
        self.assertEqual(self.kvl.guard.calls, [])
        for rel in ("engine/bifrost/kv_intake.py", "tools/feed_events.py"):
            self.assertIsNone(re.search(r"guard\.write\(|mode\s*=\s*[\"']create", read(rel)), rel)      # 0 create write outside the Dum-E consumer

    def test_intake_entry_is_a_config_value_not_a_label_or_floor(self):
        for rel in ("tools/feed_events.py", "engine/bifrost/kv_intake.py"):
            t = read(rel)
            self.assertNotIn("Bifrost 2.0", re.sub(r'"""[\s\S]*?"""', "", t), rel)      # no label name in code (docstrings aside)
            self.assertIsNone(re.search(r"\b2196\b", re.sub(r'"""[\s\S]*?"""', "", t)), rel)      # no floor number in code
        self.assertFalse(hasattr(fe, "FLOOR") or hasattr(fe, "LABEL"))
        self.titles = {}
        rc, out, err = self.live([opened(4, 100), opened(3, 12), opened(2, 2300)], floor=False)      # no --entry-config and no --floor: NOT CHECKED, nothing polled or sent (the ruling: it never enters every new issue)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("NOT CHECKED: the allow-list is empty", out)
        self.assertEqual((self.creates(), self.store), ([], {}))
        floor_cfg = os.path.join(self.d.name, "floor.json")
        with open(floor_cfg, "w") as f:
            json.dump({"min_number": 1}, f)
        rc, out, err = self.live([opened(4, 100), opened(3, 12), opened(2, 2300)], extra=("--entry-config", floor_cfg))      # a floor named: a low number, an unlabelled one, a high one are all accepted
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(sorted(x[1] for x in self.creates()), ["100", "12", "2300"])
        # the label may be a config value; then it decides, and only because the config names it
        cfg = os.path.join(self.d.name, "entry.json")
        with open(cfg, "w") as f:
            json.dump({"min_number": 1, "labels": ["wanted"]}, f)
        self.store.clear()
        self.sent.clear()
        rc, out, err = self.live([opened(2, 12)], extra=("--entry-config", cfg))
        self.assertEqual(self.creates(), [])
        self.assertIn("ticket 12 not labelled wanted", out)
        with open(cfg, "w") as f:
            f.write("[1]")
        rc, out, err = self.live([opened(2, 12)], extra=("--entry-config", cfg))
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", out)

    def test_a_send_that_is_not_done_is_not_checked_and_keeps_the_state(self):
        def queued(op, *a, **k):
            return {"status": "queued"} if op == "ledger.create" else self.consumer(op, *a, **k)
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        rc, out, err = self.run_main(["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "1"], fetch=self.fetch_of([opened(2, 12)]), send=queued)
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: ticket 12", out)
        with open(self.state) as f:
            self.assertEqual(json.load(f), {"last_id": 1})
        self.assertEqual(self.store, {})


class Replay(Live):
    def replay(self, nums, *extra):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(["--kv", "--replay", nums, *extra], send=self.consumer, store_reader=lambda t: None)
        return rc, out.getvalue() + err.getvalue()

    def test_replay_dry_plan_then_apply_refuses_closed_and_existing(self):
        self.store["21"] = {"row": 21, "stage": 3, "title": "old"}
        self.closed = {"22"}
        rc, out = self.replay("20,21,22,20")
        self.assertEqual(rc, 0, out)
        self.assertIn("replay create: 20", out)
        self.assertIn("replay exists: 21", out)
        self.assertRegex(out, r"replay refused: 22 \(the issue is closed\)")
        self.assertEqual(out.count("replay create:"), 1)      # a repeated number is one line
        self.assertEqual(self.creates(), [])      # 0 ops in the dry run
        self.assertEqual(sorted(self.store), ["21"])
        rc, out = self.replay("20,21,22", "--replay-apply")      # no live flag: still dry
        self.assertEqual(self.creates(), [])
        self.assertIn(fe.FLAG_TEXT, out)
        rc, out = self.replay("20,21,22", "--replay-apply", "--live-flag", self.flag)      # row 2261: the flag alone is not the full gate
        self.assertEqual(rc, 2, out)
        self.assertIn("NOT CHECKED: --replay-apply needs the live flag AND the env", out)
        self.assertEqual(self.creates(), [])
        with mock.patch.dict(os.environ, {fe.KILL_ENV: "1"}):
            rc, out = self.replay("20,21,22", "--replay-apply", "--live-flag", self.flag)
        self.assertEqual(rc, 0, out)
        self.assertEqual([(x[1], x[3], x[4]) for x in self.creates()], [("20", "feed-intake", "ledger-create-20")])      # 1 key per ticket; closed and existing not sent
        self.assertEqual(self.store["21"]["title"], "old")
        self.assertEqual(self.store["20"]["stage"], 0)
        self.assertIn("read back equal", out)
        self.assertEqual(self.kvl.guard.calls, [])

    def test_replay_apply_with_only_the_env_or_only_the_flag_sends_nothing(self):
        with mock.patch.dict(os.environ, {fe.KILL_ENV: "1"}):
            rc, out = self.replay("20", "--replay-apply")      # env but no flag: dry
        self.assertIn(fe.FLAG_TEXT, out)
        rc, out = self.replay("20", "--replay-apply", "--live-flag", self.flag)      # flag but no env: NOT CHECKED
        self.assertEqual(rc, 2, out)
        self.assertIn("BIFROST_FEED_INTAKE_LIVE", out)
        with mock.patch.dict(os.environ, {fe.KILL_ENV: "0"}):
            rc, out = self.replay("20", "--replay-apply", "--live-flag", self.flag)
        self.assertEqual(rc, 2, out)
        self.assertEqual((self.creates(), self.store), ([], {}))

    def test_replay_skips_a_pull_request(self):
        self.prs = {"40"}
        rc, out = self.replay("40,41")
        self.assertIn("replay refused: 40 (a pull request, not an issue)", out)
        self.assertIn("replay create: 41", out)
        with mock.patch.dict(os.environ, {fe.KILL_ENV: "1"}):
            rc, out = self.replay("40,41", "--replay-apply", "--live-flag", self.flag)
        self.assertEqual([x[1] for x in self.creates()], ["41"])      # the PR is never sent

    def test_replay_refuses_bad_numbers_and_an_unreadable_state(self):
        for bad in ("0", "-5", "12a", "1,,2", ""):
            rc, out = self.replay(bad)
            self.assertEqual(rc, 1, bad)
            self.assertIn("REFUSED", out)
        self.assertEqual(self.sent, [])

        def noop_state(op, repo, target, *a, **k):
            r = base.doc_reply(target)
            return r
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = fe.main(["--kv", "--replay", "30"], send=noop_state, store_reader=lambda t: None)
        self.assertIn("replay refused: 30 (NOT CHECKED", out.getvalue())
        self.assertEqual(rc, 2)


BACKFILL = [2069, 2073, 2081, 2098, 2102, 2104, 2138, 2197, 2198, 2201, 2202, 2203, 2204, 2205, 2206, 2207, 2208, 2211, 2217, 2218, 2219, 2220, 2221, 2222, 2223, 2224, 2225, 2226, 2227, 2229, 2231, 2232, 2233, 2234, 2235, 2236, 2238]      # AP5, 37 numbers
LIVE_ENV = {fe.KILL_ENV: "1"}


class GapRows(Live):
    """Row 2261 gap (DoD-1, DoD-5, DoD-6, bifrost side). These pin the fake Dum-E consumer (dume_create_fake.wrap on the recording guard) and the intake/replay/ready_driver code of THIS repo, NOT the tower: the real guard write of wo/dume_consumer.py, wo/dume_cli.py, wo/ledger_cmds.py, the allow entry in wo/state/dume-allow.json and the live `ledger.py verify` are tower-only and are not tested here."""

    def wrapped(self):
        from tests import dume_create_fake
        return dume_create_fake.wrap(lambda *a, **k: self.fail("only ledger.create goes through here"), self.kvl)

    def send_create(self, ticket, send=None, title="T"):
        row = {"row": int(ticket), "title": title, "src": "https://github.com/insyncalan/clark-plan/issues/%s" % ticket, "by": "feed-intake", "ts": 1700000000}
        return kv_intake.create_via_dume(send or self.wrapped(), str(ticket), row, "feed-intake", "why"), row

    def test_ledger_create_writes_one_stage_0_row_only_through_the_guard(self):
        (state, _), row = self.send_create(12)
        self.assertEqual(state, "created")
        self.assertEqual([(c["key"], c["mode"], c["by"]) for c in self.kvl.guard.calls], [("12", "create", "feed-intake")])      # one write, only mode create
        stored = self.store["12"]
        self.assertEqual(sorted(stored), sorted(kv_intake.ROW_KEYS))      # exactly the 12 fields of AP1
        self.assertEqual((stored["row"], stored["stage"], stored["stage_numbering"], stored["release"], stored["owner"], stored["pr"], stored["hold"], stored["by"], stored["title"]), (12, 0, 2, "", "", None, "", "feed-intake", "T"))
        self.assertEqual((stored["ts"], stored["entered"]), (1700000000, 1700000000))
        self.assertEqual(len(self.store), 1)
        self.assertEqual(kv_intake.read_back(self.kvl, "12", dict(row, stage=0, stage_numbering=2, release="", owner="", pr=None, hold=""))[0], None)

    def test_a_repeated_key_and_an_existing_row_write_nothing(self):
        send = self.wrapped()
        self.assertEqual(self.send_create(12, send)[0][0], "created")
        first = json.dumps(self.store["12"], sort_keys=True)
        rev = dict(self.kvl.guard.revs)
        self.assertEqual(self.send_create(12, send, title="changed")[0][0], "exists")      # the same key twice: no second write
        self.assertEqual((json.dumps(self.store["12"], sort_keys=True), self.kvl.guard.revs), (first, rev))
        self.store["21"] = dict(base.OTHER_ROW, row=21, stage=3, title="old")      # an existing row is refused and not changed
        before = json.dumps(self.store["21"], sort_keys=True)
        self.assertEqual(self.send_create(21, send, title="new")[0][0], "exists")
        self.assertEqual(json.dumps(self.store["21"], sort_keys=True), before)
        self.assertEqual(sorted(self.store), ["12", "21"])
        self.assertEqual(sorted(c["mode"] for c in self.kvl.guard.calls), ["create", "create", "create"])      # every attempt went through the guard as a create, none as an update

    def test_a_bad_ticket_number_is_refused(self):
        for bad in ("0", "-5", "12a"):
            self.assertIsNone(kv_intake.ticket_of({"ticket": bad}), bad)
            rc, out = Replay.replay(self, bad)
            self.assertEqual(rc, 1, bad)
            self.assertRegex(out, r"REFUSED: --replay .* is not an issue number")
            self.assertIn("nothing sent", out)
        self.assertEqual((self.sent, self.store, self.kvl.guard.calls), ([], {}, []))      # nothing read, nothing sent, nothing written

    def test_backfill_list_creates_stage_0_and_ready_only_after_lint_and_stamp(self):
        from bifrost import ready, ready_driver
        nums = ",".join(str(n) for n in BACKFILL)
        self.assertEqual(len(BACKFILL), 37)
        rc, out = Replay.replay(self, nums)      # the dry plan first
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(int(m) for m in re.findall(r"replay create: (\d+)", out)), BACKFILL)
        self.assertIn("create=37 exists=0 refused=0, 0 sent", out)
        self.assertEqual((self.creates(), self.store), ([], {}))
        with mock.patch.dict(os.environ, LIVE_ENV):      # then the apply
            rc, out = Replay.replay(self, nums, "--replay-apply", "--live-flag", self.flag)
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(int(k) for k in self.store), BACKFILL)
        self.assertEqual({r["stage"] for r in self.store.values()}, {0})      # 37 rows at stage 0, none moved to Ready by the replay
        self.assertEqual(len(self.creates()), 37)
        self.assertEqual(self.kvl.guard.calls, [])      # nothing written in this process
        # Ready only after the lint and a current stamp: the driver proposes a move for a compliant stage 0 row and for no other
        fx = os.path.join(HERE, "fixtures", "ready")
        with open(os.path.join(fx, "pass_ten.md")) as f:
            good = f.read()
        with open(os.path.join(fx, "fail_four.md")) as f:
            bad = f.read()
        ok = {"pass": True, "codes": [], "stamp": "current"}

        def tk(body, lint=ok):
            return {"stage": 0, "body": body, "lead": "Lead", "lint": lint, "stored_hash": ready.five_items_hash(good), "created": 0}
        tickets = {str(n): tk(good) for n in BACKFILL}
        tickets["2069"] = tk(bad)      # fails the ready lint
        tickets["2073"] = tk(good, {"pass": True, "codes": [], "stamp": "none"})      # no REVIEW stamp
        tickets["2081"] = tk(good, {"pass": True, "codes": [], "stamp": "stale"})      # stale stamp
        tickets["2098"] = tk(good, {"pass": False, "codes": ["X"], "stamp": "current"})      # fails the board lint
        tickets["2102"] = tk(None)      # no body: NOT CHECKED
        moved = []
        rep = ready_driver.drive(tickets, now=10, live=True, send=lambda j: None, move=moved.append)
        self.assertEqual(sorted(moved), sorted(str(n) for n in BACKFILL if n not in (2069, 2073, 2081, 2098, 2102)))      # 32 moves
        self.assertEqual(len(moved), 32)
        self.assertEqual([j["ticket"] for j in rep["jobs"]], ["2069", "2073", "2081", "2098"])      # the failing ones stay at stage 0, named with their reasons
        self.assertEqual([x["ticket"] for x in rep["not_checked"]], ["2102"])
        self.assertEqual({r["stage"] for r in self.store.values()}, {0})      # the driver is handed a move writer; the rows of the replay were never edited

    def test_every_new_row_is_read_back_and_verify_has_0_failing(self):
        nums = ",".join(str(n) for n in BACKFILL)
        with mock.patch.dict(os.environ, LIVE_ENV):
            rc, out = Replay.replay(self, nums, "--replay-apply", "--live-flag", self.flag)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("read back equal"), 37)      # 37 rows read back
        self.assertNotIn("NOT CHECKED", out)
        for k, r in self.store.items():      # the row invariants the tower verify reads (I1 row == key, I2 empty release/owner/hold, pr None, int ts): this pins the fake rows only, the live `ledger.py verify` is tower-only
            self.assertEqual(str(r["row"]), k)
            self.assertEqual((r["release"], r["owner"], r["hold"], r["pr"], r["stage"], r["stage_numbering"]), ("", "", "", None, 0, 2))
            self.assertIs(type(r["ts"]), int)
        # a row that cannot be read back is NOT CHECKED and never counted as created
        self.store.clear()
        self.sent.clear()
        plain = self.consumer

        def unreadable_after_write(op, repo, target, *a, **k):
            r = plain(op, repo, target, *a, **k)
            if op == "ledger.create" and str(target) == "2069":
                self.kvl.get_fails.add("2069")      # the write was answered done, the row can no longer be read
            return r
        self.consumer = unreadable_after_write
        with mock.patch.dict(os.environ, LIVE_ENV):
            rc, out = Replay.replay(self, "2069,2073", "--replay-apply", "--live-flag", self.flag)
        self.assertEqual(rc, 2, out)
        self.assertRegex(out, r"NOT CHECKED[^\n]*2069")
        self.assertEqual(out.count("read back equal"), 1)
        self.assertIn("created=1 not_checked=1", out)


if __name__ == "__main__":
    unittest.main()
