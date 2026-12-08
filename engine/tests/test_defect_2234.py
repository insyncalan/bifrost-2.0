"""Row 2234: a QA verdict move (3 -> 4 QA_PASSED, 3 -> 2 QA_FAILED) writes `entered` (the caller's `now`, whole seconds, the same value as the qa_events ts) in the same single guarded compare-and-set write as the stage.
Fake KV only (tests/kvfake_merge.py, the tower-ref guard): nothing live."""
import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, qa_record as rec  # noqa: E402
from tests import kvfake_merge as fk  # noqa: E402

H = "a" * 40
H8 = H[:8]
NEED = {"test_honesty": True, "scope": True, "ci": True, "read": False, "by_eye": False}
AT = "2026-11-30T01:00:00+00:00"
NOW = 1_800_000_000
OLD = 1_700_000_000
FAIL_EVENT = {"type": "QA_FAILED", "ticket": "1", "head_sha": H}


def ln(check, result="pass", run_id=1):
    return {"check": check, "ticket": "1", "head": H, "result": result, "run_id": run_id, "finished_at": AT}


def order(lines=None):
    return {"ticket": "1", "need": dict(NEED), "lines": [ln(c) for c in ("test_honesty", "scope", "ci")] if lines is None else lines}


def row(**kw):
    return dict({"row": 1, "stage": 3, "sub_state": "qa", "stage_numbering": 2, "gh_state": {"head_sha": H}}, **kw)


# the two verdicts: (name, order, event, new stage)
PASSED = ("QA_PASSED", None, None, 4)
FAILED = ("QA_FAILED", [ln("test_honesty")], FAIL_EVENT, 2)


def put(k, o=None, ev=None, now=NOW, apply=True):
    return rec.write_qa_record(k, "1", o if o is not None else order(), ev, now, apply=apply)


def run_verdict(case, stored=None, now=NOW):
    name, lines, ev, to = case
    k = fk.kvl({"1": stored if stored is not None else row()})
    r = put(k, o=order(lines), ev=ev, now=now)
    return k, r, to


