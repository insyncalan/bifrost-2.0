"""Row 1883: after a KV merge the board Status becomes '5 Merged' through a Dum-E project.field.set order. No field on the KV row: the sweeper in tools/merge_tick.py re-derives the order from the rows (stage 5/6) and the board each run, so a lost order is sent again.
Fake bucket under the real KVLedger and guard.write, a fake board file, a fake client that records its calls. Nothing real is opened or sent."""
import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from tests import kvfake_merge as fk  # noqa: E402
from tests.test_kv_merge_event import col, krow, SHA  # noqa: E402
import board_apply  # noqa: E402
import merge_tick  # noqa: E402
from tests.fake_stage_sender import with_fake_sender  # noqa: E402

REPO = "insyncalan/clark-plan"
FIELD = 4242
OPT = "OPT_MERGED"
OPTIONS = {"status": {"5 Merged": OPT, "4 In Review": "OPT_REV"}}


def item(n, status):
    return {"id": "PVTI_%d" % n, "type": "Issue", "status": status, "content": {"repository": REPO, "number": n}}


class Client:
    def __init__(self, fail=(), raises=()):
        self.calls, self.fail, self.raises = [], set(fail), set(raises)

    def __call__(self, op, pl, key):
        self.calls.append((op, pl, key))
        if any(":%s:" % t in key for t in self.raises):
            raise RuntimeError("dume down")
        if any(":%s:" % t in key for t in self.fail):
            return {"status": "error"}
        return {"status": "done"}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)

    def path(self, name, data):
        p = os.path.join(self.d.name, name)
        Path(p).write_text(json.dumps(data))
        return p

    def reopen(self, k):
        """the tool closes its KV handle each run: a fresh handle on the same fake bucket (and the same guard) is the next run"""
        n = with_fake_sender(fk.kv_ledger.KVLedger(k.bucket, k.guard, by="t"))
        n.bucket = k.bucket
        return n

    def run_tick(self, k, events, board, client, send=True, extra=()):
        argv = ["--kv", "--events", self.path("e.json", events), "--board-json", self.path("b.json", board)]
        if send:
            argv += ["--status-field", str(FIELD), "--options", self.path("o.json", OPTIONS), "--send"]
        argv += list(extra)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(sqlite3, "connect", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("sqlite touched"))):
            rc = merge_tick.main(argv, opener=lambda by: self.reopen(k), client=client)
        return rc, out.getvalue()


