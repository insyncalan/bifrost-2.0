"""Row 2046 (G11) follow-up: tools/plan_tick.py --apply never ranks around a hole.
(1) an unreadable row or a row that is not an object: --apply writes NOTHING (NOT CHECKED line, exit 2); dry run unchanged.
(2) the first KV read error during --apply stops the writes (rows already written stay).
(3) the stage re-check on the fresh read: rows() says stage 0/1, get() says stage 2: not written.
Helpers come from test_g11_plan_tick.py (imported, not copied)."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_g11_plan_tick import Base, SUMMARY, ledger, row, hint  # noqa: E402

PLAN = {"10": hint(), "20": hint(), "30": hint()}


def rows3():
    return {"10": row(1, "P0"), "20": row(1, "P1"), "30": row(1, "P2")}


def second_get(b, key, make):
    """the first get(key) (inside rows()) is real; every later one returns make(real bytes, rev) or raises"""
    orig, seen = b.get, []

    async def get(k):
        e = await orig(k)
        if str(k) == key:
            seen.append(1)
            if len(seen) > 1:
                return make(e)
        return e
    b.get = get


class Unreadable(Base):
    def apply_with_bad(self, bad):
        k, g, b = ledger(rows3())
        b.d["20"] = (bad, 9)
        code, out, g, b = self.run_apply(None, PLAN, kv=(k, g, b))
        return code, out, g, b

    def check_nothing_written(self, code, out, g, b):
        self.assertEqual(code, 2, out)
        self.assertEqual(g.calls, [])
        self.assertEqual(b.updates, [])
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(SUMMARY.match(out[-1]).group(4), "0", out)      # written=0
        self.assertEqual(self.log_entries()[-1]["rc"], 2)

    def test_apply_writes_nothing_when_a_row_is_bad_json(self):
        self.check_nothing_written(*self.apply_with_bad(b"{not json"))

    def test_apply_writes_nothing_when_a_row_is_not_an_object(self):
        self.check_nothing_written(*self.apply_with_bad(b"[1, 2]"))

    def test_dry_run_with_a_bad_row_still_plans_the_rest(self):
        k, g, b = ledger(rows3())
        b.d["20"] = (b"{not json", 9)
        code, out, g, b = self.run_tool(None, PLAN, kv=(k, g, b))
        self.assertEqual(code, 2)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("dry", "2", "2", "0", "1"), out)


class KvReadError(Base):
    def test_first_read_error_stops_the_writes(self):
        k, g, b = ledger(rows3())

        def boom(e):
            raise RuntimeError("kv down")
        second_get(b, "20", boom)
        code, out, g, b = self.run_apply(None, PLAN, kv=(k, g, b))
        self.assertEqual(code, 2, out)
        self.assertEqual([c["key"] for c in g.calls], ["10"])      # 10 stays written, 20 failed, 30 NOT written (no hole in the ranks)
        self.assertEqual(g.calls[0]["new"]["rank"], 0)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "1", "1"), out)


class StageRecheck(Base):
    def test_row_that_moved_to_stage_2_is_not_written(self):
        k, g, b = ledger(rows3())
        second_get(b, "20", lambda e: type(e)(json.dumps(row(2, "P1")).encode(), e.revision))
        code, out, g, b = self.run_apply(None, PLAN, kv=(k, g, b))
        self.assertEqual(code, 2, out)
        self.assertEqual([c["key"] for c in g.calls], ["10"])      # 20 failed, the run stops: 30 is not written (no hole in the ranks)
        self.assertEqual(len([x for x in out if x.startswith("NOT CHECKED: ticket 20: ")]), 1, out)
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "3", "3", "1", "1"), out)


class NoFailedAttr:
    """a ledger object with no `failed` attribute: everything else goes to the real KVLedger"""
    def __init__(self, real):
        self.real = real

    def __getattr__(self, name):
        if name == "failed":
            raise AttributeError(name)
        return getattr(self.real, name)


class NoFailedAttribute(Base):
    def test_apply_writes_a_good_row_when_the_ledger_has_no_failed_attribute(self):
        k, g, b = ledger({"10": row(1, "P0")})
        self.assertFalse(hasattr(NoFailedAttr(k), "failed"))
        code, out, g, b = self.run_apply(None, {"10": hint()}, kv=(NoFailedAttr(k), g, b))
        self.assertEqual(code, 0, out)
        self.assertEqual([c["key"] for c in g.calls], ["10"])
        self.assertEqual(SUMMARY.match(out[-1]).groups(), ("apply", "1", "1", "1", "0"), out)


if __name__ == "__main__":
    unittest.main()
