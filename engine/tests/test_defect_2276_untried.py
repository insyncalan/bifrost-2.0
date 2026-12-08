"""Row 2276 (Hawkeye CHANGES, PR 1158): when the Dum-E queue is unreachable the apply loop of a tick stops after the first ticket; every ticket it never tried is listed NOT CHECKED and is never reported applied or moved. One test per site: cutover, seed_stage, merge_failed_tick, reentry_tick."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
sys.path.insert(0, HERE)
from bifrost import cutover, kv_ledger, seed_stage  # noqa: E402
from fake_stage_sender import FakeStageSender  # noqa: E402
import reentry_tick  # noqa: E402
from tests.test_g11_merge_failed_tick import ev as mf_ev, row4 as mf_row4, tick as mf_tick  # noqa: E402
from tests.test_tick_stage_via_dume import led, row  # noqa: E402

QU = kv_ledger.QUEUE_UNREACHABLE


def down():
    return FakeStageSender(raises=kv_ledger.QueueUnreachable())


class UntriedTicketsAreNotChecked(unittest.TestCase):
    def test_cutover_untried_ticket_is_not_checked_not_applied(self):
        k = led({"1": row(2), "2": row(2)}, down())
        code, lines = cutover.run_kv(k, [{"ticket": "1", "title": "a"}, {"ticket": "2", "title": "b"}], apply=True)
        text = "\n".join(lines)
        self.assertEqual(code, 1)
        self.assertIn("NOT CHECKED: 1: ", text)
        self.assertIn("NOT CHECKED: 2: the write failed: not tried", text)
        self.assertNotIn("applied 2", text)
        self.assertIn("applied: 0 moved, 0 already at 0, 2 not checked, 0 refused", text)
        self.assertEqual(len(k.guard.writes), 0)

    def test_seed_stage_untried_ticket_is_not_checked_not_a_move(self):
        k = led({"1": row(0), "2": row(0)}, down())
        items = seed_stage.load_items([{"type": "Issue", "status": "2 Build", "content": {"repository": seed_stage.PLAN_REPO, "number": n}} for n in (1, 2)])
        code, out = seed_stage.run_kv(k, items, apply=True)
        self.assertEqual(code, 1)
        self.assertEqual(out["moves"], [])
        self.assertEqual(sorted(t for t, _ in out["not_checked"]), ["1", "2"])
        self.assertTrue([w for t, w in out["not_checked"] if t == "2"][0].startswith("NOT CHECKED: ticket 2 not tried"))
        self.assertEqual(len(k.guard.writes), 0)

    def test_merge_failed_tick_untried_ticket_is_not_checked_not_applied(self):
        k = led({"1": mf_row4(), "2": mf_row4(pr=8, gh_state={"pr": 8, "head_sha": "c" * 40})}, down())
        rc, lines = mf_tick(k, [mf_ev(), mf_ev(ticket="2", pr=8, run_id=56)], "--apply")
        text = "\n".join(lines)
        self.assertEqual(rc, 2)
        self.assertEqual(sum(QU in x for x in lines), 1, lines)
        self.assertIn("NOT CHECKED: ticket 2 not tried", text)
        self.assertEqual(len(k.guard.writes), 0)

    def test_reentry_tick_untried_ticket_is_not_checked_not_applied(self):
        stopped = {"at": 1000, "reason": "r", "by": "b"}
        rows = {t: {"row": 1, "stage": 1, "stage_numbering": 2, "owner": "cap", "stopped": stopped} for t in ("7", "8")}
        k = led(rows, down())
        facts = {t: {"claim": {"owners": ["cap"]}} for t in rows}
        with mock.patch.object(reentry_tick.entry_check, "entry_check", return_value={"result": "pass", "failing": []}):
            code, out = reentry_tick.run_kv(k, ["7", "8"], facts, "cap", 0, 10, apply=True)
        self.assertEqual(code, 2)
        self.assertEqual(out["applied"], [])
        self.assertEqual(out["not_checked"][0], QU)
        self.assertIn("NOT CHECKED: ticket 8 not tried: the queue stopped the run, nothing written", out["not_checked"])
        self.assertEqual(len(k.guard.writes), 0)


if __name__ == "__main__":
    unittest.main()
