"""Row 2374 (Bifrost Defect): a row that reaches S3 QA is assigned to Hawkeye. New row field `qa_assignee` (in kv_ledger.MOVE_FIELDS), set to "hawkeye" by exit_tick's 2 -> 3 move in the same write (the builder `owner` is
kept); qa_tick acts only on stage 3 rows whose qa_assignee is hawkeye and lists any other stage 3 row as NOT CHECKED. Fakes only (kvfake_merge): no live KV."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402
import exit_tick_kv  # noqa: E402
import qa_tick  # noqa: E402

H = "a" * 40


def row(stage, **k):
    return dict({"row": 1, "stage": stage, "sub_state": {2: "build", 3: "qa"}.get(stage), "stage_numbering": 2, "owner": "parker", "gh_state": {"head_sha": H}}, **k)


class Assignee(unittest.TestCase):
    def test_exit_tick_2_to_3_sets_qa_assignee_hawkeye(self):
        k = fk.kvl({"1": row(2)})
        exit_tick_kv.kv_writer(k, {"1": k.get("1")[1]}, lambda item: None)({"ticket": "1", "event": {"head": H, "result": "pass"}})
        r = k.bucket.row("1")
        self.assertEqual((r["stage"], r["qa_assignee"]), (3, "hawkeye"))      # 1 move 2 -> 3, qa_assignee hawkeye, same write

    def test_row_moved_2_to_3_reads_hawkeye_and_owner_unchanged(self):
        k = fk.kvl({"1": row(2)})
        exit_tick_kv.kv_writer(k, {"1": k.get("1")[1]}, lambda item: None)({"ticket": "1", "event": {"head": H, "result": "pass"}})
        r = k.bucket.row("1")
        self.assertEqual((r["qa_assignee"], r["owner"]), ("hawkeye", "parker"))      # 2 fields

    def test_qa_tick_acts_only_on_hawkeye_rows(self):
        rows = {"1": row(3, qa_assignee="hawkeye"), "2": row(3), "3": row(3, qa_assignee="thor"), "4": row(3, qa_assignee=7)}
        tickets, nc = qa_tick._tickets(rows)
        self.assertEqual(sorted(tickets), ["1"])      # 1 row acts, 3 untouched
        self.assertEqual(len(nc), 3)      # one NOT CHECKED line each, naming the missing field
        self.assertTrue(all(x.startswith("NOT CHECKED: ticket ") and "qa_assignee hawkeye" in x for x in nc), nc)
        self.assertIn("(found 'thor')", nc[1])
        self.assertIn("(found none)", nc[0])

    def test_move_fields_allows_qa_assignee_only_new_key(self):
        self.assertEqual(kv_ledger.MOVE_FIELDS[-1], "qa_assignee")
        self.assertEqual(len(kv_ledger.MOVE_FIELDS), 6)      # 1 new key
        kv_ledger.check_move_args("c", "r", {"qa_assignee": "hawkeye"}, kv_ledger.UNSET)      # allowed
        for bad in ({"owner": "hawkeye"}, {"qa_assignee": ""}, {"qa_assignee": 5}, {"stage": 3}):
            with self.assertRaises(kv_ledger.Refused, msg=bad):
                kv_ledger.check_move_args("c", "r", bad, kv_ledger.UNSET)


if __name__ == "__main__":
    unittest.main()
