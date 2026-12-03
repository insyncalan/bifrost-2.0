"""W6-2: Dum-E adds the queue label only with a read APPROVE on the exact head and a green check on that head."""
import re
import unittest
from pathlib import Path

from bifrost import queue_label as ql
from tests.test_w6_0_config import values

HEAD = "a" * 8 + "b" * 32
OTHER = "c" * 40


def rd(verdict="APPROVE", sha8=HEAD[:8], reader="reader-a", pr=7):
    return {"pr": pr, "sha8": sha8, "head": sha8 + HEAD[8:], "verdict": verdict, "reader": reader}


def run(conclusion="success", status="completed", name="Tests passed", sha=HEAD, at=None):
    r = {"name": name, "head_sha": sha, "status": status, "conclusion": conclusion}
    if at:
        r["completed_at"] = at
    return r


class ShouldLabel(unittest.TestCase):
    def go(self, reads, runs, head=HEAD, **kw):
        return ql.should_label(reads, runs, head, **kw)

    def test_1_approve_exact_head_and_success(self):
        self.assertEqual(self.go([rd()], [run()])[0], True)

    def test_2_no_reads(self):
        ok, why = self.go([], [run()])
        self.assertFalse(ok)
        self.assertIn("no read", why)

    def test_3_only_changes(self):
        self.assertFalse(self.go([rd("CHANGES")], [run()])[0])

    def test_4_approve_other_sha8(self):
        self.assertFalse(self.go([rd(sha8=OTHER[:8])], [run()])[0])

    def test_5_reader_is_author(self):
        self.assertFalse(self.go([rd(reader="author-x")], [run()], author="author-x")[0])

    def test_6_later_changes_on_same_head(self):
        self.assertFalse(self.go([rd(), rd("CHANGES", reader="reader-b")], [run()])[0])
        self.assertTrue(self.go([rd("CHANGES", reader="reader-b"), rd()], [run()])[0])
        self.assertTrue(self.go([rd(), rd("CHANGES", sha8=OTHER[:8])], [run()])[0])

    def test_7_success_on_other_head(self):
        self.assertFalse(self.go([rd()], [run(sha=OTHER)])[0])

    def test_8_not_green_conclusions(self):
        for c in ("failure", "timed_out", "cancelled", "skipped"):
            ok, why = self.go([rd()], [run(c)])
            self.assertFalse(ok, c)
            self.assertTrue(why, c)
        self.assertFalse(self.go([rd()], [run(None, status="in_progress")])[0])
        self.assertFalse(self.go([rd()], [])[0])

    def test_8b_newest_completed_run_wins(self):
        runs = [run("success", at="2026-11-29T10:00:00Z"), run("failure", at="2026-11-29T11:00:00Z")]
        self.assertFalse(self.go([rd()], runs)[0])
        runs = [run("failure", at="2026-11-29T10:00:00Z"), run("success", at="2026-11-29T11:00:00Z")]
        self.assertTrue(self.go([rd()], runs)[0])

    def test_8c_pending_rerun_after_success_fails_closed(self):
        for st in ("in_progress", "queued"):
            runs = [run("success", at="2026-11-29T10:00:00Z"), run(None, status=st)]
            ok, why = self.go([rd()], runs)
            self.assertFalse(ok, st)
            self.assertIn(st, why)
        runs = [run("success", at="2026-11-29T10:00:00Z"), dict(run(None, status="queued"), created_at="2026-11-29T11:00:00Z")]
        self.assertFalse(self.go([rd()], runs)[0])

    def test_9_wrong_check_name(self):
        self.assertFalse(self.go([rd()], [run(name="Scan")])[0])
        self.assertTrue(self.go([rd()], [run(name="Scan")], check_name="Scan")[0])

    def test_10_short_or_nonhex_head(self):
        for h in (HEAD[:8], "z" * 40, "", None):
            self.assertFalse(ql.should_label([rd(sha8=(h or "")[:8])], [run(sha=h)], h)[0], h)


