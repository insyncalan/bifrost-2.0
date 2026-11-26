"""25-11 12:33, the reader of rulings d and g (repairs of 1fd282e, 7ff1489 and 53a3a85, rulings M20417 d, f, g, PROVISIONAL): a push told while no PR is open is of the PR that the row holds too: when its merge is taken back, the pusher reads neither it nor its re-land.
A row stored before the builders' times were kept: a late log is of the builder of its time. The same PR number is known as text too. A dropped part is not done-checked until it is named again, and says its line once."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bifrost import ledger  # noqa: E402
from bifrost.xengine import view  # noqa: E402
from test_builder_rule_25_11 import builder, merge, opened, up  # noqa: E402
from test_f18_25_11 import L  # noqa: E402
from test_push_told_25_11 import LOG, push  # noqa: E402
from xhelpers import H1, H2, POINTS, XE, XT  # noqa: E402

H3 = "c" * 40
SAYS = "part count changed: titles and row disagree"


class AfterTheMerge(unittest.TestCase):
    def reads(self, t, head, who):
        return up(t, head, who) is None

    def test_reverted_the_pusher_does_not_read_it_again(self):
        for parts in (None, (1, 2)):
            for who, ok in (("r2", False), ("r9", True)):
                t = XT(7) if parts is None else XT(7, parts=parts)
                push(t, "r2 pushed to the PR", actor="r2")
                t.do("CI", {"kind": "PR_REVERTED"})
                self.assertEqual(self.reads(t, H1, who), ok, (parts, who))
                self.assertEqual(merge(t, H1) is None, ok, (parts, who))

    def test_a_merge_stands_and_the_next_part_is_barred_as_before(self):
        t = XT(7, parts=(1, 2))
        push(t, actor="r2")
        self.assertIsNone(opened(t, 2200, H2))
        self.assertFalse(self.reads(t, H2, "r2"))
        self.assertTrue(self.reads(t, H2, "r9"))

    def test_the_re_land_of_the_part_that_was_held_then(self):
        for who, ok in (("r2", False), ("r9", True)):
            t = XT(7, parts=(1, 2))
            push(t, actor="r2")                                                                        # told between the parts
            self.assertIsNone(opened(t, 2200, H2))
            self.assertIsNone(up(t, H2, "r8"))
            self.assertIsNone(merge(t, H2))
            t.do("CI", {"kind": "PR_REVERTED", "pr": 2100})
            builder(t, "fde-5")
            self.assertIsNone(opened(t, 2300, H3))
            self.assertEqual(self.reads(t, H3, who), ok, who)

    def test_after_a_drop_named_twice(self):
        t = XT(7, parts=(1, 2))
        push(t, actor="r2")
        for _ in range(2):
            self.assertIsNone(t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}))
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertFalse(self.reads(t, H1, "r2"))
        self.assertIsNotNone(merge(t, H1))

    def test_live_and_rebuilt(self):
        u = L(7)
        self.assertIsNone(u.do("FDE", {"kind": "ACTIVITY", "what": "pushed", "actor": "r2"}))
        self.assertIsNone(u.do("CI", {"kind": "PR_REVERTED"}))
        self.assertIsNotNone(u.do("FDE", {"kind": "READ_APPROVE", "head": H1, "actor": "r2", "points": list(POINTS)}))
        self.assertTrue(u.rebuilt_equal())


class Stored(unittest.TestCase):
    def test_a_row_without_the_builders_times(self):
        u = L(2)
        st = ledger.load_state(u.con, "T")
        since = u.ts
        st["context"].pop("placed", None)
        u.con.execute("UPDATE tickets SET snapshot = ?", (json.dumps(st),))
        u.ts += 600
        self.assertIsNone(u.do("Head", {"kind": "BUILDER_ASSIGNED", "builder": "fde-7", "points_hash": "v1"}))
        self.assertIsNone(u.do("CI", {**LOG, "branch_ts": since + 100}))
        self.assertEqual(view(ledger.load_state(u.con, "T"))["pushers"], ["fde-9"])
        ledger.rebuild(u.con, XE)
        self.assertEqual(view(ledger.load_state(u.con, "T"))["pushers"], ["fde-9"])


class Number(unittest.TestCase):
    def test_the_same_number_stored_as_text(self):
        t, st = XT(7), None
        for by, ev, ts in t.log:
            st = XE.decide(st, by, dict(ev, pr="2100") if ev["kind"] == "PR_OPENED" else ev, ts, fold=True)
        t._st = st
        t.do("CI", {"kind": "PR_REVERTED"})
        self.assertIn("still open", opened(t, 2100, H2) or "")
        self.assertIsNone(opened(t, 2300, H2))


class Dropped(unittest.TestCase):
    def test_no_done_check_until_it_is_named_again(self):
        t = XT(7, parts=(1, 2))
        self.assertIsNone(t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}))
        done = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}
        self.assertIn("not every part merged", t.refused("Product Manager", dict(done)) or "")
        self.assertIsNone(t.refused("Head", {"kind": "PARTS_SET", "x": 1, "y": 1}))
        self.assertIsNone(t.refused("Product Manager", dict(done)))

    def test_an_old_log_that_was_done_checked_after_one_naming_folds(self):
        t = XT(7, parts=(1, 2))
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        done = {"kind": "DONE_CHECK", "head8": H1[:8], "acceptance_verified_sha": "m" * 40}
        self.assertTrue(XE.decide(t._st, "Product Manager", done, t.ts + 60, fold=True)["context"]["done"])

    def test_its_line_is_said_once(self):
        t = XT(7, parts=(1, 2))
        t.do("Head", {"kind": "PARTS_SET", "x": 1, "y": 1})
        t.do("Head", {"kind": "SCOPE_CHANGE", "hash": "v2", "points": ["AP1", "AP2"]})
        self.assertEqual(t.s["blocked_by"].count(SAYS), 1, t.s["blocked_by"])


if __name__ == "__main__":
    unittest.main()
