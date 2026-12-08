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
        named = floor and "--entry-config" not in extra      # the entry rule must name min_number (row 2261, Jarvis ruling): these tests name --floor 1 unless they test the refusal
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
        rc, out, err = self.live([opened(4, 100), opened(3, 12), opened(2, 2300)], floor=False)      # no --entry-config and no --floor: NOT CHECKED, nothing polled or sent (Jarvis ruling: it never enters every new issue)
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


if __name__ == "__main__":
    unittest.main()
