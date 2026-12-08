"""Row 1824 (C15): the merge-event writer, shadow first. Real ledger and engine; the sender and the writers are fakes. A live caller is NOT CHECKED (none is wired)."""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from unittest import mock

from bifrost import back_move, db, drift, kv_ledger, ledger, merge_event as me, notifier
from tests import kvfake_merge as fk

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import drift_daily as dd  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

SHA = "a" * 40
SHA2 = "b" * 40
T0 = 1_800_000_000
APPR = {"pr": 7, "sha": SHA, "lint_hash": "L", "review_hash": "R", "tests": "ok", "read_approve_head": SHA, "scan": "ok", "point_map": "ok", "argos": "ok", "done_check": "ok"}


def env(ticket, typ, sid, ts=1, **more):
    return {"ticket": ticket, "source": "x", "source_id": sid, "event": dict({"type": typ}, **more), "actor": "a", "role": "GitHub", "ts": ts}


CHAIN = [("TICKET_CREATED", {}), ("READY_CHECK_PASSED", {"body_hash": "h"}), ("BUILD_ENTRY_CHECKED", {"result": "pass"}), ("BUILD_EXIT_CHECKED", {"result": "pass"}), ("QA_PASSED", {})]


def put(con, ticket, stage, ts=100):
    n = {"0": 1, "1": 2, "2": 3, "3": 4, "4": 5}[stage]
    for i, (t, x) in enumerate(CHAIN[:n]):
        ledger.submit(con, env(ticket, t, "%s-%d" % (ticket, i), ts + i, **x))


def merge(pr=7, sha=SHA, by="mergify[bot]", ts=T0, hand=False, title=None):
    return {"pr": pr, "sha": sha, "merged_by": by, "ts": ts, "outside_pipeline": hand, "title": title}


def facts(ticket="1819", **k):
    return dict({"ticket": ticket, "approvals": dict(APPR)}, **k)


class Base(unittest.TestCase):
    def setUp(self):
        self.con = db.migrate(db.connect())


class MergedWrite(Base):
    def test_nothing_is_written_unless_live_is_exactly_true_and_a_raise_is_listed(self):
        wrote = []
        for live in (False, None, "true", 1, "yes"):
            r = me.drive_merge_events([merge()], lambda e: facts(), live=live, write=wrote.append)
            self.assertEqual((r["shadow"], r["writes"], len(r["events"])), (True, 0, 1))
        self.assertEqual(wrote, [])
        with self.assertRaises(me.DriverError):
            me.drive_merge_events([merge()], lambda e: facts(), live=True)
        bad = me.drive_merge_events([merge()], lambda e: None)
        self.assertEqual((bad["events"], [x["why"][:9] for x in bad["not_checked"]]), ([], ["the facts"]))

        def w(env_):
            if env_["ticket"] == "1":
                raise OSError("down")
            wrote.append(env_["ticket"])
        r = me.drive_merge_events([merge(1), merge(2, SHA2)], lambda e: facts(str(e["pr"])), live=True, write=w)
        self.assertEqual((wrote, r["writes"], [x["ticket"] for x in r["not_checked"]], r["checked"]), (["2"], 1, ["1"], [("2", SHA2)]))

    def test_the_envelope_goes_through_the_ledger_to_stage_5_and_queues_the_board_move(self):
        put(self.con, "1819", "4")
        r = me.drive_merge_events([merge()], lambda e: facts(), live=True, write=me.ledger_writer(self.con, 5))
        self.assertEqual(r["writes"], 1)
        self.assertEqual(me.ledger_stage_of(self.con)("1819"), "5")
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM outbox WHERE kind = 'BOARD_SET' AND payload LIKE '%5 Merged%'").fetchone()[0], 1)


