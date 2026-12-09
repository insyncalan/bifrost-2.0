"""Row 1913 (Bifrost G11): engine/bifrost/builder_assign.py, the pure builder assignment driver. Shadow by default; live only when exactly True; writes the row field `builder` once, then one notifier line."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bifrost import builder_assign as ba  # noqa: E402

B = ["cap", "banner"]


def rows(**kw):
    out = {"1901": {"stage": 1, "stage_numbering": 2, "owner": "LeadA", "title": "t"}}
    out.update(kw)
    return out


class Rec:
    def __init__(self, boom=None):
        self.calls, self.boom = [], boom

    def __call__(self, item):
        self.calls.append(item)
        if self.boom:
            raise self.boom


class Shadow(unittest.TestCase):
    def test_shadow_plans_and_writes_nothing(self):
        w, n = Rec(), Rec()
        r = ba.assign(rows(), ["1901"], B, write=w, notify=n)
        self.assertEqual((len(w.calls), len(n.calls)), (0, 0))
        self.assertEqual(r["assigned"], [{"ticket": "1901", "builder": "cap"}])
        self.assertIs(r["shadow"], True)
        self.assertEqual(r["writes"], 0)

    def test_live_must_be_exactly_true(self):
        for live in (1, "yes", [1], 2):
            w = Rec()
            r = ba.assign(rows(), ["1901"], B, live=live, write=w, notify=Rec())
            self.assertEqual(w.calls, [])
            self.assertIs(r["shadow"], True)


class Live(unittest.TestCase):
    def test_live_writes_the_owner_once_then_notifies(self):
        order = []
        w = Rec()
        n = Rec()
        w2 = lambda i: (order.append("w"), w(i))  # noqa: E731
        n2 = lambda i: (order.append("n"), n(i))  # noqa: E731
        rs = rows()
        r = ba.assign(rs, ["1901"], B, live=True, write=w2, notify=n2, revs={"1901": 7})
        self.assertEqual(len(w.calls), 1)
        self.assertEqual((w.calls[0]["ticket"], w.calls[0]["builder"], w.calls[0]["rev"]), ("1901", "cap", 7))
        self.assertEqual(len(n.calls), 1)
        self.assertEqual(order, ["w", "n"])
        self.assertEqual((r["writes"], r["shadow"]), (1, False))
        self.assertEqual(rs["1901"], {"stage": 1, "stage_numbering": 2, "owner": "LeadA", "title": "t"})     # the module never touches the row or `owner`
        self.assertNotIn("owner", w.calls[0])
        self.assertIn("ticket 1901 assigned to builder cap", n.calls[0]["text"])
        self.assertIn("no session was started", n.calls[0]["text"])

    def test_a_second_run_on_the_same_head_changes_nothing(self):
        w, n = Rec(), Rec()
        r1 = ba.assign(rows(), ["1901"], B, live=True, write=w, notify=n)
        self.assertEqual(r1["writes"], 1)
        written = rows()
        written["1901"]["builder"] = "cap"
        done = [a["ticket"] for a in r1["assigned"]]
        w2, n2 = Rec(), Rec()
        r2 = ba.assign(written, ["1901"], B, live=True, write=w2, notify=n2, done=done)
        self.assertEqual((len(w2.calls), len(n2.calls)), (0, 0))
        self.assertEqual(len(r2["unchanged"]), 1)
        self.assertEqual(r2["unchanged"][0]["ticket"], "1901")
        # also with the done set only (rows stale)
        r3 = ba.assign(rows(), ["1901"], B, live=True, write=w2, notify=n2, done=done)
        self.assertEqual((r3["writes"], len(r3["unchanged"])), (0, 1))


class Hostile(unittest.TestCase):
    def test_no_builder_list_is_not_checked(self):
        for bl in (None, [], ["", " "]):
            w, n = Rec(), Rec()
            r = ba.assign(rows(), ["1901"], bl, live=True, write=w, notify=n)
            self.assertEqual((len(w.calls), len(n.calls)), (0, 0))
            self.assertEqual(len(r["not_checked"]), 1)
            self.assertEqual(r["not_checked"][0]["ticket"], "1901")
            self.assertTrue(r["not_checked"][0]["why"].startswith("NOT CHECKED: no builder list"))
            self.assertEqual(r["assigned"], [])

    def test_two_ready_tickets_are_spread_by_load(self):
        rs = rows(**{"1902": {"stage": 1, "stage_numbering": 2}, "1800": {"stage": 2, "stage_numbering": 2, "builder": "cap"}})
        w = Rec()
        r = ba.assign(rs, ["1901", "1902"], B, live=True, write=w, notify=Rec())
        self.assertEqual([c["builder"] for c in w.calls], ["banner", "cap"])
        self.assertEqual(r["writes"], 2)

    def test_the_same_ticket_twice_is_one_write(self):
        w, n = Rec(), Rec()
        r = ba.assign(rows(), ["1901", "1901"], B, live=True, write=w, notify=n)
        self.assertEqual((len(w.calls), len(n.calls), r["writes"]), (1, 1, 1))

    def test_an_owner_already_set_is_not_overwritten(self):
        w, n = Rec(), Rec()
        r = ba.assign(rows(**{"1901": {"stage": 1, "stage_numbering": 2, "builder": "B9"}}), ["1901"], B, live=True, write=w, notify=n)
        self.assertEqual((len(w.calls), len(n.calls)), (0, 0))
        self.assertEqual(len(r["skipped"]), 1)
        self.assertIn("builder already set: B9", r["skipped"][0]["why"])

    def test_apply_with_no_writer_is_refused(self):
        n = Rec()
        with self.assertRaises(ba.DriverError) as cm:
            ba.assign(rows(), ["1901"], B, live=True, write=None, notify=n)
        self.assertIn("live needs a writer", str(cm.exception))
        self.assertEqual(n.calls, [])

    def test_an_unread_or_wrong_stage_row_never_blocks_the_next(self):
        rs = {"1902": {"stage": 2, "stage_numbering": 2}, "1903": {"stage": 1, "stage_numbering": 2}}
        w = Rec()
        r = ba.assign(rs, ["1901", "1902", "1903"], B, live=True, write=w, notify=Rec())
        self.assertEqual([c["ticket"] for c in w.calls], ["1903"])
        self.assertEqual(len(r["not_checked"]), 1)
        self.assertEqual(r["not_checked"][0]["ticket"], "1901")
        self.assertEqual(len(r["skipped"]), 1)
        self.assertIn("stage 2, not 1", r["skipped"][0]["why"])

    def test_a_failed_write_or_notify_is_listed_not_hidden(self):
        rs = rows(**{"1902": {"stage": 1, "stage_numbering": 2}})
        w, n = Rec(boom=None), Rec()
        calls = []

        def bad_first(item):
            calls.append(item["ticket"])
            if item["ticket"] == "1901":
                raise RuntimeError("kv down")
        r = ba.assign(rs, ["1901", "1902"], B, live=True, write=bad_first, notify=n)
        self.assertEqual(calls, ["1901", "1902"])
        self.assertEqual([c["ticket"] for c in n.calls], ["1902"])
        self.assertNotIn("1901", [a["ticket"] for a in r["assigned"]])
        self.assertEqual([x["ticket"] for x in r["not_checked"]], ["1901"])
        self.assertEqual(r["writes"], 1)
        # a failed notify never undoes a write
        w2, n2 = Rec(), Rec(boom=OSError("outbox"))
        r2 = ba.assign(rows(), ["1901"], B, live=True, write=w2, notify=n2)
        self.assertEqual(r2["writes"], 1)
        self.assertEqual(len(r2["assigned"]), 1)
        self.assertEqual(len([x for x in r2["not_checked"] if "notify failed" in x["why"]]), 1)
        written = rows()
        written["1901"]["builder"] = "cap"
        w3 = Rec()
        r3 = ba.assign(written, ["1901"], B, live=True, write=w3, notify=Rec(), done=["1901"])
        self.assertEqual(len(w3.calls), 0)
        self.assertEqual(r3["writes"], 0)

    def test_report_keys_are_fixed(self):
        r = ba.assign(rows(), ["1901"], B)
        self.assertEqual(set(r), {"shadow", "writes", "assigned", "unchanged", "skipped", "not_checked"})

    def test_module_imports_no_subprocess(self):
        src = (Path(ba.__file__)).read_text(encoding="utf-8")
        self.assertNotIn("subprocess", src)
        self.assertNotIn("import os", src)


class HostileInputs(unittest.TestCase):
    def go(self, rs, picked, bl=B, **kw):
        t0 = time.time()
        w = Rec()
        r = ba.assign(rs, picked, bl, live=True, write=w, notify=Rec(), **kw)
        self.assertLess(time.time() - t0, 5)
        return r, w

    def test_rows_not_a_dict(self):
        for bad in (None, [], "x", 5, [("1901", {})]):
            r, w = self.go(bad, ["1901"])
            self.assertEqual(w.calls, [])
            self.assertEqual(len(r["not_checked"]), 1)

    def test_row_not_a_dict_or_stage_not_int(self):
        for row in (None, [], "s", {"stage": "1"}, {"stage": True}, {"stage": 1.0}, {"stage": None}, {}, {"stage": 99}, {"stage": 1, "stage_numbering": 7}):
            r, w = self.go({"1901": row}, ["1901"])
            self.assertEqual(w.calls, [], row)
            self.assertEqual(len(r["not_checked"]), 1, row)

    def test_builders_with_non_strings(self):
        r, w = self.go(rows(), ["1901"], [None, 5, ["B"], {"a": 1}, " stark ", "stark"])
        self.assertEqual([c["builder"] for c in w.calls], ["stark"])
        r, w = self.go(rows(), ["1901"], [None, 5])
        self.assertEqual(w.calls, [])
        self.assertTrue(r["not_checked"][0]["why"].startswith("NOT CHECKED: no builder list"))
        for bad in ("cap", 5, {"cap": 1}, object()):
            r, w = self.go(rows(), ["1901"], bad)
            self.assertEqual(w.calls, [])

    def test_picked_with_odd_items(self):
        r, w = self.go({"1901": {"stage": 1, "stage_numbering": 2}, "5": {"stage": 1, "stage_numbering": 2}}, [1901, None, 10 ** 5000, True, 1.5, ["x"], "1901", 5, "5", {}])
        self.assertEqual(sorted(c["ticket"] for c in w.calls), ["1901", "5"])
        self.assertEqual(r["writes"], 2)
        for bad in (None, 5, "1901", {"1901": 1}):
            r, w = self.go(rows(), bad)
            self.assertEqual(w.calls, [])
            self.assertEqual(len(r["not_checked"]), 1)

    def test_picked_duplicates_and_many(self):
        picked = ["1901"] * 1000
        r, w = self.go(rows(), picked)
        self.assertEqual(len(w.calls), 1)

    def test_100k_picked(self):
        picked = [str(i) for i in range(100000)]
        rs = {str(i): {"stage": 1, "stage_numbering": 2} for i in range(100000)}
        t0 = time.time()
        w = Rec()
        r = ba.assign(rs, picked, B, live=False, write=w, notify=Rec())
        self.assertLess(time.time() - t0, 20)
        self.assertEqual(len(r["assigned"]), 100000)
        self.assertEqual(w.calls, [])

    def test_deep_nesting(self):
        deep = cur = []
        for _ in range(100000):
            nxt = []
            cur.append(nxt)
            cur = nxt
        r, w = self.go({"1901": {"stage": 1, "stage_numbering": 2, "builder": deep}, "1902": {"stage": 1, "stage_numbering": 2, "x": deep}}, ["1901", "1902"], [deep, "cap"])
        self.assertEqual([c["ticket"] for c in w.calls], ["1902"])

    def test_blank_or_non_string_builder_on_the_row_counts_as_unset(self):
        r, w = self.go({"1901": {"stage": 1, "stage_numbering": 2, "builder": ""}}, ["1901"])
        self.assertEqual(len(w.calls), 1)

    def test_load_counts_only_stages_1_to_4_and_listed_names(self):
        rs = {"1901": {"stage": 1, "stage_numbering": 2}, "a": {"stage": 1, "stage_numbering": 2, "builder": "cap"}, "7": {"stage": 5, "stage_numbering": 2, "builder": "banner"}, "8": {"stage": 1, "stage_numbering": 2, "builder": "Zed"}, "9": "junk"}
        r, w = self.go(rs, ["1901"])
        self.assertEqual([c["builder"] for c in w.calls], ["banner"])      # cap holds one row; the merged row of banner does not count (stage 5 = engine 5, numbering 2)

    def test_done_not_iterable_is_ignored_safely(self):
        r, w = self.go(rows(), ["1901"], done=5)
        self.assertEqual(len(w.calls), 1)


if __name__ == "__main__":
    unittest.main()
