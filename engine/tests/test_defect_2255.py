"""Row 2255 (Bifrost 2.0 defect): board_tick was forward-only. A card AHEAD of the ledger gets one back order, a card with no ledger row gets its Status cleared, both only through Dum-E project.field.set, counted and printed. Fake KV bucket, fake items file, fake client; nothing live. Harness: test_g11_board_tick."""
import os
import re
import unittest

from tests import test_g11_board_tick as h
from bifrost import board_tick as pure

item, row, OPTIONS, FIELD = h.item, h.row, h.OPTIONS, h.FIELD


def clear_item(n, status):
    return dict(item(n, status), id="PVTI_%d" % n)


class Base(h.Base):
    def calls(self):
        return [(c[1]["item_id"], c[1].get("value"), c[1].get("clear"), c[2]) for c in self.client.calls]


class Back(Base):
    def test_a_card_ahead_of_the_ledger_gets_one_back_order(self):
        # AP1: board 4, ledger 2 -> one back order to '2 Build'; ledger rework vs board '5 Merged' -> '4 Rework'; a card behind still goes forward
        p = pure.plan({"1": row(2), "2": row(4, sub="rework"), "3": row(3)}, {"1": {"status": "4 Ready to Merge"}, "2": {"status": "5 Merged"}, "3": {"status": "2 Build"}},
                      {"1": "PVTI_1", "2": "PVTI_2", "3": "PVTI_3"}, revisions={"1": 7, "2": 8, "3": 9})
        self.assertEqual([(o["ticket"], o["kind"], o["frm"], o["to"]) for o in p["orders"]],
                         [("1", "back", "4 Ready to Merge", "2 Build"), ("2", "back", "5 Merged", "4 Rework"), ("3", "forward", "2 Build", "3 QA")])
        self.assertEqual((p["back"], p["clear"], p["ahead"]), (2, 0, 2))
        self.assertFalse([x for x in p["not_checked"] if "ahead of" in x], p["not_checked"])
        self.setup({"1": row(2), "2": row(4, sub="rework"), "3": row(3)}, [item(1, "4 Ready to Merge"), item(2, "5 Merged"), item(3, "2 Build")])
        rc, out = self.send()
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted((c[0], c[1]) for c in self.calls()), [("PVTI_1", "OPT_2"), ("PVTI_2", "OPT_7"), ("PVTI_3", "OPT_3")])
        self.assertIn("back=2 clear=0", out)


class Clear(Base):
    def test_a_card_with_no_ledger_row_gets_its_status_cleared_only_when_safe(self):
        # AP2: 1 case cleared (9); 3 left alone: read failed (8), two cards (7), no Status (6)
        self.setup({"1": row(3)}, [item(1, "2 Build"), item(9, "3 QA"), item(8, "3 QA"), item(7, "3 QA"), dict(item(7, "3 QA"), id="PVTI_X7"), clear_item(6, "")])
        self.kv.bucket.d["8"] = (b"{", 99)
        rc, out = self.send(["--clear"])
        self.assertEqual(sorted(c[0] for c in self.calls() if c[2]), ["PVTI_9"])
        self.assertEqual(len([c for c in self.calls() if c[2]]), 1)
        c = [c for c in self.client.calls if c[1]["item_id"] == "PVTI_9"][0]
        self.assertEqual((c[0], c[1]), ("project.field.set", {"project": 3, "item_id": "PVTI_9", "field_id": FIELD, "clear": True}))
        self.assertIn("clear=1", out)
        for t in ("6", "7", "8"):
            self.assertNotIn("would clear ticket %s" % t, out)
            self.assertNotIn("PVTI_%s" % t, str([c[1] for c in self.client.calls]))


class Keys(Base):
    def test_back_and_clear_orders_have_one_key_per_move(self):
        # AP3
        args = ({"1": row(2)}, {"1": {"status": "4 Ready to Merge"}, "9": {"status": "3 QA"}}, {"1": "PVTI_1", "9": "PVTI_9"})
        a = pure.plan(*args, revisions={"1": 7})["orders"]
        self.assertEqual([o["key"] for o in a], ["BOARD_SET:1:back:build:7", "BOARD_SET:9:clear:3_QA"])
        self.assertEqual([o["key"] for o in pure.plan(*args, revisions={"1": 7})["orders"]], [o["key"] for o in a])      # a repeat is the same key
        self.assertEqual(pure.plan(*args, revisions={"1": 8})["orders"][0]["key"], "BOARD_SET:1:back:build:8")      # a second move sends again
        b = pure.plan(args[0], {"1": {"status": "4 Ready to Merge"}, "9": {"status": "4 Ready to Merge"}}, args[2], revisions={"1": 7})["orders"]
        self.assertEqual(b[1]["key"], "BOARD_SET:9:clear:4_Ready_to_Merge")
        # through the tool: after the move the board matches and a second run sends nothing
        self.setup({"1": row(2)}, [item(1, "4 Ready to Merge"), item(9, "3 QA")])
        rc, out = self.send(["--clear"])
        self.assertEqual(len(self.client.calls), 2, out)
        self.assertTrue(all(re.fullmatch(r"BOARD_SET:(1:back:build:\d+|9:clear:3_QA)", c[3]) for c in self.calls()), self.calls())
        self.put("items.json", [item(1, "2 Build")])
        self.client.calls.clear()
        rc, out = self.send(["--clear"])
        self.assertEqual((rc, self.client.calls), (0, []), out)


