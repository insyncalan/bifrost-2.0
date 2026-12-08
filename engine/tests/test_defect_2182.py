"""Row 2182: the five-items hash is stable across Unicode forms, bad inputs are NOT CHECKED, kv_intake checks the time, create_row flags an incomplete existing row.
Stubs only; no real row, no network, no GitHub."""
import asyncio
import hashlib
import re
import unittest
import unicodedata

from bifrost import kv_intake, ready

BODY = "intro\n\n## Five items\n\nSize: S\nSplit: none\nRisk: none\nTest cases:\n1. café works | test: t.py::a\n2. b | test: t.py::b\n3. c | test: t.py::c\n4. d | test: t.py::d\n5. e | test: t.py::e\n\n## Words\n\nx\n"
H = ready.five_items_hash(BODY)


def old_hash(body):
    """The hash before row 2182 (no normalisation), kept here only to list the rows that would change."""
    out, on = [], False
    for ln in body.replace("\r\n", "\n").split("\n"):
        if re.match(r"^##\s+five items\s*$", ln, re.I):
            on = True
        elif on and ready.HEAD.match(ln) and not ready.PART.match(ln):
            break
        elif on and ln.strip():
            out.append(" ".join(ln.split()))
    return hashlib.sha256("\n".join(out).encode()).hexdigest() if on else None


class Five(unittest.TestCase):
    def test_the_five_items_hash_is_stable_across_unicode_forms(self):
        nfd = unicodedata.normalize("NFD", BODY)
        self.assertNotEqual(nfd, BODY)
        zw = BODY.replace("Size: S", "Size: S​").replace("Risk:", "Ri﻿sk:")
        ls = BODY.replace("Size: S\nSplit: none\n", "Size: S Split: none\u0085")
        self.assertIsNotNone(H)
        for name, v in (("NFD", nfd), ("ZWSP", zw), ("U+2028/U+0085", ls)):
            self.assertEqual(ready.five_items_hash(v), H, name)
        self.assertEqual(len({ready.five_items_hash(v) for v in (BODY, nfd, zw, ls)}), 1)
        self.assertTrue(ready.ready_lint(zw)[0] and ready.ready_lint(ls)[0])      # the lint still sees Size

    def test_zero_width_between_base_and_combining_mark_is_stable(self):
        split = BODY.replace("café", "cafe\u200b\u0301")
        bom = BODY.replace("café", "cafe\ufeff\u0301")
        self.assertEqual(ready.five_items_hash(split), H)
        self.assertEqual(ready.five_items_hash(bom), H)

    def test_the_hash_change_lists_every_affected_row(self):
        stored = {"1001": BODY, "1002": BODY.replace("Size: S", "Size: S​"), "1003": unicodedata.normalize("NFD", BODY),
                  "1004": BODY.replace("Split: none\n", "Split: none "), "1005": BODY.replace("café", "cafe")}      # stub list: stage 1 to 4 rows
        affected = sorted(t for t, b in stored.items() if old_hash(b) != ready.five_items_hash(b))
        print("2182 affected rows (stub list):", affected)
        self.assertEqual(affected, ["1002", "1003", "1004"])
        for t in ("1001", "1005"):      # plain bodies keep their stamp
            self.assertEqual(old_hash(stored[t]), ready.five_items_hash(stored[t]))

    def test_bad_hash_inputs_are_not_checked(self):
        for bad, word in ((None, "NoneType"), (b"## Five items\nSize: S", "bytes"), ("## Five items\nSize: \ud800", "lone surrogate")):
            h, why = ready.hash_or_reason(bad)
            self.assertIsNone(h)
            self.assertTrue(why.startswith("NOT CHECKED:") and word in why, why)
            self.assertIsNone(ready.five_items_hash(bad))      # no traceback


def ev(when):
    return {"ticket": "42", "evidence": None, "actor": "a", "time": when}


class Kv(unittest.TestCase):
    def test_the_intake_time_is_range_and_form_checked(self):
        for bad in ("0001-01-01T00:00:00+00:00", "9999-12-31T23:59:59+00:00", "2026-12-03", "2026-12-03T10:00:00", "2026-W01-1", "20260101T000000Z", "1999-12-31T23:59:59Z", "2100-01-01T00:00:00Z"):
            t, why = kv_intake.check_event(ev(bad))
            self.assertIsNone(t, bad)
            self.assertTrue(why.startswith("the event time"), why)
        for good in ("2026-12-03T10:00:00Z", "2026-12-03T10:00:00+04:00", "2000-01-01T00:00:00Z", "2026-12-03T10:00:00.5+00:00"):
            self.assertEqual(kv_intake.check_event(ev(good)), ("42", None), good)

    def test_create_row_flags_an_incomplete_existing_row(self):
        class Guard:
            async def write(self, *a, **k):
                raise RuntimeError("half written")

        class Kvl:
            guard, b, log_path = Guard(), None, None

            def __init__(self, got):
                self.got = got

            def _run(self, c):
                return asyncio.run(c)

            def get(self, t):
                return None if self.got is None else (self.got, 1)      # the real KVLedger.get: (row, revision)

        full = kv_intake.new_row({"ticket": "42", "time": "2026-12-03T10:00:00Z"}, "t")
        st, info = kv_intake.existing_info(Kvl({"stage": 0}), "42")      # the partial-row stub
        self.assertEqual((st, info), ("exists", {"stage": 0, "incomplete": True}))
        st, info = kv_intake.existing_info(Kvl(full), "42")
        self.assertEqual((st, info), ("exists", {"stage": 0, "incomplete": False}))


    def test_apply_creates_tells_an_incomplete_existing_row(self):      # read 11:55: apply_creates must not drop the incomplete flag
        class Guard:
            async def write(self, *a, **k):
                raise RuntimeError("half written")

        class Kvl:
            guard, b, log_path = Guard(), None, None

            def __init__(self, got):
                self.got = got

            def _run(self, c):
                return asyncio.run(c)

            def get(self, t):
                return None if self.got is None else (self.got, 1)      # the real KVLedger.get: (row, revision)

        full = kv_intake.new_row({"ticket": "42", "time": "2026-12-03T10:00:00Z"}, "t")
        creates = [("42", {"ticket": "42", "time": "2026-12-03T10:00:00Z", "evidence": None, "actor": "a"})]
        res = kv_intake.apply_creates(Kvl({"stage": 0}), creates, lambda t: {"status": "done", "_data": {"42": {"title": "A title"}}}, create=lambda t, r, why: ("exists", None))
        self.assertEqual((res["exists"], res["created"]), (["42"], []))
        self.assertEqual(len(res["not_checked"]), 1, res)
        self.assertIn("incomplete", res["not_checked"][0])
        res = kv_intake.apply_creates(Kvl(full), creates, lambda t: {"status": "done", "_data": {"42": {"title": "A title"}}}, create=lambda t, r, why: ("exists", None))
        self.assertEqual((res["exists"], res["not_checked"]), (["42"], []))

if __name__ == "__main__":
    unittest.main()