class Op(unittest.TestCase):
    def fake(self, pr_reply=None, checks_reply=None, label_reply=None):
        sent = []
        pr_reply = pr_reply or {"status": "done", "detail": {"head": {"sha": HEAD}, "draft": False, "state": "open", "user": {"login": "author-x"}}}
        checks_reply = checks_reply or {"status": "done", "detail": {"check_runs": [run()]}}
        label_reply = label_reply or {"status": "done", "detail": {}}

        def send(op, repo, target, payload, requester, key, *a, **k):
            sent.append((op, repo, target, payload, requester, key))
            return {"pr.get": pr_reply, "commit.checks": checks_reply}.get(op, label_reply)
        return send, sent

    def labels(self, sent):
        return [s for s in sent if s[0] == "issue.label.add"]

    def test_11_green_path_one_label_call(self):
        send, sent = self.fake()
        r = ql.label_queue_if_ready(7, [rd()], send=send)
        self.assertEqual((r["status"], r["labeled"], r["head"]), ("done", True, HEAD))
        lab = self.labels(sent)
        self.assertEqual(len(lab), 1)
        self.assertEqual(lab[0][:5], ("issue.label.add", "code", 7, {"labels": ["queue"]}, "queue_label"))
        self.assertEqual(lab[0][5], "queue:7:" + HEAD[:8])
        cc = [s for s in sent if s[0] == "commit.checks"][0]
        self.assertEqual(cc[3], {"sha": HEAD})

    def test_11b_tolerant_shapes(self):
        send, sent = self.fake(pr_reply={"status": "done", "detail": {"head_sha": HEAD, "draft": False, "author": "author-x"}},
                               checks_reply={"status": "done", "detail": [run()]})
        self.assertTrue(ql.label_queue_if_ready(7, [rd()], send=send)["labeled"])

    def test_11c_no_author_is_not_checked(self):
        send, sent = self.fake(pr_reply={"status": "done", "detail": {"head": {"sha": HEAD}, "draft": False, "state": "open"}})
        r = ql.label_queue_if_ready(7, [rd()], send=send)
        self.assertEqual((r["status"], r["labeled"]), ("not_checked", False))
        self.assertIn("author", r["reason"])
        self.assertEqual(self.labels(sent), [])

    def test_11d_same_call_twice_same_key(self):
        send, sent = self.fake()
        ql.label_queue_if_ready(7, [rd()], send=send)
        ql.label_queue_if_ready(7, [rd()], send=send)
        self.assertEqual([s[5] for s in sent[:3]], [s[5] for s in sent[3:]])
        self.assertEqual(len({s[5] for s in self.labels(sent)}), 1)

    def test_11e_stale_head_through_op(self):
        new = "d" * 40
        send, sent = self.fake(pr_reply={"status": "done", "detail": {"head": {"sha": new}, "draft": False, "state": "open", "user": {"login": "author-x"}}},
                               checks_reply={"status": "done", "detail": {"check_runs": [run(sha=new)]}})
        r = ql.label_queue_if_ready(7, [rd()], send=send)
        self.assertEqual((r["status"], r["labeled"], r["head"]), ("not_ready", False, new))
        self.assertEqual(self.labels(sent), [])

    def test_12_not_ready_no_label(self):
        send, sent = self.fake()
        r = ql.label_queue_if_ready(7, [], send=send)
        self.assertEqual((r["status"], r["labeled"]), ("not_ready", False))
        self.assertEqual(self.labels(sent), [])

    def test_13_read_errors_are_not_checked(self):
        err = {"status": "error", "detail": {"error": "x"}}
        for kw in ({"pr_reply": err}, {"checks_reply": err}):
            send, sent = self.fake(**kw)
            r = ql.label_queue_if_ready(7, [rd()], send=send)
            self.assertEqual((r["status"], r["labeled"]), ("not_checked", False), kw)
            self.assertEqual(self.labels(sent), [])

    def test_14_label_error(self):
        send, sent = self.fake(label_reply={"status": "error", "detail": {"error": "x"}})
        r = ql.label_queue_if_ready(7, [rd()], send=send)
        self.assertFalse(r["labeled"])
        self.assertEqual(r["status"], "not_checked")

    def test_15_draft_or_closed_no_label(self):
        for extra in ({"draft": True, "state": "open"}, {"draft": False, "state": "closed"}):
            d = {"head": {"sha": HEAD}, "user": {"login": "author-x"}}
            d.update(extra)
            send, sent = self.fake(pr_reply={"status": "done", "detail": d})
            r = ql.label_queue_if_ready(7, [rd()], send=send)
            self.assertFalse(r["labeled"])
            self.assertEqual(self.labels(sent), [])


class Pin(unittest.TestCase):
    def test_16_default_label_is_the_mergify_label(self):
        found = set(values("label"))
        self.assertEqual(found, {ql.DEFAULT_LABEL})


if __name__ == "__main__":
    unittest.main()
