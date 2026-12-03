"""Row 2039 (Bifrost SA, BIF-03): a read APPROVE counts for a PR head only on the FULL 40-hex head, never on its first 8 hex.
A read record that carries "head" is matched on that full head; one with a short or other head is refused. A record with no "head" key is the old shape and keeps its sha8 match (the producers now write "head"; refusing the old shape is a later row).
The WORX regex of tower-ref/ledger_guard.py:54 is outside this row (row text: Out); AP4 here covers queue_label's own 40-hex rule. Offline."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from bifrost import queue_label as ql  # noqa: E402

H = "a1b2c3d4" + "0" * 32          # the PR head
G = "a1b2c3d4" + "f" * 32          # a ground commit: same first 8 hex, other tail
RUN = [{"name": "Tests passed", "head_sha": H, "status": "completed", "conclusion": "success", "completed_at": "2026-12-03T10:00:00Z"}]


def read(head=None, verdict="APPROVE", reader="Hawkeye", **kw):
    r = {"sha8": H[:8], "verdict": verdict, "reader": reader, "id": "c1", "ts": 1}
    if head is not None:
        r["head"] = head
    r.update(kw)
    return r


class FullHead(unittest.TestCase):
    def test_approve_needs_the_full_40_hex_head(self):
        self.assertEqual(ql.should_label([read(H)], RUN, H, author="Stark")[0], True)
        for bad in (G, H[:39] + "1", H.upper()):
            self.assertFalse(ql.should_label([read(bad)], RUN, H, author="Stark")[0], bad)

    def test_same_sha8_other_head_gets_no_approve(self):
        run_g = [dict(RUN[0], head_sha=G)]
        go, why = ql.should_label([read(H)], run_g, G, author="Stark")      # the approval was written for H; the PR head is now G
        self.assertFalse(go)
        self.assertIn("no read on head", why)

    def test_an_8_char_read_is_refused(self):
        for short in (H[:8], H[:7], "", None, 12345678, H + "0"):
            go, why = ql.should_label([dict(read(), head=short)], RUN, H, author="Stark")
            self.assertFalse(go, repr(short))
            self.assertIn("carries no full 40-hex head", why)

    def test_the_head_rule_of_queue_label_is_40_lowercase_hex(self):
        for bad in (H[:39], H + "0", H.upper(), "g" * 40, None, 7):
            self.assertEqual(ql.should_label([read(H)], RUN, bad, author="Stark"), (False, "head is not a 40-hex sha"), repr(bad))

    def test_queue_label_not_set_on_a_sha8_clash(self):
        calls = []
        pr = {"head": {"sha": G}, "user": {"login": "Stark"}, "draft": False, "state": "open"}

        def send(op, *a, **k):
            calls.append(op)
            if op == "pr.get":
                return {"status": "done", "detail": pr}
            if op == "commit.checks":
                return {"status": "done", "detail": {"check_runs": [dict(RUN[0], head_sha=G)]}}
            return {"status": "done", "detail": {}}
        out = ql.label_queue_if_ready("5", [read(H)], send=send)
        self.assertNotEqual(out["status"], "done", out)
        self.assertFalse(out["labeled"])
        self.assertFalse([c for c in calls if "label" in c.lower() and c != "commit.checks"], calls)

    def test_a_changes_with_an_unreadable_head_still_blocks_and_a_newline_is_no_head(self):
        for odd in (None, "", H[:8], H + "\n", 5):
            go, why = ql.should_label([read(H), dict(read(H, verdict="CHANGES", reader="Other"), head=odd)], RUN, H, author="Stark")
            self.assertFalse(go, repr(odd))
            self.assertIn("later read CHANGES", why)
        go, _ = ql.should_label([read(H), read(G, verdict="CHANGES", reader="Other")], RUN, H, author="Stark")      # a CHANGES that names ANOTHER full head does not block this head
        self.assertTrue(go)
        self.assertEqual(ql.should_label([dict(read(), head=H + "\n")], RUN, H + "\n", author="Stark"), (False, "head is not a 40-hex sha"))
        self.assertFalse(ql.should_label([dict(read(), head=H + "\n")], RUN, H, author="Stark")[0])

    def test_a_record_without_head_keeps_the_old_sha8_match(self):
        """Row 2049: a read record that holds only the 8-hex sha8 and no full head is an old-shape record.
        It is not counted as an APPROVE on this head."""
        self.assertFalse(ql.should_label([read()], RUN, H, author="Builder")[0])


if __name__ == "__main__":
    unittest.main()
