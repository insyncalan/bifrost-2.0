"""Row 2241 (P0): the live intake took the TITLE of a new ticket only from the issue.get reply (_data / rows), but the real Dum-E consumer POPS _data, so probe #2240 was
never written: 'issue.get gave no title'. The title now comes from (1) the reply, (2) the fresh stored ISSUEBODY copy (same rule as stored_labels), else NOT CHECKED naming the sources.
Both call sites: the live path (--live-flag) and the --kv --apply path. Fakes only (stub store reader, fake send, recording guard); nothing live, no network, no real dume_store.py."""
import contextlib
import io
import json
import os
import time
import unittest

import test_g11_feed_intake as base
from test_g11_feed_intake import opened
import feed_events as fe
from bifrost import kv_intake

POPPED = {"status": "done"}      # the real shape: ok, no _data, no rows
LABELLED = {"status": "done", "detail": {"_data": {"7": {"number": 7, "labels": [{"name": "Bifrost 2.0"}]}}}}      # no title; the labels are here so the live label gate passes whatever the stored copy is


def fresh(title="Probe title", ticket=7, labels=("Bifrost 2.0",), **more):
    d = {"row": ticket, "repo": base.PLAN, "title": title, "state": "open", "labels": [{"name": n} for n in labels], "body": "b", "comments": [], "fetched_at": time.time() + 5}
    d.update(more)
    return d


class Both(base.Env):
    def setUp(self):
        super().setUp()
        os.environ.pop(fe.KILL_ENV, None)
        self.flag = os.path.join(self.d.name, "live.flag")
        self.reads = []
        self.stored = {}

    def read_store(self, t):
        self.reads.append(str(t))
        v = self.stored.get(str(t))
        if isinstance(v, Exception):
            raise v
        return v

    def go(self, mode, reply, stored="default", n=7):
        self.store.clear()
        self.kvl.guard.calls.clear()
        self.reads.clear()
        self.stored = {str(n): fresh(ticket=n) if stored == "default" else stored}
        with open(self.state, "w") as f:
            json.dump({"last_id": 1}, f)
        if mode == "live":
            with open(self.flag, "w") as f:
                f.write("live\n")
            args = ["--kv", "--apply", "--state-file", self.state, "--live-flag", self.flag, "--floor", "1"]
            os.environ.pop(fe.KILL_ENV, None)
        else:
            args = ["--kv", "--apply", "--state-file", self.state]
            os.environ[fe.KILL_ENV] = "1"
        r = reply if callable(reply) else (lambda *a, **k: reply)

        def send(op, repo, target, *a, **k):
            self.ops.append(op)
            x = r(op, repo, target, *a, **k)
            return x
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fe.main(args, fetch=self.fetch_of([opened(2, n)]), send=send, store_reader=self.read_store)
        return rc, out.getvalue(), err.getvalue()

    def last_id(self):
        with open(self.state) as f:
            return json.load(f)["last_id"]

    def modes(self):
        return ("live", "apply")


