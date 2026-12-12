"""Row 2316 part 1 (G11 V1 recount FAIL 3): the KV writer KVLedger.move refuses to land a row on stage 1 (Ready for Build) when neither the row nor `fields` holds a non-empty text ready_hash.
Nothing is written or sent on a refusal. seed_stage and back_move are named exceptions (allow_hashless). Real KVLedger on an in-memory bucket and a recording sender; nothing live.
Part 2 (the shipped reader spawn command, AP5 and AP6) is NOT built here: it waits for the tooling go."""
import asyncio
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import back_move, kv_ledger, seed_stage  # noqa: E402

CLOCK = 1796600000
WORDS = "READY_CHECK_PASSED needs a ready_hash (the five-item hash of the stored body): not checked, no body, no hash"


class Entry:
    def __init__(self, v, rev):
        self.value, self.revision = json.dumps(v).encode(), rev


class Bucket:
    def __init__(self, rows):
        self.rows = dict(rows)

    async def keys(self):
        return list(self.rows)

    async def get(self, k):
        return Entry(self.rows[k], 7)


class Guard:
    def __init__(self):
        self.writes = []

    async def write(self, b, key, new, **kw):
        self.writes.append((key, new))
        return 8


class Sender:
    def __init__(self):
        self.requests = []

    def __call__(self, op, row, payload, key, by, reason):
        self.requests.append(payload)


def ledger(row):
    s, g = Sender(), Guard()
    k = kv_ledger.KVLedger(Bucket({"12": row}), g, by="tester", stage_sender=s, clock=lambda: CLOCK, horizon=lambda: CLOCK + 60)
    return k, s, g


def row2(**kw):
    return dict({"row": 12, "stage": 0, "stage_numbering": 2, "title": "t"}, **kw)


class Refusal(unittest.TestCase):
    def test_kv_writer_refuses_ready_check_passed_without_body_hash(self):      # AP1
        k, s, g = ledger(row2())
        with self.assertRaises(kv_ledger.Refused) as c:
            k.move("12", "1", "t", "r", apply=True)
        self.assertIn(WORDS, str(c.exception))
        self.assertEqual((s.requests, g.writes), ([], []))

    def test_kv_writer_refuses_a_blank_body_hash(self):      # AP2
        for bad in ("", "  ", None, 5, True, ["a" * 64], {"h": 1}):
            k, s, g = ledger(row2(ready_hash=bad))
            with self.assertRaises(kv_ledger.Refused, msg=repr(bad)):
                k.move("12", "1", "t", "r", apply=True)
            self.assertEqual((s.requests, g.writes), ([], []), repr(bad))
        k, s, g = ledger(row2(ready_hash="a" * 64))      # a hash in `fields` is refused by the row 2186 key list (ready_hash is not a MOVE_FIELDS key): the hash must be on the row
        with self.assertRaises(kv_ledger.Refused):
            k.move("12", "1", "t", "r", apply=True, fields={"ready_hash": ""})
        self.assertEqual(s.requests, [])

    def test_kv_writer_still_writes_ready_check_passed_with_a_hash(self):      # AP3
        k, s, g = ledger(row2(ready_hash="a" * 64))
        self.assertTrue(k.move("12", "1", "t", "r", apply=True)["applied"])
        self.assertEqual([p["stage"] for p in s.requests], [1])

    def test_a_dry_move_to_stage_1_without_a_hash_is_refused_too(self):
        k, s, g = ledger(row2())
        with self.assertRaises(kv_ledger.Refused):
            k.move("12", "1", "t", "r")
        self.assertEqual(s.requests, [])

    def test_other_stages_and_a_row_already_at_1_need_no_hash(self):
        k, s, g = ledger(row2(stage=1))
        self.assertTrue(k.move("12", "2", "t", "r", apply=True)["applied"])
        k, s, g = ledger(row2(stage=1))
        self.assertFalse(k.move("12", "1", "t", "r", apply=True)["applied"])      # no change, no refusal
        k, s, g = ledger(row2())
        self.assertTrue(k.move("12", "2", "t", "r", apply=True)["applied"])

    def test_the_exemption_is_a_keyword_a_plain_caller_does_not_have(self):
        k, s, g = ledger(row2())
        self.assertTrue(k.move("12", "1", "t", "r", apply=True, allow_hashless=True)["applied"])
        k, s, g = ledger(row2())
        with self.assertRaises(kv_ledger.Refused):
            k.move("12", "1", "t", "r", apply=True, allow_hashless=False)


class Exempt(unittest.TestCase):
    def test_seed_stage_still_lands_on_stage_1_without_a_hash(self):
        k, s, g = ledger(row2())
        out = {"moves": [{"ticket": "12", "from": 0, "to": 1, "applied": False}], "kept": [], "not_at_backlog": [], "no_kv_row": [], "not_checked": [], "refused": [], "applied": True, "note": ""}
        with mock.patch.object(seed_stage, "decide_kv", lambda *a, **kw: (0, out, [("12", 1, "seed stage: test")])):
            code, rep = seed_stage.run_kv(k, {}, apply=True)
        self.assertEqual([p["stage"] for p in s.requests], [1], rep)
        self.assertEqual(rep["refused"], [])

    def test_back_move_still_lands_on_stage_1_without_a_hash(self):
        k, s, g = ledger(row2(stage=2))
        code, lines = back_move.run_kv(k, "12", "1", apply=True, event_id="e1")
        self.assertEqual((code, [p["stage"] for p in s.requests]), (0, [1]), lines)

    def test_a_plain_caller_is_refused_on_the_same_row(self):
        k, s, g = ledger(row2(stage=2))
        with self.assertRaises(kv_ledger.Refused):
            k.move("12", "1", "pickup", "r", apply=True)
        self.assertEqual(s.requests, [])


if __name__ == "__main__":
    unittest.main()
