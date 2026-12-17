"""Row 2373 (Bifrost Defect): a built row goes S3 QA, then S4 Ready to Merge while Mergify queues, never straight 2 to 5. A merged PR moves a row to 5 only from stage 4; a stage 1, 2 or 3 row with a merged PR is
refused with a NOT CHECKED line that names the missing evidence. The 2 to 3 move is headless (exit_tick_kv) and 3 to 4 is qa_tick on QA_PASSED. Fakes only (kvfake_merge, the 2198 rig): no live KV, no GitHub."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import qa_record as rec  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import exit_tick_kv  # noqa: E402
from test_defect_2198 import APPROVE, guarded, krow_ck, rec as prec, run_tool  # noqa: E402

H = "a" * 40
AT = "2026-11-30T01:00:00+00:00"
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}


def line(check):
    return {"check": check, "ticket": "1", "head": H, "result": "pass", "run_id": 1, "finished_at": AT}


class MergedPrMovesOnlyFromStage4(unittest.TestCase):
    def test_a_stage_2_row_with_a_merged_pr_and_no_qa_passed_is_refused(self):
        for st in (1, 2, 3):
            k = guarded({"1": krow_ck(stage=st)})
            rc, out = run_tool(k, {"7": prec()}, "--apply", reads=APPROVE)
            self.assertEqual((rc, k.bucket.updates, k.bucket.row("1")["stage"]), (2, [], st), (st, out))      # 1 refusal, 0 writes
            nc = [x for x in out if x.startswith("NOT CHECKED: ticket 1: PR 7 is MERGED but the row is at stage %d" % st)]
            self.assertEqual(len(nc), 1, (st, out))
            self.assertIn("missing the S3 QA and S4 Ready to Merge evidence (QA_PASSED)", nc[0])      # names what is missing

    def test_a_stage_4_row_with_a_merged_pr_moves_to_5(self):
        k = guarded({"1": krow_ck(stage=4)})
        rc, out = run_tool(k, {"7": prec()}, "--apply", reads=APPROVE)
        self.assertEqual((rc, k.bucket.row("1")["stage"], k.bucket.updates), (0, 5, ["1"]), out)      # 1 move 4 -> 5
        self.assertEqual(len([x for x in out if x.startswith("MOVED ticket 1: stage 4 -> 5")]), 1, out)


class Headless(unittest.TestCase):
    def test_build_complete_moves_2_to_3_headless_and_assigns_hawkeye(self):
        """the 2 -> 3 move is ONE guarded kvl.move from exit_tick_kv with no hand step. Open Q1 of the ticket: NO row field or file in the tree records a QA assignee (grep of tools/, engine/bifrost, rules/ found none); `owner` is the
        builder's and is read by qa_feed (byeye.oks_of owner=row owner) and is outside MOVE_FIELDS (kv_ledger.py:431), so it is NOT set to Hawkeye here. This test pins the move and that the row owner is kept."""
        k = fk.kvl({"1": {"row": 1, "stage": 2, "sub_state": "build", "stage_numbering": 2, "owner": "parker", "gh_state": {"head_sha": H}}})
        got = k.get("1")
        write = exit_tick_kv.kv_writer(k, {"1": got[1]}, lambda item: None)
        write({"ticket": "1", "event": {"head": H, "result": "pass"}})
        row = k.bucket.row("1")
        self.assertEqual((row["stage"], row["owner"]), (3, "parker"))      # 1 move 2 -> 3, owner untouched


class QaPassedMoves3To4(unittest.TestCase):
    def test_qa_passed_moves_3_to_4(self):
        k = fk.kvl({"1": {"row": 1, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "gh_state": {"head_sha": H}}})
        order = {"ticket": "1", "need": dict(NEED), "lines": [line(c) for c in ("test_honesty", "scope", "ci")]}
        r = rec.write_qa_record(k, "1", order, None, 1_800_000_000, apply=True)
        self.assertEqual((r["verdict"], r["moved_to"], k.bucket.row("1")["stage"]), ("QA_PASSED", "4", 4))      # 1 move 3 -> 4


if __name__ == "__main__":
    unittest.main()
