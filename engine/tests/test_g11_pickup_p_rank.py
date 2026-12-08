"""Row 2045 (G11): the KV row fields p and rank, and the pickup queue order by them.
The guard and the bucket are fakes: no live KV, no tower, no Dum-E. No test is skipped."""
import datetime
import json
import os
import sys
import unittest
import weakref

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "engine"))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
from bifrost import kv_ledger, kv_pickup_plan  # noqa: E402
import pickup_queue  # noqa: E402
from kvfake_merge import Bucket  # noqa: E402

DUBAI = datetime.timezone(datetime.timedelta(hours=4))
NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=DUBAI)
BAD_P = ["P4", "p1", "P", "", " P1", "P1 ", "1", None, 1, 0, True, 1.5, ["P1"], {"p": "P1"}, ("P1",), "P0\n", "P00", "PO"]
BAD_RANK = [True, False, 1.0, 0.0, 2.5, -1, -(10 ** 30), "3", "x", "", None, [1], {"r": 1}, float("nan"), float("inf"), (1,), b"1"]


class FakeGuard:
    """Stands in for ledger_guard: records every write call, touches no store."""
    def __init__(self):
        self.calls = []

    async def write(self, b, key, new, **kw):
        self.calls.append(dict(key=key, new=new, **kw))
        return 99


class NoDirectBucket(Bucket):
    async def put(self, *a, **k):
        raise AssertionError("direct bucket put")

    async def create(self, *a, **k):
        raise AssertionError("direct bucket create")

    async def update(self, *a, **k):
        raise AssertionError("direct bucket update")


def ledger(rows):
    b = NoDirectBucket(rows)
    g = FakeGuard()
    k = kv_ledger.KVLedger(b, g, by="t")
    weakref.finalize(k, k.loop.close)      # the ledger owns an event loop: close it when it is collected
    return k, g, b


def lines_of(rows):
    out = []
    code = pickup_queue.main([], reader=lambda: (rows, []), now=NOW, out=out.append)
    return code, out