class T(unittest.TestCase):
    def test_a_qa_verdict_move_writes_entered_in_the_same_write(self):
        for case in (PASSED, FAILED):
            k, r, to = run_verdict(case)
            new = k.bucket.row("1")
            self.assertEqual(k.bucket.updates, ["1"], case[0])             # one guarded write
            self.assertEqual((new["stage"], new["entered"]), (to, NOW), case[0])
            self.assertIs(type(new["entered"]), int)
            self.assertEqual(new["qa_events"][-1]["type"], case[0])        # the stage, entered and qa_events are in that one write

    def test_entered_equals_the_event_ts(self):
        for case in (PASSED, FAILED):
            k, _, _ = run_verdict(case)
            new = k.bucket.row("1")
            self.assertEqual(new["entered"], new["qa_events"][-1]["ts"], case[0])
            self.assertEqual(new["entered"], NOW)

    def test_a_hostile_clock_is_not_checked_and_no_move(self):
        bad = (None, "", 1.5, -5, True, "1800000000", 0)
        self.assertEqual(len(bad), 7)
        for now in bad:
            k = fk.kvl({"1": row()})
            r = put(k, now=now)
            self.assertTrue(r["notes"][0].startswith("NOT CHECKED: "), repr(now))
            self.assertEqual((r["changed"], r["applied"], r["refused"]), (False, False, True), repr(now))
            self.assertEqual((k.bucket.updates, k.bucket.row("1")), ([], row()), repr(now))
        for now in (None, 0):                                              # a QA_FAILED event too
            k = fk.kvl({"1": row()})
            r = put(k, o=order([ln("test_honesty")]), ev=FAIL_EVENT, now=now)
            self.assertTrue(r["notes"][0].startswith("NOT CHECKED: "))
            self.assertEqual((k.bucket.updates, k.bucket.row("1")), ([], row()))

    def test_a_failed_write_keeps_the_old_row(self):
        # 1: the revision changed under us (compare-and-set lost)
        k = fk.kvl({"1": row(entered=OLD)})
        other = row(entered=OLD, title="moved")
        k.bucket.before_update = lambda key: k.bucket.d.__setitem__(key, (json.dumps(other).encode(), 99))
        with self.assertRaises(fk.WrongLast):
            put(k)
        self.assertEqual(k.bucket.row("1"), other)                         # stage, entered, qa, qa_events as they were
        # 2: the guard fails the write
        stored = row(entered=OLD)
        k2 = fk.kvl({"1": stored})
        k2.guard = _Refusing("guard said no")
        with self.assertRaises(kv_ledger.NotChecked):
            put(k2)
        self.assertEqual(k2.bucket.row("1"), stored)
        self.assertEqual(k2.bucket.updates, [])

    def test_no_move_means_no_entered_change(self):
        # a rerun of the same facts
        k = fk.kvl({"1": row()})
        put(k)
        after = k.bucket.row("1")
        r = put(k, now=NOW + 99)
        self.assertEqual((r["changed"], k.bucket.row("1")), (False, after))
        self.assertEqual(k.bucket.row("1")["entered"], NOW)
        # a row not at engine stage 3
        for st in (1, 4):
            k = fk.kvl({"1": row(stage=st, entered=OLD)})
            before = k.bucket.row("1")
            r = put(k)
            self.assertFalse(r["changed"])
            self.assertEqual((k.bucket.row("1"), k.bucket.updates), (before, []), st)
        # a no-verdict result: lines stored, no move
        k = fk.kvl({"1": row(entered=OLD)})
        r = put(k, o=order([ln("test_honesty")]))
        self.assertTrue(r["applied"])
        self.assertEqual(r["moved_to"], None)
        new = k.bucket.row("1")
        self.assertEqual((new["stage"], new["entered"]), (3, OLD))
        k = fk.kvl({"1": row()})
        put(k, o=order([ln("test_honesty")]))
        self.assertNotIn("entered", k.bucket.row("1"))

    def test_an_old_entered_is_replaced_on_a_move(self):
        base = row()
        k = fk.kvl({"1": dict(base, entered=OLD, title="t", release="", owner="x")})
        put(k)
        new = k.bucket.row("1")
        self.assertEqual(new["entered"], NOW)
        k2 = fk.kvl({"1": dict(base, title="t", release="", owner="x")})
        put(k2)
        self.assertEqual(k2.bucket.row("1")["entered"], NOW)
        for kk in (k, k2):                                                 # other fields unchanged (stage, qa, qa_events are the move's own)
            n = kk.bucket.row("1")
            self.assertEqual((n["title"], n["owner"], n["release"], n["gh_state"], n["row"], n["stage_numbering"]), ("t", "x", "", {"head_sha": H}, 1, 2))

    def test_the_guard_is_called_as_before_and_a_rejection_is_reported(self):
        g = _Counting()
        k = fk.kvl({"1": row()})
        k.guard = g
        put(k)
        self.assertEqual(len(g.calls), 1)                                  # one write per move
        self.assertEqual(g.calls[0]["new"]["entered"], NOW)
        self.assertEqual(g.calls[0]["kw"]["mode"], "update")
        # a guard that rejects the extra field: the words come out, nothing is bypassed (no second write)
        g2 = _Refusing("REFUSED by guard: field entered not allowed")
        k2 = fk.kvl({"1": row()})
        k2.guard = g2
        with self.assertRaises(kv_ledger.NotChecked) as cx:
            put(k2)
        self.assertIn("field entered not allowed", str(cx.exception))
        self.assertEqual(g2.n, 1)
        self.assertEqual(k2.bucket.updates, [])


class _Refusing:
    def __init__(self, words):
        self.words, self.n = words, 0

    async def write(self, *a, **kw):
        self.n += 1
        raise kv_ledger.NotChecked(self.words)


class _Counting:
    def __init__(self):
        self.calls = []

    async def write(self, b, key, new, **kw):
        self.calls.append({"key": key, "new": copy.deepcopy(new), "kw": kw})
        return 9


if __name__ == "__main__":
    unittest.main()
