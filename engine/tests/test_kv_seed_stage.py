"""seed_stage --kv: decide_kv puts KV stage 0 tickets at their true stage, decided over row dicts. PURE: no store. The apply path of run_kv is in engine/live_kv/check_moves.py."""
import contextlib
import io
import unittest
from unittest import mock

from bifrost import kv_ledger, seed_stage


def item(n, status):
    return {"type": "Issue", "status": status, "content": {"repository": seed_stage.PLAN_REPO, "number": n}}


# "0 Ticket review" is an old board name, read on purpose (seed_stage still accepts the old names); the KV rows below hold the old KV stage numbers (Merged 7), not the engine numbers
ITEMS = seed_stage.load_items([item(1, "2 Build"), item(2, "5 Merged"), item(3, "3 QA"), item(4, "4 Ready to Merge"), item(5, "0 Ticket review"), item(6, "2 Build")])


def rows(extra=None):
    r = {str(n): {"row": n, "stage": 0, "stage_numbering": 2} for n in (1, 2, 3, 4, 5)}
    r.update(extra or {})
    return r


class KvSeedStage(unittest.TestCase):
    def test_dry_describes_the_moves_and_writes_nothing(self):
        code, out, todo = seed_stage.decide_kv(rows(), ITEMS)
        by = {m["ticket"]: m for m in out["moves"]}
        self.assertEqual((by["1"]["from"], by["1"]["to"], by["1"]["applied"]), (0, 2, False))
        self.assertEqual(by["2"]["to"], 5)
        self.assertFalse(out["applied"])
        self.assertTrue(all(not m["applied"] for m in out["moves"]))

    def test_apply_writes_one_log_line_per_move(self):      # one planned write per move; the log lines themselves are a live check
        code, out, todo = seed_stage.decide_kv(rows(), ITEMS, apply=True)
        self.assertTrue(out["applied"])
        self.assertEqual(sorted(t for t, _, _ in todo), ["1", "2", "3", "4"])
        self.assertEqual(len(out["moves"]), 4)
        self.assertIn("board status 2 Build -> stage 2", dict((t, r) for t, _, r in todo)["1"])

    def test_engine_3_and_4_are_not_checked_and_write_nothing(self):      # name kept; ruling R1: 3 and 4 now move to KV 3 and 6 with a sub_state
        code, out, todo = seed_stage.decide_kv(rows(), ITEMS, apply=True)
        self.assertEqual([t for t, _ in out["not_checked"] if t in "34"], [])
        by = {t: s for t, s, _ in todo}
        self.assertEqual((by["3"], by["4"]), (3, 4))      # step handed to KVLedger.move: engine 3 and 4 (KV 3 qa, KV 6 ready_to_merge)
        self.assertEqual({m["ticket"]: m["to"] for m in out["moves"]}["3"], 3)
        self.assertEqual({m["ticket"]: m["to"] for m in out["moves"]}["4"], 4)
        self.assertEqual(code, 1)      # ticket 6 has no KV row
        self.assertEqual(out["not_checked"], [("6", "ticket has no row in the KV")])

    def test_a_board_ticket_with_no_kv_row_is_not_checked(self):
        code, out, todo = seed_stage.decide_kv(rows(), ITEMS, apply=True)
        self.assertEqual(out["no_kv_row"], ["6"])
        self.assertIn(("6", "ticket has no row in the KV"), out["not_checked"])
        self.assertNotIn("6", [t for t, _, _ in todo])

    def test_a_ticket_not_at_backlog_is_refused_and_skip_old_merged_stay(self):
        code, out, todo = seed_stage.decide_kv(rows({"1": {"row": 1, "stage": 2, "stage_numbering": 2}}), ITEMS, skip=["2"], old_merged=["5"], apply=True)
        self.assertEqual([t for t, _ in out["not_at_backlog"]], ["1"])
        self.assertEqual(sorted(t for t, _, _ in todo), ["3", "4"])      # only 3 and 4 move (engine 3, 4 have a KV stage)
        self.assertIn(("2", "skipped by --skip: stays at Backlog"), out["kept"])
        self.assertIn(("5", "old_merged: stays at Backlog (ruled 28-11)"), out["kept"])

    def test_exit_code_is_1_for_a_refusal_or_not_checked_else_0(self):
        self.assertEqual(seed_stage.exit_kv({"refused": [("1", "x")], "not_checked": []}), 1)
        self.assertEqual(seed_stage.exit_kv({"refused": [], "not_checked": [("1", "x")]}), 1)
        self.assertEqual(seed_stage.exit_kv({"refused": [], "not_checked": []}), 0)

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
