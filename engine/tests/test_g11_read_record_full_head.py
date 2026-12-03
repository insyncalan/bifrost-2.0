"""Row 2049 (Bifrost SA): the read_record stores the FULL 40-hex head beside sha8, and every reader of the record carries it.
AP1 a new record stores head; AP2 a head that does not start with its sha8 is refused; AP3 an old-shape record (no head) is NOT CHECKED at the read gate (queue_tick.reads_of);
AP4 queue_tick.reads_of, read_tick.qa_reads_of and backfill_gates.facts_of each pass the full head into the read they build; AP5 a sha8 clash (same 8 hex, other head) gets no label end to end. Offline, no skips.
In (files touched): engine/bifrost/read_record.py, engine/bifrost/read_tick.py, engine/bifrost/live_gates.py, engine/bifrost/queue_label.py, tools/queue_tick.py, tools/backfill_gates.py."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import queue_label as ql, read_record, read_tick  # noqa: E402
import backfill_gates as bg  # noqa: E402
import queue_tick as qt  # noqa: E402
import kvfake_merge  # noqa: E402
import read_tick as cli  # noqa: E402

H = "a1b2c3d4" + "0" * 32          # the PR head
G = "a1b2c3d4" + "f" * 32          # another commit: same first 8 hex, other tail
AT = 1700000000
RUN = [{"name": "Tests passed", "head_sha": H, "status": "completed", "conclusion": "success", "completed_at": "2026-12-03T10:00:00Z"}]


def row(head=H, **kw):
    return dict(dict(row=1, stage=4, stage_numbering=2, pr=12, owner="Owner-x", gh_state=dict(head_sha=head)), **kw)


def rd(**kw):
    return dict(dict(pr=12, sha8=H[:8], verdict="APPROVE", by="Reader", commenter="Reader", at=100, pr_author="Builder"), **kw)


def rec(head=H, **kw):
    r = {"sha8": H[:8], "verdict": "APPROVE", "by": "reader-b", "commenter": "reader-b", "at": AT}
    if head is not None:
        r["head"] = head
    r.update(kw)
    return r


class RecordHead(unittest.TestCase):
    def test_a_new_record_stores_the_full_head(self):
        new, notes = read_record.read_record_patch(row(), rd())
        self.assertEqual(notes, [])
        self.assertEqual(new, dict(sha8=H[:8], head=H, verdict="APPROVE", by="Reader", commenter="Reader", at=100))
        self.assertRegex(new["head"], r"^[0-9a-f]{40}$")

    def test_a_new_record_through_the_read_tick_stores_the_head(self):
        k = kvfake_merge.kvl({"7": row()})
        self.addCleanup(k.loop.close)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "7-a1b2c3d4.json")
            f = {"ticket": "7", "pr": 12, "head_sha": H, "head8": H[:8], "read_at": "2020-01-01T00:10:00Z", "pr_author": "Builder", "not_checked": [], "not_checked_why": {},
                 "reads": [{"id": 1, "user": {"login": "Reader"}, "body": "READ 12 %s APPROVE (Reader, looked)" % H[:8], "created_at": "2020-01-01T00:00:00Z"}]}
            Path(p).write_text(json.dumps({"7": f}))
            out, rc = cli.run(k, [p], apply=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("7")["read_record"].get("head"), H)

    def test_head_must_start_with_sha8(self):
        for head in (G, "b" * 40, H[:8], H + "0", H.upper()):      # a head the READ names that is not the row's head, does not start with the sha8, or is not 40 lowercase hex
            new, notes = read_record.read_record_patch(row(), rd(head=head))
            self.assertIsNone(new, head)
            self.assertTrue(notes and notes[0].startswith("REFUSED: "), (head, notes))
        self.assertEqual(read_record.read_record_patch(row(), rd(head=H))[0]["head"], H)

    def test_an_old_shape_record_is_refused(self):
        r, why = qt.reads_of({"read_record": rec(head=None)})
        self.assertIsNone(r)
        self.assertEqual(why, "NOT CHECKED: the read_record has no head (old shape)")

    def test_a_bad_head_in_a_record_is_not_a_read(self):
        for bad in (H[:8], H[:39], H + "0", H.upper(), "", None, 5, "b" * 40):      # not 40 lowercase hex, or not starting with the record's sha8
            r, why = qt.reads_of({"read_record": rec(head=bad)})
            self.assertIsNone(r, repr(bad))
            self.assertTrue(why.startswith(("NOT CHECKED: ", "REFUSED: ")), (bad, why))

    def test_the_three_callers_carry_the_head(self):
        r, why = qt.reads_of({"read_record": rec()})
        self.assertIsNone(why)
        self.assertEqual(r[0]["head"], H)                                             # queue_tick.reads_of
        self.assertEqual(read_tick.qa_reads_of({"read_record": rec()})[0]["head"], H)      # read_tick.qa_reads_of
        p = {"number": 12, "ticket": "1500", "title": "Row 1500: x", "head": {"sha": H, "ref": "row-1500"}, "user": {"login": "author"}, "merged": True,
             "merged_by": {"login": "m"}, "merge_commit_sha": "c" * 40, "merged_at": "2026-11-20T10:00:00Z", "check_runs": [],
             "comments": [{"id": 1, "user": {"login": "x"}, "body": "READ 12 %s APPROVE (Reader, ok)" % H[:8], "created_at": "2026-11-20T09:00:00Z"}]}
        f = bg.facts_of(p)
        self.assertEqual([x.get("head") for x in f["reads"]], [H])                    # backfill_gates.facts_of

    def test_an_old_shape_record_gives_no_qa_read(self):
        self.assertEqual(read_tick.qa_reads_of({"read_record": rec(head=None)}), [])      # no head to carry: no QA read

    def test_a_sha8_clash_gets_no_label(self):
        reads, why = qt.reads_of({"read_record": rec(head=H)})
        self.assertIsNone(why)
        calls = []
        pr = {"head": {"sha": G}, "user": {"login": "Builder"}, "draft": False, "state": "open"}

        def send(op, *a, **k):
            calls.append(op)
            if op == "pr.get":
                return {"status": "done", "detail": pr}
            if op == "commit.checks":
                return {"status": "done", "detail": {"check_runs": [dict(RUN[0], head_sha=G)]}}
            return {"status": "done", "detail": {}}
        out = ql.label_queue_if_ready("5", reads, send=send)
        self.assertNotEqual(out["status"], "done", out)
        self.assertFalse(out["labeled"])
        self.assertFalse([c for c in calls if "label" in c.lower() and c != "commit.checks"], calls)
        self.assertFalse(ql.should_label(reads, [dict(RUN[0], head_sha=G)], G, author="Builder")[0])

    def test_should_label_does_not_count_a_headless_record_and_queue_tick_never_gives_it_one(self):
        # queue_label.should_label does not count a read with no head key (the old shape). The record that would give it is refused one step earlier.
        ok, why = ql.should_label([{"sha8": H[:8], "verdict": "APPROVE", "reader": "reader-b"}], RUN, H, author="Builder")
        self.assertFalse(ok, why)
        ok, why = ql.should_label([{"sha8": H[:8], "head": G, "verdict": "APPROVE", "reader": "reader-b"}], RUN, H, author="Builder")
        self.assertFalse(ok)
        r, why = qt.reads_of({"read_record": rec(head=None)})
        self.assertIsNone(r)

    def test_a_headless_changes_still_blocks_and_a_headless_approve_is_not_counted(self):
        approve = {"sha8": H[:8], "head": H, "verdict": "APPROVE", "reader": "reader-b"}
        headless_changes = {"sha8": H[:8], "verdict": "CHANGES", "reader": "reader-c"}
        ok, why = ql.should_label([approve, headless_changes], RUN, H, author="Builder")
        self.assertFalse(ok)
        self.assertIn("later read CHANGES", why)
        ok, why = ql.should_label([dict(headless_changes, verdict="APPROVE"), headless_changes], RUN, H, author="Builder")
        self.assertFalse(ok)

    def test_a_sha8_clash_gets_no_label_end_to_end_through_queue_tick_run(self):
        import test_g11_queue_tick as T
        h = T.HEAD
        g = h[:8] + "f" * 32

        def go(record_head, live_head):
            rr = T.rec()
            if record_head is None:
                rr.pop("head", None)
            else:
                rr["head"] = record_head
            f = T.Fake(heads={7: live_head})
            rep = qt.run({"1": T.row(read_record=rr)}, f, check_name="engine", live=True)
            return rep["lines"][0], [c[0] for c in f.calls if c[0] == "issue.label.add"]
        line, labels = go(h, h)
        self.assertEqual(labels, ["issue.label.add"], line)
        for rh, lh in ((g, h), (h, g)):      # the record names another head than the live PR head
            line, labels = go(rh, lh)
            self.assertEqual(labels, [], line)
            self.assertIn("not_ready", line)
        line, labels = go(None, h)      # old shape: NOT CHECKED, never a read
        self.assertEqual(labels, [], line)
        self.assertIn("NOT CHECKED: the read_record has no head (old shape)".split(": ", 1)[1], line)


if __name__ == "__main__":
    unittest.main()