class P(unittest.TestCase):
    def test_p_accepts_only_p0_to_p3(self):
        for v in ("P0", "P1", "P2", "P3"):
            self.assertEqual(kv_ledger.check_p(v), v)
        for v in BAD_P:
            with self.assertRaises(kv_ledger.Refused, msg=repr(v)):
                kv_ledger.check_p(v)

    def test_rank_accepts_only_a_non_negative_int(self):
        for v in (0, 1, 7, 10 ** 12):
            self.assertEqual(kv_ledger.check_rank(v), v)
        for v in BAD_RANK:
            with self.assertRaises(kv_ledger.Refused, msg=repr(v)):
                kv_ledger.check_rank(v)

    def test_bad_p_or_rank_is_refused_never_a_traceback(self):
        for kind, bad in (("p", BAD_P), ("rank", BAD_RANK)):
            for v in bad:
                k, g, b = ledger({"5": {"stage": 1, "stage_numbering": 2}})
                out = []
                args = {kind: v}
                code = kv_ledger.p_rank_cli(k, "5", out=out.append, apply=True, **args)
                self.assertEqual(code, 2, repr(v))
                self.assertEqual(len(out), 1, repr(v))
                want = ("REFUSED: p %s is not one of P0 P1 P2 P3" if kind == "p" else "REFUSED: rank %s is not an int of 0 or more")
                self.assertTrue(out[0].startswith(want.split("%s")[0]) and out[0].endswith(want.split("%s")[1]), out)
                self.assertNotIn("\n", out[0])
                self.assertNotIn("Traceback", out[0])
                self.assertEqual(g.calls, [], repr(v))        # refused before any write
        k, g, b = ledger({"5": {"stage": 1, "stage_numbering": 2}})
        out = []
        self.assertEqual(kv_ledger.p_rank_cli(k, "5", p="P9", rank=-1, apply=True, out=out.append), 2)
        self.assertEqual(out, ["REFUSED: p P9 is not one of P0 P1 P2 P3"])      # one line, the first bad field
        self.assertEqual(g.calls, [])

    def test_huge_int_is_refused_in_one_line_never_a_traceback(self):
        cases = [("p", 10 ** 5000, "REFUSED: p <int of 16610 bits> is not one of P0 P1 P2 P3"),
                 ("rank", 10 ** 5000, "REFUSED: rank <int of 16610 bits> is above 1000000000000000000"),
                 ("rank", -10 ** 5000, "REFUSED: rank <int of 16610 bits> is not an int of 0 or more"),
                 ("rank", 10 ** 30, "REFUSED: rank 1000000000000000000000000000000 is above 1000000000000000000"),
                 ("rank", [10 ** 5000], "REFUSED: rank <value too large to show> is not an int of 0 or more")]
        for kind, v, want in cases:
            k, g, b = ledger({"5": {"stage": 1, "stage_numbering": 2}})
            out = []
            self.assertEqual(kv_ledger.p_rank_cli(k, "5", out=out.append, apply=True, **{kind: v}), 2, kind)
            self.assertEqual(out, [want])
            self.assertEqual(g.calls, [])
        deep = []
        for _ in range(100000): deep = [deep]
        for kind in ("p", "rank"):                                       # a list nested 100000 deep: one line, no RecursionError traceback
            k, g, b = ledger({"5": {"stage": 1, "stage_numbering": 2}})
            out = []
            self.assertEqual(kv_ledger.p_rank_cli(k, "5", out=out.append, apply=True, **{kind: deep}), 2, kind)
            self.assertEqual(len(out), 1); self.assertTrue(out[0].startswith("REFUSED: " + kind + " "), out)
            self.assertEqual(g.calls, [])
        self.assertEqual(kv_ledger.check_rank(10 ** 18), 10 ** 18)      # the cap itself is still valid

    def test_p_and_rank_go_through_the_guarded_writer(self):
        k, g, b = ledger({"5": {"stage": 1, "stage_numbering": 2, "title": "x"}})
        res = k.set_p_rank("5", p="P0", rank=3, cmd="p_rank", reason="row 2045", apply=True)
        self.assertTrue(res["applied"])
        self.assertEqual(len(g.calls), 1)
        c = g.calls[0]
        self.assertEqual((c["key"], c["by"], c["mode"], c["last"]), ("5", "t", "update", 1))
        self.assertEqual((c["new"]["p"], c["new"]["rank"], c["new"]["stage"], c["new"]["title"]), ("P0", 3, 1, "x"))
        self.assertEqual(b.updates, [])      # the bucket itself got no write (a direct write would have raised)
        k2, g2, _ = ledger({"5": {"stage": 1, "stage_numbering": 2}})
        k2.set_p_rank("5", p="P1", rank=0, apply=False)      # dry: nothing written
        self.assertEqual(g2.calls, [])
        k3, g3, _ = ledger({"5": {"stage": 1, "stage_numbering": 2}})
        k3.set_p_rank("5", p="P2", apply=True)      # p alone leaves rank off the row
        self.assertEqual(("p" in g3.calls[0]["new"], "rank" in g3.calls[0]["new"]), (True, False))
        with open(os.path.join(ROOT, "engine", "bifrost", "kv_ledger.py")) as f:
            src = f.read()
        i = src.index("def set_p_rank")
        body = src[i:src.index("\ndef ", i)] if "\ndef " in src[i:] else src[i:]
        body = body[:body.index("\n    def ")] if "\n    def " in body else body
        for bad in (".b.put(", ".b.update(", ".b.create(", "bucket.put(", "bucket.update("):
            self.assertNotIn(bad, body)
        self.assertIn("self.guard.write(", body)

    def test_order_is_stopped_then_p_then_rank_then_ticket(self):
        ts = ["10", "20", "30", "40", "50", "60", "70"]
        p = {"10": "P1", "20": "P1", "30": "P1", "40": "P0", "50": "P3", "60": "P1", "70": "P0"}
        rank = {"10": 5, "20": 1, "30": 1, "40": 9, "60": 0}
        got = kv_pickup_plan.order(ts, None, [("50", 100)], p=p, rank=rank)
        # 50 is stopped (first, though P3); then P0: 40 (rank 9) before 70 (no rank); then P1: 60 (0), 20 (1), 30 (1), 10 (5)
        self.assertEqual(got, ["50", "40", "70", "60", "20", "30", "10"])
        got = kv_pickup_plan.order(["9", "11", "2"], None, [("9", 5), ("2", 3)], p={"9": "P3", "2": "P3", "11": "P0"}, rank=None)
        self.assertEqual(got, ["2", "9", "11"])      # stopped, oldest first, before a P0

    def test_p0_jumps_a_lower_ticket_number(self):
        rows = {"100": {"stage": 1, "stage_numbering": 2, "p": "P1"}, "900": {"stage": 1, "stage_numbering": 2, "p": "P0"}}
        tickets, n = pickup_queue.ready_tickets(rows)
        self.assertEqual((tickets, n), (["900", "100"], 2))
        self.assertEqual(kv_pickup_plan.order(["100", "900"], None, p={"100": "P1", "900": "P0"}), ["900", "100"])

    def test_no_p_sorts_last_and_prints_not_checked(self):
        rows = {"1": {"stage": 1, "stage_numbering": 2}, "2": {"stage": 1, "stage_numbering": 2, "p": "P3"}, "3": {"stage": 1, "stage_numbering": 2, "p": "P0"}, "4": {"stage": 1, "stage_numbering": 2, "p": "p0"}, "5": {"stage": 2, "stage_numbering": 2}}
        tickets, n = pickup_queue.ready_tickets(rows)
        self.assertEqual(tickets, ["3", "2", "1", "4"])      # a bad stored p counts as no p
        code, out = lines_of(rows)
        self.assertEqual(code, 0)      # the exit code stays as today
        nc = [x for x in out if x.startswith("NOT CHECKED: ticket ")]
        self.assertEqual(nc, ["NOT CHECKED: ticket 1 has no p, sorted after P3", "NOT CHECKED: ticket 4 has an invalid p (p0), sorted after P3"])      # row 2173: a present bad p is worded as invalid
        self.assertEqual(json.loads(out[[i for i, x in enumerate(out) if x.startswith("[")][0]]), ["3", "2", "1", "4"])
        self.assertFalse(any("ticket 5" in x for x in nc))      # a row that is not Ready is not listed, so no line
        code, out = lines_of({"1": {"stage": 1, "stage_numbering": 2, "p": "P2"}})
        self.assertEqual([x for x in out if "has no p" in x], [])

    def test_rows_without_p_keep_the_old_order(self):
        rows = {"30": {"stage": 1, "stage_numbering": 2}, "10": {"stage": 1, "stage_numbering": 2}, "20": {"stage": 2, "stage_numbering": 2}, "5": {"stage": 1, "stage_numbering": 2, "stopped": {"at": 7, "reason": "r", "by": "b"}}}
        tickets, n = pickup_queue.ready_tickets(rows)
        self.assertEqual((tickets, n), (["5", "10", "30"], 3))
        self.assertEqual(kv_pickup_plan.order(["5", "3", "9", "4"], ["3", "4", "5"]), ["3", "4", "5", "9"])
        self.assertEqual(kv_pickup_plan.order(["5", "3", "9", "4"], ["3", "4", "5"], p={}, rank={}), ["3", "4", "5", "9"])
        self.assertEqual(kv_pickup_plan.order(["30", "10"], None, p=None, rank=None), ["30", "10"])      # the order given, as before


if __name__ == "__main__":
    unittest.main()