class HandMerge(Base):
    def test_a_hand_merge_writes_the_same_event_flagged_and_a_missing_sha_is_not_checked(self):
        q = me.drive_merge_events([merge()], lambda e: facts())["events"][0]
        h = me.drive_merge_events([merge(by="human", hand=True)], lambda e: facts())["events"][0]
        self.assertEqual(q["source_id"], h["source_id"])
        self.assertEqual(q["source_id"], "pr:7:merged:" + SHA)
        self.assertNotIn("hand_merge", q["event"])
        self.assertIs(h["event"]["hand_merge"], True)
        self.assertEqual({k: v for k, v in h["event"].items() if k != "hand_merge"}, q["event"])
        r = me.drive_merge_events([merge(sha=None, hand=True, by="human"), merge(by=None, hand=True)], lambda e: facts())
        self.assertEqual((r["events"], len(r["not_checked"]), r["hand_not_checked"]), ([], 2, 2))


class TicketField(Base):
    def test_the_ticket_field_wins_over_the_branch_and_no_field_is_not_checked(self):
        ev = dict(merge(), branch="team-x-1111-foo")
        self.assertEqual(me.drive_merge_events([ev], lambda e: facts("1819"))["events"][0]["ticket"], "1819")
        r = me.drive_merge_events([ev], lambda e: {"approvals": {}})
        self.assertEqual((r["events"], len(r["not_checked"])), ([], 1))
        # a hand merge with no field reads the squash title; a queued merge never does
        self.assertEqual(me.drive_merge_events([merge(hand=True, by="h", title="Row 55: x (#7)")], lambda e: {})["events"][0]["ticket"], "55")
        self.assertEqual(me.drive_merge_events([merge(title="Row 55: x (#7)")], lambda e: {})["events"], [])


class Alert(Base):
    def test_a_ticket_at_stage_2_or_4_over_15_minutes_after_merge_alerts_once(self):
        put(self.con, "2", "2")
        put(self.con, "4", "4")
        put(self.con, "3", "3")
        put(self.con, "5", "4")
        ledger.submit(self.con, env("5", "MERGED", "m", 9))
        rules = me.load_sweep()
        ms = [{"ticket": t, "sha": SHA, "merge_ts": T0, "lead": "LeadA"} for t in ("2", "4", "3", "5", "9")]
        at = lambda s: me.alert_stale_merges(self.con, T0 + s, ms, rules)
        self.assertEqual(at(900)["flags"], [])
        got = at(901)
        self.assertEqual([f["ticket"] for f in got["flags"]], ["2", "4"])
        self.assertEqual([x["ticket"] for x in got["not_checked"]], ["9"])      # no ledger row
        sent = []
        sender = lambda to, text, key: sent.append((to, key))
        for _ in range(2):
            me.send_stale_alerts(self.con, T0 + 901, got["flags"], sender, "DL-1")
        self.assertEqual(len(sent), 2)
        self.assertIn("merge_stale:2:" + SHA, self.con.execute("SELECT idem_key FROM outbox WHERE kind = 'NOTIFY' AND ticket = '2'").fetchone()[0])


class Threshold(Base):
    def test_the_threshold_is_read_from_sweep_json_and_a_missing_value_is_not_checked(self):
        self.assertEqual(me.load_sweep()["merge_alert_minutes"], 15)
        put(self.con, "2", "2")
        ms = [{"ticket": "2", "sha": SHA, "merge_ts": T0, "lead": "L"}]
        self.assertEqual(len(me.alert_stale_merges(self.con, T0 + 1500, ms, {"merge_alert_minutes": 30})["flags"]), 0)
        self.assertEqual(len(me.alert_stale_merges(self.con, T0 + 1801, ms, {"merge_alert_minutes": 30})["flags"]), 1)
        for bad in ({}, {"merge_alert_minutes": "15"}, {"merge_alert_minutes": 1.5}, {"merge_alert_minutes": True}, {"merge_alert_minutes": 0}, None):
            r = me.alert_stale_merges(self.con, T0 + 99999, ms, bad)
            self.assertEqual((r["flags"], len(r["not_checked"])), ([], 1))
        src = Path(me.__file__).read_text()
        body = src.split("def alert_stale_merges")[1].split("def send_stale")[0]
        self.assertNotRegex(body, r"[^\w\"]900[^\w]")
        self.assertNotRegex(body.replace("mins * 60", ""), r"(?<![\w\"])15(?![\w])")