class Tests(Both):
    def test_ap1_popped_reply_with_a_fresh_stored_copy_creates_the_row(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, POPPED)
                self.assertEqual(self.store.get("7", {}).get("title"), "Probe title", out + err)
                self.assertEqual(rc, 0, out + err)
                self.assertNotIn("gave no title", out)
                self.assertEqual([(c["mode"], c["key"]) for c in self.kvl.guard.calls], [("create", "7")])

    def test_one_store_read_per_ticket(self):
        rc, out, err = self.go("live", POPPED)
        self.assertEqual(self.reads, ["7"])

    def test_source_order_reply_wins_over_the_stored_copy(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, base.doc_reply("7", title="From reply"), stored=fresh(title="From store"))
                self.assertEqual((rc, self.store["7"]["title"]), (0, "From reply"), out)

    def test_source_order_rows_in_the_reply_win_too(self):
        rep = {"status": "done", "rows": [{"row": "7", "title": "From rows"}]}
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, rep)
                self.assertEqual(self.store["7"]["title"], "From rows", out)

    def test_source_order_store_is_used_when_the_reply_has_no_title(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, base.doc_reply("7", title=None))
                self.assertEqual((rc, self.store["7"]["title"]), (0, "Probe title"), out)

    def test_no_title_anywhere_is_not_checked_naming_the_sources_and_transient(self):
        cases = {"not read": None, "stale": fresh(fetched_at=time.time() - 3600), "other ticket": fresh(ticket=8), "no title": fresh(title=None)}
        for m in self.modes():
            for why, doc in cases.items():
                with self.subTest((m, why)):
                    rc, out, err = self.go(m, LABELLED, stored=doc)
                    self.assertEqual((rc, self.store), (2, {}), out)
                    self.assertIn("NOT CHECKED: ticket 7: issue.get gave no title (issue.get reply has no title; stored copy: %s)" % why, out)
                    self.assertEqual(self.kvl.guard.calls, [])
                    if m == "apply":
                        self.assertEqual(self.last_id(), 1)      # transient: the event is read again

    def test_a_raising_store_reader_is_not_read(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, LABELLED, stored=OSError("x"))
                self.assertEqual((rc, self.store), (2, {}))
                self.assertIn("stored copy: not read", out)

    def test_bad_stored_titles_are_not_used(self):
        bad = [True, 5, ["t"], {"a": 1}, "", "   ", "x" * (kv_intake.MAX_TITLE + 1), None]
        for m in self.modes():
            for t in bad:
                with self.subTest((m, repr(t)[:20])):
                    rc, out, err = self.go(m, LABELLED, stored=fresh(title=t))
                    self.assertEqual((rc, self.store), (2, {}), out)
                    self.assertIn("stored copy: no title", out)

    def test_a_stored_copy_without_fetched_at_or_with_bad_row_is_not_used(self):
        for doc in (fresh(fetched_at=None), fresh(fetched_at=True), fresh(fetched_at=float("nan")), fresh(row=True), fresh(row="07"), fresh(row=None), fresh(row=7.0), fresh(fetched_at=time.time() + 10 ** 6), "junk", [1]):
            for m in self.modes():
                with self.subTest((m, repr(doc)[:40])):
                    rc, out, err = self.go(m, LABELLED, stored=doc)
                    self.assertEqual((rc, self.store), (2, {}), out)

    def test_a_stored_copy_older_than_the_request_is_not_used(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, LABELLED, stored=fresh(fetched_at=time.time() - 60))
                self.assertEqual((rc, self.store), (2, {}))
                self.assertIn("stored copy: stale", out)

    def test_control_characters_in_the_stored_title_are_cleaned_with_the_note(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, POPPED, stored=fresh(title="a\x00b\x1bc ‮ d"))
                self.assertEqual(self.store["7"]["title"], "a b c d")
                self.assertEqual(rc, 2)
                self.assertIn("title changed (control characters removed / cut to 256)", out)

    def test_a_stored_title_of_only_control_characters_is_not_checked_not_transient(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, POPPED, stored=fresh(title="\x00\x01\x02"))
                self.assertEqual((rc, self.store), (2, {}))
                self.assertIn("issue.get gave no title", out)
                if m == "apply":
                    self.assertEqual(self.last_id(), 2)      # as for a reply title of only control characters

    def test_a_stored_title_over_256_is_cut_with_the_note(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, POPPED, stored=fresh(title="z" * 300))
                self.assertEqual(self.store["7"]["title"], "z" * 256)
                self.assertEqual(rc, 2)
                self.assertIn("title changed", out)

    def test_a_stored_title_of_exactly_256_is_kept(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, POPPED, stored=fresh(title="y" * 256))
                self.assertEqual((rc, self.store["7"]["title"]), (0, "y" * 256), out)

    def test_a_reply_that_is_not_ok_never_reads_the_store(self):
        for m in self.modes():
            with self.subTest(m):
                rc, out, err = self.go(m, {"status": "failed"})
                self.assertEqual((rc, self.store), (2, {}))
                self.assertEqual(self.reads, [])

    def test_live_path_still_needs_the_label(self):
        rc, out, err = self.go("live", POPPED, stored=fresh(labels=("bug",)))
        self.assertEqual(self.store, {})
        self.assertIn("not labelled", out)


class Unit(unittest.TestCase):
    def test_stored_title_pure(self):
        now = time.time()
        self.assertEqual(fe.stored_title(fresh(title=" T "), "7", now), ("T", None))
        self.assertEqual(fe.stored_title(None, "7", now), (None, "not read"))
        self.assertEqual(fe.stored_title(fresh(ticket=9), "7", now), (None, "other ticket"))
        self.assertEqual(fe.stored_title(fresh(fetched_at=now - 100), "7", now), (None, "stale"))
        self.assertEqual(fe.stored_title(fresh(title="x" * (kv_intake.MAX_TITLE + 1)), "7", now), (None, "no title"))

    def test_apply_creates_without_a_stored_source_keeps_the_old_line(self):
        kvl = base.Kvl({})
        res = kv_intake.apply_creates(kvl, [("7", base.tc("7"))], lambda t: POPPED)
        self.assertEqual(res["not_checked"], ["NOT CHECKED: ticket 7: issue.get gave no title"])
        self.assertTrue(res["transient"])

    def test_a_raising_or_bad_stored_source_is_not_checked(self):
        def boom(t):
            raise RuntimeError("x")
        for fn, why in ((boom, "not read"), (lambda t: ("x" * (kv_intake.MAX_TITLE + 1), None), "no title"), (lambda t: (None, "z" * 100), "not read")):
            kvl = base.Kvl({})
            res = kv_intake.apply_creates(kvl, [("7", base.tc("7"))], lambda t: POPPED, stored_title=fn)
            self.assertIn("stored copy: %s)" % why, res["not_checked"][0])
            self.assertEqual(kvl.store, {})


if __name__ == "__main__":
    unittest.main()
