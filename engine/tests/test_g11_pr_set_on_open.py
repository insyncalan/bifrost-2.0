"""Row 2094: a PR event for a ticket whose ledger row has no pr sets the row's `pr` (one compare-and-set write); a different PR for a row that has one is refused (keep the first).
API pinned here: pr_set.plan(row, event, by="pr-set", now=None) -> {"new": row|None, "changed": bool, "result": "set"|"unchanged"|"refused"|"not checked", "lines": [text]} (pure);
pr_set.kv_writer(kvl, by="pr-set", cmd="pr-set") -> write(event) -> {"applied": bool, "rev", "lines", "tries"}; event = {"name": "PR_OPENED"|"READY_FOR_QA", "ticket": text|None, "pr": int}.
Fake KV only: no live KV, no GitHub, no network."""
import copy
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from bifrost import collector  # noqa: E402
try:
    from bifrost import pr_set  # noqa: E402
except ImportError:      # red until the module exists: each test then fails on its own
    pr_set = None
from tests import kvfake_merge as fk  # noqa: E402

NOW = 1764800000


def ev(pr=3333, ticket="5", name="PR_OPENED"):
    return {"name": name, "ticket": ticket, "pr": pr}


def row(**k):
    return dict(dict(row=5, stage=4, stage_numbering=2, title="t", owner="o"), **k)


class PrSet(unittest.TestCase):
    def test_open_sets_pr_once(self):
        before = row()
        out = pr_set.plan(copy.deepcopy(before), ev(), now=NOW)
        new = out["new"]
        self.assertEqual((out["result"], out["changed"], new["pr"]), ("set", True, 3333))
        self.assertIs(type(new["pr"]), int)
        self.assertEqual(len(new["fix_log"]), 1)
        rest = {k: v for k, v in new.items() if k not in ("pr", "fix_log")}
        self.assertEqual(rest, before)
        k = fk.kvl({"5": before})
        res = pr_set.kv_writer(k)(ev())
        self.assertEqual((res["applied"], len(k.bucket.updates), k.bucket.row("5")["pr"]), (True, 1, 3333))

    def test_second_event_same_pr_is_idempotent(self):
        have = row(pr=3333)
        out = pr_set.plan(copy.deepcopy(have), ev(), now=NOW)
        self.assertEqual((out["result"], out["changed"], out["new"]), ("unchanged", False, None))
        k = fk.kvl({"5": have})
        res = pr_set.kv_writer(k)(ev())
        self.assertEqual((res["applied"], k.bucket.updates, k.bucket.row("5")), (False, [], have))
        w = pr_set.kv_writer(fk.kvl({"5": row()}))
        self.assertEqual([w(ev())["applied"], w(ev())["applied"]], [True, False])

    def test_different_pr_keeps_first_and_says_so(self):
        have = row(pr=3333)
        out = pr_set.plan(copy.deepcopy(have), ev(pr=3400), now=NOW)
        self.assertEqual((out["result"], out["changed"], out["new"]), ("refused", False, None))
        self.assertEqual(out["lines"], ["pr not set: ticket 5 already has PR 3333, event is PR 3400"])
        k = fk.kvl({"5": have})
        res = pr_set.kv_writer(k)(ev(pr=3400))
        self.assertEqual((res["applied"], k.bucket.updates, k.bucket.row("5")["pr"], len(res["lines"])), (False, [], 3333, 1))

    def test_pr_without_ticket_sets_nothing(self):
        for t in (None, "", "  "):
            out = pr_set.plan(None, ev(ticket=t), now=NOW)
            self.assertEqual((out["result"], out["new"], out["lines"]), ("refused", None, ["pr not set: no ticket named"]))
        k = fk.kvl({"5": row()})
        reads = []
        real = k.get
        k.get = lambda t: reads.append(t) or real(t)
        res = pr_set.kv_writer(k)(ev(ticket=None))
        self.assertEqual((res["applied"], reads, k.bucket.updates, len(res["lines"])), (False, [], [], 1))
        self.assertIn("not set: no ticket named", res["lines"][0])

    def test_bad_numbers_refused_bounds_accepted(self):
        for bad in (0, -5, 100000000, True, "12", 3.5, None):
            out = pr_set.plan(row(), ev(pr=bad), now=NOW)
            self.assertEqual((out["result"], out["new"], len(out["lines"])), ("refused", None, 1), repr(bad))
            self.assertTrue(out["lines"][0].startswith("pr not set: "), repr(bad))
            k = fk.kvl({"5": row()})
            self.assertEqual((pr_set.kv_writer(k)(ev(pr=bad))["applied"], k.bucket.updates), (False, []), repr(bad))
        for good in (1, 99999999):
            out = pr_set.plan(row(), ev(pr=good), now=NOW)
            self.assertEqual((out["result"], out["new"]["pr"]), ("set", good))

    def test_pinned_and_missing_rows_untouched(self):
        pinned = row(pin={"by": "x"})
        out = pr_set.plan(copy.deepcopy(pinned), ev(), now=NOW)
        self.assertEqual((out["result"], out["new"], out["lines"]), ("refused", None, ["pr not set: row pinned"]))
        out = pr_set.plan(None, ev(), now=NOW)
        self.assertEqual((out["result"], out["new"], out["lines"]), ("not checked", None, ["pr not set: not checked: no row"]))
        k = fk.kvl({"5": pinned})
        self.assertEqual((pr_set.kv_writer(k)(ev())["applied"], k.bucket.updates, k.bucket.row("5")), (False, [], pinned))
        self.assertEqual((pr_set.kv_writer(k)(ev(ticket="9"))["applied"], k.bucket.updates), (False, []))

    def test_ready_for_qa_event_is_accepted_and_other_names_are_not(self):
        self.assertEqual(pr_set.plan(row(), ev(name="READY_FOR_QA"), now=NOW)["result"], "set")
        self.assertEqual(pr_set.plan(row(), ev(name="MERGED"), now=NOW)["result"], "refused")