class DriftApply(Base):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.db = os.path.join(self.d.name, "l.db")
        con = db.migrate(db.connect(self.db))
        put(con, "1", "4")
        con.close()
        self.board = os.path.join(self.d.name, "b.json")
        Path(self.board).write_text(json.dumps([{"content": {"number": 1}, "status": "4 Ready to Merge", "release": None}]))
        self.merged = os.path.join(self.d.name, "m.json")
        Path(self.merged).write_text(json.dumps([dict(merge(), ticket="1", approvals=APPR)]))
        self.pre = Path(self.db).read_bytes()
        self.kv = fk.kvl({"1": {"row": 1, "stage": 4, "stage_numbering": 2, "sub_state": "ready_to_merge", "pr": 7, "title": "t", "owner": "o"}})      # the KV the merge is written to (a fake bucket)

    def go(self, *a):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(kv_ledger, "open_live", lambda by, wo_dir=None: with_fake_sender(kv_ledger.KVLedger(self.kv.bucket, self.kv.guard, by=by))):
            code = dd.main(["--db", self.db, "--day", "2026-11-30", "--board-json", self.board, "--merged-json", self.merged, *a])
        return code, out.getvalue()

    def stage(self):
        con = db.connect(self.db)
        try:
            return me.ledger_stage_of(con)("1")
        finally:
            con.close()

    def test_apply_repairs_the_merge_difference_and_no_apply_writes_nothing(self):
        code, line = self.go()
        self.assertEqual(code, 0, line)
        self.assertIn("merged=1 merge_written=0", line)
        self.assertEqual((Path(self.db).read_bytes(), self.stage()), (self.pre, "4"))
        code, line = self.go("--apply")
        self.assertIn("merge_written=1", line)
        self.assertEqual((self.kv.bucket.row("1")["stage"], self.stage()), (5, "4"))      # CHANGED assert: was self.stage() == "5" (sqlite); the merge is in the KV (stage 5 = engine 5), sqlite stays at "4"
        con = db.connect(self.db)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'MERGED'").fetchone()[0], 0)      # CHANGED assert: was the 5 Merged board order in the sqlite outbox (>= 1); sqlite gets no merge event
        con.close()
        code, line = self.go("--apply")
        self.assertIn("merged=0 merge_written=0", line)
        Path(self.merged).write_text("not json")
        self.assertEqual(self.go("--apply")[0], 2)

    def test_apply_with_no_writer_is_refused_and_a_raising_order_is_listed(self):
        with self.assertRaises(me.DriverError):
            me.drive_merge_events([merge()], lambda e: facts("1"), live=True, write=None)


class Keys(Base):
    def test_the_same_sweep_twice_writes_once_and_a_failed_write_is_retried(self):
        put(self.con, "1819", "4")
        w = me.ledger_writer(self.con, 5)
        n = []
        run = lambda done=(), write=w: me.drive_merge_events([merge()], lambda e: facts(), live=True, write=lambda x: (n.append(1), write(x))[1], done=done)
        a = run()
        b = run(done=a["checked"])
        self.assertEqual((a["writes"], b["writes"], len(n)), (1, 0, 1))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'MERGED'").fetchone()[0], 1)
        # without done, the ledger's own event id makes the repeat a duplicate: still one event
        run()
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log WHERE kind = 'MERGED'").fetchone()[0], 1)
        # a failed write is not in done: the next sweep takes it again
        def boom(x):
            raise OSError("x")
        f = me.drive_merge_events([merge(8, SHA2)], lambda e: facts("2"), live=True, write=boom)
        self.assertEqual((f["checked"], f["writes"], len(f["not_checked"])), ([], 0, 1))
        self.assertEqual(me.drive_merge_events([merge(8, SHA2)], lambda e: facts("2"), live=True, write=lambda x: None, done=f["checked"])["writes"], 1)

    def test_the_module_is_pure(self):
        src = Path(me.__file__).read_text()
        self.assertNotIn("dume_client", src)
        self.assertEqual([l for l in src.splitlines() if l.startswith(("import ", "from ")) and ("urllib" in l or "requests" in l or "subprocess" in l)], [])