class Unchanged(Base):
    def test_forward_and_same_paths_and_the_order_limit_are_unchanged(self):
        # AP4
        p = pure.plan({"1": row(3), "2": row(3), "3": row(2)}, {"1": {"status": "2 Build"}, "2": {"status": "3 QA"}, "3": {"status": "4 Ready to Merge"}}, {"1": "PVTI_1", "3": "PVTI_3"}, revisions={"1": 5, "3": 6})
        self.assertEqual((p["same"], [(o["ticket"], o["kind"], o["key"]) for o in p["orders"]]), (1, [("1", "forward", "BOARD_SET:1:status:qa:5"), ("3", "back", "BOARD_SET:3:back:build:6")]))
        self.setup({"1": row(3), "2": row(3), "3": row(2), "4": row(2)}, [item(1, "2 Build"), item(2, "3 QA"), item(3, "4 Ready to Merge"), item(4, "4 Ready to Merge"), item(8, "3 QA"), item(9, "3 QA")])
        rc, out = self.send(["--max-orders", "2"])
        self.assertEqual(len(self.client.calls), 2)
        self.assertIn("deferred=1", out)      # 3 moves, cap 2; the two clears are held (flag off) and do not count
        self.assertIn("same=1", out)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "tools", "board_tick.py")) as f:
            src = f.read()
        self.assertIn('"--max-orders", type=int, default=20', src)


class Dry(Base):
    def test_dry_prints_back_and_clear_orders_and_sends_nothing(self):
        # AP5
        self.setup({"1": row(2)}, [item(1, "4 Ready to Merge"), item(9, "3 QA")])
        rc, out = self.run_it(["--status-field", str(FIELD)])
        self.assertEqual((rc, self.client.calls, self.kv.bucket.updates), (0, [], []))
        self.assertIn("would send ticket 1 status '4 Ready to Merge' -> '2 Build'", out)
        self.assertIn("would clear ticket 9 status '3 QA'", out)
        self.assertIn("back=1 clear=1", out)
        rc, out = self.send(["--clear"])
        self.assertEqual({c[0] for c in self.client.calls}, {"project.field.set"})
        self.assertEqual(len(self.client.calls), 2)


class Flag(Base):
    def test_a_clear_is_sent_only_under_the_clear_flag_which_the_cron_line_never_carries(self):
        # AP7 (Q2): no flag = the clear is listed as 'would clear' and 0 clear calls, back and forward orders still go; --clear sends it; the printed cron line has no --clear
        self.setup({"1": row(2), "2": row(2)}, [item(1, "4 Ready to Merge"), item(2, "1 Ready for Build"), item(9, "3 QA")])
        rc, out = self.send()
        self.assertEqual([c[2] for c in self.client.calls if c[1].get("clear")], [])
        self.assertEqual(len(self.client.calls), 2, out)      # the back order and the forward move
        self.assertIn("would clear ticket 9 status '3 QA'", out)
        self.assertNotIn("sent clear", out)
        self.assertEqual(rc, 0, out)
        self.client.calls.clear()
        rc, out = self.send(["--clear"])
        self.assertEqual([c[1]["item_id"] for c in self.client.calls if c[1].get("clear")], ["PVTI_9"], out)
        self.assertIn("sent clear ticket 9", out)
        lines = []
        board_tick = h.board_tick
        self.assertEqual(board_tick.main(["--print-cron", "--state-dir", self.sd, "--python", "/py/python3", "--checkout", "/co"], out=lines.append), 0)
        self.assertEqual(len(lines), 2)
        self.assertNotIn("--clear", "\n".join(lines))
        self.assertNotIn("--send", "\n".join(lines))


class Refused(Base):
    def test_a_clear_the_verb_refuses_is_not_checked(self):
        # AP6: the verb refuses a clear; one reason line per card, no further clear calls, the back order still goes
        class Refusing(h.Client):
            def __call__(self, op, pl, key):
                self.calls.append((op, pl, key))
                return {"status": "failed"} if pl.get("clear") else {"status": "done"}
        cl = Refusing()
        self.setup({"1": row(2)}, [item(1, "4 Ready to Merge"), item(8, "3 QA"), item(9, "3 QA")])
        rc, out = self.run_it(["--send", "--clear", "--status-field", str(FIELD)], client=cl)
        self.assertEqual(rc, 2)
        self.assertEqual(len([c for c in cl.calls if c[1].get("clear")]), 1)      # one probe, the rest are not called
        self.assertEqual(len([c for c in cl.calls if not c[1].get("clear")]), 1)      # the back order went
        for t in ("8", "9"):
            self.assertEqual(len([x for x in out.split("\n") if x.startswith("NOT CHECKED: ticket %s:" % t) and "clear" in x]), 1, out)
        self.assertIn("clear=2", out)


class ProbeOnce(Base):
    def test_a_clear_the_verb_takes_is_the_only_clear_call_of_the_run(self):
        # AP6 (PM amendment): one probe clear, then no more clears in that run, also when the probe is done
        cl = h.Client()
        self.setup({"1": row(2)}, [item(1, "4 Ready to Merge"), item(7, "3 QA"), item(8, "3 QA"), item(9, "3 QA")])
        rc, out = self.run_it(["--send", "--clear", "--status-field", str(FIELD)], client=cl)
        self.assertEqual(len([c for c in cl.calls if c[1].get("clear")]), 1, out)
        self.assertEqual(out.count("probe already sent"), 2, out)
        self.assertNotIn("FAILED", out)
        self.assertEqual(len([x for x in out.split("\n") if x.startswith("NOT CHECKED:") and "clear" in x]), 0, out)


if __name__ == "__main__":
    unittest.main()