class Writer(unittest.TestCase):
    def kv(self, rows):
        k = fk.kvl(rows)
        k.calls = []
        real = k.guard.write

        async def write(b, key, new, **kw):
            k.calls.append((key, dict(new), kw))
            return await real(b, key, new, **kw)
        k.guard = type("G", (), {"write": staticmethod(write)})()
        return k

    def test_one_cas_write_and_retry_on_conflict(self):
        k = self.kv({"5": row()})
        rev = k.get("5")[1]
        res = pr_set.kv_writer(k)(ev())
        self.assertEqual((res["applied"], res["tries"], len(k.calls)), (True, 1, 1))
        key, new, kw = k.calls[0]
        self.assertEqual((key, kw["mode"], kw["last"], new["pr"]), ("5", "update", rev, 3333))
        k = self.kv({"5": row()})
        hits = []

        def race(key):
            if not hits:
                hits.append(key)
                k.bucket.rev += 1
                k.bucket.d[key] = (json.dumps(row(title="hand edit")).encode(), k.bucket.rev)
        k.bucket.before_update = race
        res = pr_set.kv_writer(k)(ev())
        self.assertEqual((res["applied"], res["tries"], len(k.calls)), (True, 2, 2))
        self.assertNotEqual(k.calls[0][2]["last"], k.calls[1][2]["last"])
        got = k.bucket.row("5")
        self.assertEqual((got["pr"], got["title"]), (3333, "hand edit"))
        k = self.kv({"5": row()})

        def always(key):
            k.bucket.rev += 1
            k.bucket.d[key] = (json.dumps(row(title="x%d" % k.bucket.rev)).encode(), k.bucket.rev)
        k.bucket.before_update = always
        res = pr_set.kv_writer(k)(ev())
        self.assertEqual((res["applied"], len(k.calls), res["tries"]), (False, 5, 5))
        self.assertNotIn("pr", k.bucket.row("5"))
        self.assertTrue(res["lines"][0].startswith("pr not set: "))


class Collector(unittest.TestCase):
    def item(self, action, draft=False):
        pr = {"number": 3333, "title": "Row 5: x", "head": {"sha": "a" * 40, "ref": "row-5"}, "user": {"login": "insyncalan"}, "updated_at": "2026-12-03T10:00:00Z", "html_url": "u", "draft": draft}
        return {"event": "pull_request", "delivery": "d", "payload": {"action": action, "pull_request": pr, "sender": {"login": "clark"}}}

    def test_opened_gives_pr_opened_with_int_pr_drafts_included(self):
        for draft in (False, True):
            got = collector.Collector().ingest(self.item("opened", draft))
            self.assertEqual([(e["name"], e["ticket"], e["pr"]) for e in got], [("PR_OPENED", "5", 3333)] + ([("READY_FOR_QA", "5", 3333)] if draft is False else []), draft)      # row 2345: a PR opened with draft false is also ready for QA
            self.assertIs(type(got[0]["pr"]), int)

    def test_ready_for_review_carries_the_pr_number(self):
        got = collector.Collector().ingest(self.item("ready_for_review"))
        self.assertEqual([(e["name"], e["pr"]) for e in got], [("READY_FOR_QA", 3333)])


if __name__ == "__main__":
    unittest.main()