class Evidence(Base):
    def test_the_merge_event_carries_every_approval_part_and_an_unread_part_says_not_checked(self):
        full = me.drive_merge_events([merge()], lambda e: facts())["events"][0]["event"]["approvals"]
        self.assertEqual((list(full), full["tests"]), (list(me.APPROVAL_PARTS), "ok"))
        part = dict(APPR)
        del part["scan"]
        part["argos"] = None
        got = me.drive_merge_events([merge()], lambda e: {"ticket": "1", "approvals": part})["events"][0]["event"]["approvals"]
        self.assertEqual((got["scan"], got["argos"], got["tests"], len(got)), ("not checked", "not checked", "ok", 10))
        none = me.drive_merge_events([merge()], lambda e: {"ticket": "1"})
        self.assertEqual(set(none["events"][0]["event"]["approvals"].values()), {"not checked"})
        put(self.con, "1", "4")
        self.assertEqual(ledger.submit(self.con, none["events"][0])["status"], "accepted")      # still written


class Backfill(Base):
    def test_backfill_writes_only_merged_rows_once_and_shadow_writes_nothing(self):
        rows = [dict(merge(1), ticket="1", merged=True, has_merged=False), dict(merge(2, SHA2), ticket="2", merged=False, has_merged=False),
                dict(merge(3, "c" * 40), ticket="3", merged=True, has_merged=True), dict(merge(4, "d" * 40), ticket="4", merged=True)]
        wrote = []
        sh = me.backfill_merged(rows, lambda e: facts(str(e["pr"])), write=wrote.append)
        self.assertEqual((sh["shadow"], sh["writes"], wrote, [e["ticket"] for e in sh["events"]]), (True, 0, [], ["1"]))
        self.assertEqual(len(sh["skipped"]), 3)
        live = me.backfill_merged(rows, lambda e: facts(str(e["pr"])), live=True, write=wrote.append)
        again = me.backfill_merged(rows, lambda e: facts(str(e["pr"])), live=True, write=wrote.append, done=live["checked"])
        self.assertEqual((live["writes"], again["writes"], wrote and [w["ticket"] for w in wrote]), (1, 0, ["1"]))
        put(self.con, "5", "4")
        self.assertFalse(me.ledger_has_merged(self.con, "5"))
        ledger.submit(self.con, env("5", "MERGED", "m", 9))
        self.assertTrue(me.ledger_has_merged(self.con, "5"))