class Sweeper(Base):
    def test_a_merge_then_one_sweep_sends_exactly_one_merged_order(self):
        k = fk.kvl({"1": krow()})
        c = Client()
        rc, out = self.run_tick(k, [col()], [item(1, "4 In Review")], c)
        self.assertEqual(rc, 0, out)
        self.assertEqual(c.calls, [("project.field.set", {"project": 3, "item_id": "PVTI_1", "field_id": FIELD, "value": OPT}, "BOARD_SET:1:status:merged:" + SHA[:8])])
        self.assertIn("board sweep send orders=1 sent=1 same=0 not_checked=0", out)

    def test_rerun_with_the_board_merged_sends_none_and_a_lost_order_is_sent_again_with_the_same_key(self):
        k = fk.kvl({"1": krow()})
        c = Client(fail=["1"])
        rc, out = self.run_tick(k, [col()], [item(1, "4 In Review")], c)
        self.assertEqual(rc, 2)                       # the first send failed: listed, retried
        self.assertIn("NOT CHECKED: ticket 1: client said error (retried at the next run)", out)
        rev = k.bucket.rev
        c2 = Client()
        rc, out = self.run_tick(k, [col()], [item(1, "4 In Review")], c2)      # row already merged (writes 0), board still old
        self.assertEqual((rc, [x[2] for x in c2.calls]), (0, ["BOARD_SET:1:status:merged:" + SHA[:8]]))
        self.assertEqual(c2.calls[0][2], c.calls[0][2])
        c3 = Client()
        rc, out = self.run_tick(k, [col()], [item(1, "5 Merged")], c3)          # the board now shows 5 Merged
        self.assertEqual((rc, c3.calls, k.bucket.rev), (0, [], rev))

    def test_refused_merges_leave_no_order(self):
        k = fk.kvl({"2": krow(stage=4, stage_numbering=2, pr=8), "3": krow(stage=0, stage_numbering=2, sub=None, pr=9), "4": krow(stage=4, stage_numbering=2, pr=99)})
        evs = [col("2", pr=8, sha="b" * 40), col("3", pr=9, sha="d" * 40, by="human", outside=True), col("5", pr=3, sha="e" * 40), col("4", pr=4, sha="f" * 40)]
        c = Client()
        rc, out = self.run_tick(k, evs, [item(2, "4 In Review"), item(3, "0 Backlog"), item(4, "4 In Review")], c)
        # row 1965: the numbering 2 row (ticket 2) is no longer refused, it is written to 5 and its one order is sent; the three real refusals (3, 5, 4) still leave no order and no write
        self.assertEqual((rc, [(x[1]["item_id"], x[1]["value"]) for x in c.calls], k.bucket.updates), (2, [("PVTI_2", "OPT_MERGED")], ["2"]))
        self.assertEqual(k.bucket.row("2")["stage"], 5)
        for t in ("3", "5", "4"):
            self.assertIn("NOT CHECKED: ticket %s:" % t, out)
        self.assertNotIn("ticket 2:", out.split("board sweep")[0])

    def test_a_guard_refusal_and_a_cas_conflict_leave_no_order(self):
        k = fk.kvl({"1": krow()})
        k.bucket.before_update = lambda key: (_ for _ in ()).throw(fk.WrongLast("wrong last sequence"))
        c = Client()
        rc, out = self.run_tick(k, [col()], [item(1, "4 In Review")], c)
        self.assertEqual((rc, c.calls, k.bucket.row("1")["stage"]), (2, [], 4))
        k2 = fk.kvl({"1": krow()})
        k2.guard = type("G", (), {"write": staticmethod(lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("guard refuses")))})
        c = Client()
        rc, out = self.run_tick(k2, [col()], [item(1, "4 In Review")], c)
        self.assertEqual((rc, c.calls), (2, []))

    def test_a_row_at_stage_7_with_no_merge_sha_is_not_checked_and_has_no_order(self):
        k = fk.kvl({"1": krow(stage=5, stage_numbering=2, sub=None)})
        c = Client()
        rc, out = self.run_tick(k, [], [item(1, "4 In Review")], c)
        self.assertEqual((rc, c.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 1: no merge sha on the row (no order)", out)

    def test_an_unmerged_row_with_a_lagging_board_gets_no_merged_order(self):
        k = fk.kvl({"1": krow()})
        c = Client()
        rc, out = self.run_tick(k, [], [item(1, "1 Ready for Build")], c)
        self.assertEqual((rc, c.calls), (0, []))
        self.assertIn("board sweep send orders=0 sent=0 same=0 not_checked=0", out)

    def test_board_equals_the_kv_after_the_tick(self):
        k = fk.kvl({"1": krow(), "2": krow(pr=8)})
        c = Client()
        self.run_tick(k, [col("1"), col("2", pr=8, sha="b" * 40)], [item(1, "4 In Review"), item(2, "4 In Review")], c)
        self.assertEqual(sorted(x[2] for x in c.calls), ["BOARD_SET:1:status:merged:" + SHA[:8], "BOARD_SET:2:status:merged:" + "b" * 8])
        items = [item(1, "5 Merged"), item(2, "5 Merged")]
        import shadow_daily
        out = board_apply.kv_plan(k.rows(), shadow_daily.board_from_items(items), board_apply.item_ids(items))
        self.assertEqual((out["orders"], out["same"]), ([], 2))

    def test_a_client_that_raises_is_listed_the_others_are_sent_and_the_row_is_untouched(self):
        k = fk.kvl({"1": krow(), "2": krow(pr=8)})
        c = Client(raises=["1"])
        rc, out = self.run_tick(k, [col("1"), col("2", pr=8, sha="b" * 40)], [item(1, "4 In Review"), item(2, "4 In Review")], c)
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED: ticket 1: client raised dume down (retried at the next run)", out)
        self.assertEqual(len(c.calls), 2)
        self.assertIn("board sweep send orders=2 sent=1", out)
        rev = k.bucket.rev
        k.rows()
        self.assertEqual(k.bucket.rev, rev)

    def test_dry_sends_nothing_and_says_so(self):
        k = fk.kvl({"1": krow()})
        c = Client()
        rc, out = self.run_tick(k, [col()], [item(1, "4 In Review")], c, send=False)
        self.assertEqual((rc, c.calls), (0, []))
        self.assertIn("board sweep dry-run orders=1 sent=0 same=0 not_checked=0", out)
        self.assertIn("  would send ticket 1 key BOARD_SET:1:status:merged:%s value '5 Merged' (item PVTI_1)" % SHA[:8], out)
        self.assertIn("dry: nothing was sent to the board (add --send)", out)

    def test_send_without_field_or_options_sends_nothing(self):
        k = fk.kvl({"1": krow()})
        c = Client()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = merge_tick.main(["--kv", "--events", self.path("e.json", [col()]), "--board-json", self.path("b.json", [item(1, "4 In Review")]), "--send"], opener=lambda by: self.reopen(k), client=c)
        self.assertEqual((rc, c.calls, k.bucket.updates), (2, [], []))
        self.assertIn("NOT CHECKED: board sweep: --send needs --status-field and a readable --options file (nothing sent, nothing written)", out.getvalue())

    def test_the_sweeper_alone_never_writes_the_kv(self):
        k = fk.kvl({"1": krow(stage=5, stage_numbering=2, sub=None, gh_state={"merge_sha": SHA, "pr": 7, "pr_state": "merged"})})
        c = Client()
        with mock.patch.object(sqlite3, "connect", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("sqlite touched"))):
            sw = merge_tick.sweep(k.rows(), {"1": {"status": "4 In Review", "release": None}}, {"1": "PVTI_1"}, FIELD, OPTIONS, c, True)
        self.assertEqual((k.bucket.updates, len(c.calls), sw["sent"]), ([], 1, 1))


GH = {"merge_sha": SHA, "pr": 7, "pr_state": "merged"}


class Ahead(Base):
    """the sweeper never moves a card backwards: a card whose Status maps through seed_stage.DIRECT to engine 5 or more gets no order and no call (old and live names)"""

    def one(self, status, row=None, send=True):
        k = fk.kvl({"1": row or krow(stage=5, stage_numbering=2, sub=None, gh_state=GH)})
        c = Client()
        rc, out = self.run_tick(k, [], [item(1, status)], c, send=send)
        return rc, out, c

    def test_a_card_at_6_released_with_an_engine_5_row_is_not_moved_and_listed(self):
        rc, out, c = self.one("6 Released")
        self.assertEqual((rc, c.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 1: the board card is ahead of 5 Merged (6 Released); never moved", out)
        self.assertIn("board sweep send orders=0 sent=0 same=0 not_checked=1", out)

    def test_a_card_at_the_old_name_8_released_with_an_engine_5_row_is_not_moved_and_listed(self):
        rc, out, c = self.one("8 Released")
        self.assertEqual((rc, c.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 1: the board card is ahead of 5 Merged (8 Released); never moved", out)

    def test_a_card_at_the_old_name_7_merged_is_the_same_stage_no_call_counted_same(self):
        rc, out, c = self.one("7 Merged")
        self.assertEqual((rc, c.calls), (0, []))
        self.assertIn("board sweep send orders=0 sent=0 same=1 not_checked=0", out)

    def test_a_card_at_5_merged_no_call(self):
        rc, out, c = self.one("5 Merged")
        self.assertEqual((rc, c.calls), (0, []))
        self.assertIn("same=1 not_checked=0", out)

    def test_cards_below_5_get_one_order_live_and_old_names(self):
        for status in ("4 Ready to Merge", "2 Build", "6 Merge ready"):
            rc, out, c = self.one(status)
            self.assertEqual((status, rc, len(c.calls)), (status, 0, 1))

    def test_an_unmapped_status_text_keeps_the_order(self):
        rc, out, c = self.one("Some Other Column")
        self.assertEqual((rc, len(c.calls)), (0, 1))

    def test_a_dry_run_lists_the_ahead_card_and_calls_nothing(self):
        rc, out, c = self.one("6 Released", send=False)
        self.assertEqual((rc, c.calls), (2, []))
        self.assertIn("NOT CHECKED: ticket 1: the board card is ahead of 5 Merged (6 Released); never moved", out)

    def test_an_engine_6_row_with_a_card_at_6_released_or_8_released_is_the_same_no_line(self):
        for status in ("6 Released", "8 Released"):
            rc, out, c = self.one(status, krow(stage=6, stage_numbering=2, sub=None, gh_state=GH))
            self.assertEqual((status, rc, c.calls), (status, 0, []))
            self.assertIn("same=1 not_checked=0", out)

    def test_an_engine_6_row_with_a_lagging_card_gets_no_merged_order(self):
        """pins the to-vs-want guard: kv_plan plans '6 Released' for this row; the sweeper only orders '5 Merged'"""
        rc, out, c = self.one("4 Ready to Merge", krow(stage=6, stage_numbering=2, sub=None, gh_state=GH))
        self.assertEqual((rc, c.calls), (0, []))
        self.assertIn("orders=0 sent=0", out)

    def test_a_row_below_5_not_on_the_board_adds_no_line(self):
        """pins the stage filter: without it kv_plan lists a not-on-board row of any stage"""
        k = fk.kvl({"1": krow(stage=5, stage_numbering=2, sub=None, gh_state=GH), "2": krow(stage=1, stage_numbering=2, sub=None, pr=8)})
        c = Client()
        rc, out = self.run_tick(k, [], [item(1, "5 Merged")], c)
        self.assertEqual((rc, c.calls), (0, []))
        self.assertNotIn("ticket 2", out)
        self.assertIn("same=1 not_checked=0", out)


if __name__ == "__main__":
    unittest.main()
