"""seed_stage --kv: run_kv puts KV stage 0 tickets at their true stage through KVLedger.move only (FakeKV)."""
import contextlib
import io
import unittest
from unittest import mock

from bifrost import kv_ledger, seed_stage


def item(n, status):
    return {"type": "Issue", "status": status, "content": {"repository": seed_stage.PLAN_REPO, "number": n}}


ITEMS = seed_stage.load_items([item(1, "2 Build"), item(2, "5 Merged"), item(3, "3 QA"), item(4, "4 Ready to Merge"), item(5, "0 Ticket review"), item(6, "2 Build")])
import kvfix  # noqa: E402


def ledger(extra=None, by="seed-stage"):
    rows = {str(n): {"row": n, "stage": 0} for n in (1, 2, 3, 4, 5)}
    rows.update(extra or {})
    return kvfix.make(rows, by=by)


class KvSeedStage(unittest.TestCase):
    def test_dry_describes_the_moves_and_writes_nothing(self):
        k, log = ledger()
        code, out = seed_stage.run_kv(k, ITEMS)
        by = {m["ticket"]: m for m in out["moves"]}
        self.assertEqual((by["1"]["from"], by["1"]["to"], by["1"]["applied"]), (0, 2, False))
        self.assertEqual(by["2"]["to"], 7)
        self.assertEqual(k.kv_stage("1"), 0)
        self.assertEqual(kvfix.log_lines(log), [])

    def test_apply_writes_one_log_line_per_move(self):
        k, log = ledger()
        code, out = seed_stage.run_kv(k, ITEMS, apply=True)
        self.assertEqual((k.kv_stage("1"), k.kv_stage("2"), k.kv_stage("5")), (2, 7, 0))
        self.assertEqual(len(kvfix.log_lines(log)), 4)
        self.assertEqual(len(out["moves"]), 4)

    def test_engine_3_and_4_are_not_checked_and_write_nothing(self):      # name kept; ruling R1: 3 and 4 now move to KV 3 and 6 with a sub_state
        k, log = ledger()
        code, out = seed_stage.run_kv(k, ITEMS, apply=True)
        self.assertEqual([t for t, _ in out["not_checked"] if t in "34"], [])
        self.assertEqual((k.kv_stage("3"), k.sub_state("3"), k.kv_stage("4"), k.sub_state("4")), (3, "qa", 6, "ready_to_merge"))
        self.assertEqual(code, 1)      # ticket 6 has no KV row
        self.assertEqual(out["not_checked"], [("6", "ticket has no row in the KV")])

    def test_a_board_ticket_with_no_kv_row_is_not_checked(self):
        k, log = ledger()
        code, out = seed_stage.run_kv(k, ITEMS, apply=True)
        self.assertEqual(out["no_kv_row"], ["6"])
        self.assertIn(("6", "ticket has no row in the KV"), out["not_checked"])
        self.assertIsNone(k.get("6"))

    def test_a_ticket_not_at_backlog_is_refused_and_skip_old_merged_stay(self):
        k, log = ledger({"1": {"row": 1, "stage": 2}})
        code, out = seed_stage.run_kv(k, ITEMS, skip=["2"], old_merged=["5"], apply=True)
        self.assertEqual([t for t, _ in out["not_at_backlog"]], ["1"])
        self.assertEqual(k.kv_stage("2"), 0)
        self.assertEqual(len(kvfix.log_lines(log)), 2)      # only 3 and 4 move now (engine 3, 4 have a KV stage)

    def test_a_refusal_of_the_guard_is_not_bypassed(self):
        k, log = ledger(by="")
        code, out = seed_stage.run_kv(k, ITEMS, apply=True)
        self.assertEqual(code, 1)
        self.assertEqual(sorted(t for t, _ in out["refused"]), ["1", "2", "3", "4"])
        self.assertEqual((k.kv_stage("1"), k.kv_stage("2"), k.kv_stage("3"), k.kv_stage("4")), (0, 0, 0, 0))

    def test_the_cli_with_kv_says_not_reachable_and_exits_2(self):
        def boom(by, wo_dir=None):
            raise kv_ledger.NotChecked("NOT CHECKED: live KV not reachable: x")
        err = io.StringIO()
        with mock.patch.object(kv_ledger, "open_live", boom), contextlib.redirect_stderr(err):
            code = seed_stage.main(["--kv", "--items", "y"])
        self.assertEqual((code, err.getvalue().strip()), (2, "NOT CHECKED: live KV not reachable: x"))


class SqliteUnchanged(unittest.TestCase):
    def test_plan_and_target_work_as_before(self):
        self.assertEqual(seed_stage.target("1", "2 Build", {}, {}), (2, ""))
        self.assertEqual(seed_stage.target("1", "3 QA", {}, {}), (3, ""))
        self.assertEqual(seed_stage.main(["--db", "/nonexistent", "--items", "/nonexistent", "--ts", "1"]), 2)


if __name__ == "__main__":
    unittest.main()