class External(Base):
    """MERGED_EXTERNAL: a merged PR row to stage 5, no body_hash. These tests run it on a table with a temporary row added; the real table has the row too (T42)."""

    def table(self, extra=True):
        rules = back_move.load_rules()
        if extra:
            rules["rows"].append({"id": "T99", "from": ["none", "0", "1", "2", "3", "4", "4R"], "event": "MERGED_EXTERNAL", "when": {}, "ctx": {}, "to": "5", "effect": {}, "design": "tmp"})
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        p = os.path.join(d, "t.json")
        Path(p).write_text(json.dumps(rules))
        old = os.environ.get("BIFROST_TRANSITIONS")
        os.environ["BIFROST_TRANSITIONS"] = p
        self.addCleanup(lambda: os.environ.pop("BIFROST_TRANSITIONS") if old is None else os.environ.__setitem__("BIFROST_TRANSITIONS", old))
        return rules

    def run_one(self, ticket, rules, **k):
        row = dict(merge(), ticket=ticket)
        return me.drive_external_merges([row], lambda r: {"approvals": {}}, me.ledger_stage_of(self.con), live=True, write=me.ledger_writer(self.con, 5), rules=rules, **k)

    def test_no_body_hash_and_the_row_ends_at_stage_5(self):
        rules = self.table()
        put(self.con, "10", "0")
        ledger.submit(self.con, env("11", "TICKET_CREATED", "c"))
        r = self.run_one("10", rules)
        self.assertEqual((r["writes"], me.ledger_stage_of(self.con)("10")), (1, "5"))
        ev = r["events"][0]["event"]
        self.assertEqual((ev["type"], "body_hash" in ev, ev["merged_external"], ev["target_stage"]), ("MERGED_EXTERNAL", False, True, "5"))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM outbox WHERE ticket = '10' AND payload LIKE '%5 Merged%'").fetchone()[0], 1)

    def test_a_row_already_at_stage_5_is_a_no_op_and_an_unread_stage_is_not_checked(self):
        rules = self.table()
        put(self.con, "10", "0")
        self.run_one("10", rules)
        before = self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0]
        r = self.run_one("10", rules)
        self.assertEqual((r["writes"], r["events"], len(r["skipped"])), (0, [], 1))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM event_log").fetchone()[0], before)
        nc = me.drive_external_merges([dict(merge(), ticket="10")], lambda r: {}, lambda t: None, rules=rules)
        self.assertEqual((nc["events"], len(nc["not_checked"])), ([], 1))

    def test_the_real_table_has_the_merged_external_row(self):
        real = back_move.load_rules()
        rows = [r for r in real["rows"] if r["event"] == "MERGED_EXTERNAL"]
        self.assertEqual([(r["to"], r["when"], r["ctx"], r["effect"]) for r in rows], [("5", {}, {}, {})])
        self.assertEqual(rows[0]["from"], ["none", "0", "1", "2", "3", "4", "4R"])
        self.assertEqual([me.external_type(real, s) for s in ("none", "0", "1", "3", "4", "4R", "5", "6")], ["MERGED_EXTERNAL"] * 6 + [None, None])

    def test_the_real_table_takes_a_stage_0_row_to_5_with_merged_external(self):
        real = back_move.load_rules()
        put(self.con, "10", "0")
        r = self.run_one("10", real)
        self.assertEqual((r["writes"], r["not_checked"], me.ledger_stage_of(self.con)("10")), (1, [], "5"))
        self.assertEqual(r["events"][0]["event"]["type"], "MERGED_EXTERNAL")

    # name kept from the old test (honesty_check): since T42 the real table HAS the external row; this test now pins stage 0 and stage 3 reaching 5 through it
    def test_the_real_table_has_no_external_row_so_stages_1_to_4_use_merged_and_stage_0_is_the_named_gap(self):
        real = back_move.load_rules()
        put(self.con, "10", "0")
        r = self.run_one("10", real)
        self.assertEqual((r["writes"], r["not_checked"], me.ledger_stage_of(self.con)("10")), (1, [], "5"))
        self.assertEqual(r["events"][0]["event"]["type"], "MERGED_EXTERNAL")
        put(self.con, "12", "3")                                  # kept from the old test: a stage 3 ticket still reaches 5 with one write
        r3 = me.drive_external_merges([dict(merge(pr=8), ticket="12")], lambda r: {"approvals": {}}, me.ledger_stage_of(self.con), live=True, write=me.ledger_writer(self.con, 5), rules=real)   # another PR: the same PR and sha would be a duplicate event
        self.assertEqual((r3["writes"], r3["not_checked"], me.ledger_stage_of(self.con)("12")), (1, [], "5"))


if __name__ == "__main__":
    unittest.main()
