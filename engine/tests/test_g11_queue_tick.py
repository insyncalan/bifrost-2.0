"""G11 R2 (row 1887): tools/queue_tick.py labels `queue` through an injected Dum-E send, only for stage 4 rows whose read_record APPROVE is on the current head and whose check is green. Dry by default; a done file makes a rerun call nothing. Fakes only: no GitHub, no KV, no ledger."""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import queue_tick as qt  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from tests import kvfake_merge  # noqa: E402

HEAD = "a" * 8 + "b" * 32
NEW = "c" * 8 + "d" * 32
AT = 1700000000


def rec(sha8=HEAD[:8], verdict="APPROVE", by="reader-b", commenter=None, at=AT):
    return {"sha8": sha8, "verdict": verdict, "by": by, "commenter": by if commenter is None else commenter, "at": at}


def row(pr=7, stage=6, **kw):
    d = {"stage": stage, "sub_state": "ready_to_merge", "pr": pr, "read_record": rec()}
    d.update(kw)
    return d


def cm(by, verdict="APPROVE", sha8=HEAD[:8], login=None, at=AT + 10, pr=7, line=None):
    """One issue comment: a READ line (or the whole line given) by login (default: the named reader)."""
    return {"user": {"login": login or by}, "created_at": at, "body": line or "READ %d %s %s (%s, test)" % (pr, sha8, verdict, by)}


def run_obj(sha=HEAD, name="engine", conclusion="success"):
    return {"name": name, "head_sha": sha, "status": "completed", "conclusion": conclusion, "completed_at": "2026-12-01T10:00:00Z"}


class Fake:
    """An injected Dum-E send: records every call; heads, checks and label replies per PR."""
    def __init__(self, heads=None, checks=None, label_reply=None, author="author-x", comments=None, comments_reply=None):
        self.calls, self.heads, self.author = [], heads or {}, author
        self.comments, self.comments_reply = comments or {}, comments_reply
        self.checks = checks if checks is not None else {}
        self.label_reply = label_reply or {"status": "done", "detail": {}}

    def __call__(self, op, repo, target, payload, requester, key, *a, **k):
        self.calls.append((op, repo, target, payload, requester, key))
        if op == "pr.get":
            h = self.heads.get(target, HEAD)
            if isinstance(h, list):      # one head per pr.get call, the last one stays
                h = h.pop(0) if len(h) > 1 else h[0]
            return {"status": "done", "detail": {"head": {"sha": h}, "draft": False, "state": "open", "user": {"login": self.author}}}
        if op == "issue.comments.list":
            if self.comments_reply is not None:
                return self.comments_reply
            cs = self.comments.get(target, [])
            return {"status": "done", "detail": {"count": len(cs), "complete": True, "last": cs}}
        if op == "commit.checks":
            return {"status": "done", "detail": {"check_runs": self.checks.get(target, [run_obj(payload["sha"])])}}
        return self.label_reply

    def labels(self):
        return [c for c in self.calls if c[0] == "issue.label.add"]


class Candidates(unittest.TestCase):
    def test_only_stage_4_rows_with_a_pr_and_no_hold_are_taken(self):
        rows = {
            "1": row(),                                         # taken
            "2": row(stage=3, sub_state="qa"),                  # engine 3
            "3": row(sub_state="rework"),                       # 4R
            "4": row(hold=True),                                # held
            "5": row(stopped={"at": 1, "reason": "x", "by": "y"}),
            "6": row(work="hold"),
            "7": row(pr=None),                                  # no pr: not touched
            "8": row(pr="9"),                                   # not an integer
            "9": row(pr=True),
            "10": row(stage=7, sub_state=None),                 # merged
            "11": row(hold=False),                              # taken (falsy hold)
        }
        got, nc = qt.candidates(rows)
        self.assertEqual([t for t, _, _ in got], ["1", "11"])
        self.assertEqual(nc, [])

    def test_a_row_outside_the_rules_is_not_checked(self):
        got, nc = qt.candidates({"1": row(stage=6, sub_state="qa"), "2": row(stage=99)})
        self.assertEqual(got, [])
        self.assertEqual(len(nc), 2)
        self.assertTrue(all(x.startswith("NOT CHECKED: ") for x in nc))


class Reads(unittest.TestCase):
    def test_read_record_becomes_one_read_and_no_record_gives_none(self):
        self.assertEqual(qt.reads_of(row()), ([{"sha8": HEAD[:8], "verdict": "APPROVE", "reader": "reader-b", "id": "rr:%s:%d" % (HEAD[:8], AT), "ts": AT}], None))
        self.assertEqual(qt.reads_of({"stage": 6}), ([], None))

    def test_a_partial_record_is_not_checked_and_a_bad_one_is_refused(self):
        for bad in (dict(rec(), by=None), dict(rec(), at="soon"), dict(rec(), sha8="abc"), {k: v for k, v in rec().items() if k != "commenter"}, "x"):
            r, why = qt.reads_of({"read_record": bad})
            self.assertIsNone(r)
            self.assertTrue(why.startswith("NOT CHECKED: "), bad)
        for bad in (rec(verdict="MAYBE"), rec(commenter="someone-else")):
            r, why = qt.reads_of({"read_record": bad})
            self.assertIsNone(r)
            self.assertTrue(why.startswith("REFUSED: "), bad)


class Tick(unittest.TestCase):
    def go(self, rows, fake=None, **kw):
        fake = fake or Fake()
        return qt.run(rows, fake, **kw), fake

    def test_done_not_ready_and_not_checked_are_three_different_lines(self):
        rows = {"1": row(pr=1), "2": row(pr=2, read_record=rec(verdict="CHANGES")), "3": row(pr=3)}
        fake = Fake(checks={3: "not a list"})
        rep, _ = self.go(rows, fake, apply=True)
        self.assertEqual(rep["lines"][0][:24], "queue 1 pr 1 done READ A")
        self.assertTrue(rep["lines"][1].startswith("queue 2 pr 2 not_ready "))
        self.assertTrue(rep["lines"][2].startswith("queue 3 pr 3 not_checked "))
        self.assertEqual((rep["labelled"], rep["not_ready"], rep["not_checked"], rep["rc"]), (1, 1, 1, 2))
        self.assertEqual([c[2] for c in fake.labels()], [1])

    def test_exit_codes(self):
        self.assertEqual(self.go({"1": row()})[0]["rc"], 0)
        self.assertEqual(self.go({"1": row(read_record=rec(commenter="other-z"))})[0]["rc"], 1)
        self.assertEqual(self.go({"1": row(), "2": row(read_record=rec(commenter="other-z")), "3": row(stage=99)})[0]["rc"], 2)

    def test_a_row_with_no_read_record_is_not_ready_and_makes_no_call(self):
        rep, fake = self.go({"1": row(read_record=None)})
        self.assertEqual(fake.calls, [])
        self.assertIn("not_ready no read_record", rep["lines"][0])

    def test_a_changed_head_voids_the_read(self):
        rep, fake = self.go({"1": row()}, Fake(heads={7: NEW}), apply=True)
        self.assertIn("not_ready stale (head moved)", rep["lines"][0])
        self.assertIn("the head is " + NEW[:8], rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_a_red_check_is_not_ready(self):
        rep, fake = self.go({"1": row()}, Fake(checks={7: [run_obj(conclusion="failure")]}), apply=True)
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_the_check_name_is_passed_through(self):
        fake = Fake(checks={7: [run_obj(name="Tests passed")]})
        self.assertIn("not_ready", self.go({"1": row()}, fake)[0]["lines"][0])          # default is engine
        fake = Fake(checks={7: [run_obj(name="Tests passed")]})
        self.assertIn("would label", self.go({"1": row()}, fake, check_name="Tests passed")[0]["lines"][0])

    def test_the_repo_is_passed_to_every_op_in_place_of_code(self):
        rep, fake = self.go({"1": row()}, apply=True, repo="some/repo")
        self.assertEqual({c[1] for c in fake.calls}, {"some/repo"})
        self.assertEqual({c[4] for c in fake.calls}, {"queue_tick"})
        self.assertEqual(fake.labels()[0][3], {"labels": ["queue"]})
        self.assertEqual(fake.labels()[0][5], "queue:7:" + HEAD[:8])

    def test_rerun_makes_no_second_label_call_and_a_new_head_is_a_new_key(self):
        rep, fake = self.go({"1": row()}, apply=True)
        self.assertEqual((rep["labelled"], rep["keys"], len(fake.labels())), (1, {"queue:7:" + HEAD[:8]}, 1))
        rep2, fake2 = self.go({"1": row()}, apply=True, done=rep["keys"])
        self.assertEqual((rep2["labelled"], fake2.calls, rep2["rc"]), (0, [], 0))
        self.assertIn("already labelled", rep2["lines"][0])
        new = {"1": row(read_record=rec(sha8=NEW[:8]))}
        rep3, fake3 = self.go(new, Fake(heads={7: NEW}), apply=True, done=rep["keys"])
        self.assertEqual((rep3["labelled"], len(fake3.labels())), (1, 1))

    def test_dry_run_makes_no_label_call(self):
        rep, fake = self.go({"1": row()})
        self.assertEqual(fake.labels(), [])
        self.assertEqual({c[0] for c in fake.calls}, {"pr.get", "commit.checks", "issue.comments.list"})
        self.assertIn("would label", rep["lines"][0])
        self.assertEqual((rep["would"], rep["labelled"], rep["keys"]), (1, 0, set()))
        rep2, fake2 = self.go({"1": row()}, apply="yes")      # only exactly True is live
        self.assertEqual(fake2.labels(), [])

    def test_a_failed_label_call_and_a_raising_client_are_not_checked_for_that_ticket_only(self):
        rep, fake = self.go({"1": row(pr=1), "2": row(pr=2)}, Fake(label_reply={"status": "failed"}), apply=True)
        self.assertEqual((rep["not_checked"], rep["labelled"], rep["keys"]), (2, 0, set()))

        def boom(op, repo, target, *a, **k):
            if target == 1:
                raise RuntimeError("secret detail")
            return Fake()(op, repo, target, *a)
        rep = qt.run({"1": row(pr=1), "2": row(pr=2)}, boom, apply=True)
        self.assertIn("queue 1 pr 1 not_checked the client raised RuntimeError", rep["lines"][0])
        self.assertNotIn("secret", " ".join(rep["lines"]))
        self.assertEqual(rep["labelled"], 1)

    def test_reader_rule_exact_or_same_name(self):
        rows = {"1": row(read_record=rec(by="Author-X"))}
        self.assertIn("would label", self.go(rows, reader_rule="exact")[0]["lines"][0])          # exact: the case differs (self-approval risk, so not the default)
        self.assertIn("not_ready", self.go(rows)[0]["lines"][0])                                    # the DEFAULT is same_name (Jarvis 17:07)
        self.assertEqual(qt.READER_RULE, "same_name")
        self.assertIn("not_ready", self.go(rows, reader_rule="same_name")[0]["lines"][0])        # whole word, case-insensitive
        rows = {"1": row(read_record=rec(by="reader-b"))}
        self.assertIn("would label", self.go(rows, reader_rule="same_name")[0]["lines"][0])

    def test_the_owner_is_excluded_as_a_reader(self):
        fake = Fake(comments={7: [cm("owner-o")]})
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(by="owner-o"))}, fake, apply=True)
        self.assertIn("not_ready the reader owner-o is the row owner", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake(comments={7: [cm("owner-o", at=AT + 50)]})      # an owner APPROVE in a comment never counts either
        rep, _ = self.go({"1": row(owner="Owner-O (lead)", read_record=rec(verdict="CHANGES"))}, fake, apply=True)
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        self.assertEqual(len(self.go({"1": row(owner="owner-o")})[1].labels()), 0)
        rep, fake = self.go({"1": row(owner="owner-o")}, apply=True)      # control: another reader labels
        self.assertEqual(len(fake.labels()), 1)

    def test_the_pr_author_is_excluded_as_a_reader(self):
        fake = Fake(comments={7: [cm("author-x", at=AT + 50)]})
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(verdict="CHANGES"))}, fake, apply=True)      # a later APPROVE by the author does not beat the CHANGES
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake()
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(by="author-x"))}, fake, apply=True, reader_rule="exact")
        self.assertIn("the reader author-x is the PR author", rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_the_newest_read_wins(self):
        fake = Fake(comments={7: [cm("reader-c", "CHANGES")]})      # a later CHANGES beats the earlier record APPROVE
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, apply=True)
        self.assertIn("not_ready READ CHANGES by reader-c", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake(comments={7: [cm("reader-c", "CHANGES", at=AT - 10)]})      # an older CHANGES loses to the record APPROVE
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, apply=True)
        self.assertEqual(len(fake.labels()), 1)
        fake = Fake(comments={7: [cm("reader-c", "CHANGES", at=AT + 5), cm("reader-d", "APPROVE", at=AT + 9)]})
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, apply=True)[1].labels()), 1)

    def test_a_retracted_read_does_not_label(self):
        line = "READ 7 %s RETRACTED (reader-b, test)" % HEAD[:8]
        fake = Fake(comments={7: [cm("reader-b", line=line)]})
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, apply=True)
        self.assertIn("retracted", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake(comments={7: [cm("reader-z", line=line)]})      # a stranger cannot retract another reader's read
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, apply=True)[1].labels()), 1)

    def test_a_head_that_moves_before_the_label_gets_no_label(self):
        fake = Fake(heads={7: [HEAD, NEW]})
        rep, _ = self.go({"1": row()}, fake, apply=True)
        self.assertIn("not_ready head moved %s -> %s" % (HEAD[:8], NEW[:8]), rep["lines"][0])
        self.assertEqual((fake.labels(), rep["labelled"], rep["keys"], rep["rc"]), ([], 0, set(), 0))
        self.assertEqual([c[0] for c in fake.calls][-1], "pr.get")      # the re-read is the last call before the (absent) label
        fake = Fake()
        rep, _ = self.go({"1": row()}, fake, apply=True)
        ops = [c[0] for c in fake.calls]
        self.assertEqual(ops[-2:], ["pr.get", "issue.label.add"])      # same head: re-read, then label
        fake = Fake(heads={7: [HEAD, NEW]})
        self.assertIn("would label", self.go({"1": row()}, fake)[0]["lines"][0])      # dry never re-reads and never labels

    def test_comments_not_read_is_not_checked_and_never_labels(self):
        for reply in ({"status": "failed"}, {"status": "done", "detail": {"count": 3, "complete": True, "last": []}}):
            fake = Fake(comments_reply=reply)
            rep, _ = self.go({"1": row()}, fake, apply=True)
            self.assertIn("not_checked issue.comments.list", rep["lines"][0])
            self.assertEqual((fake.labels(), rep["rc"]), ([], 2))

    def test_no_kv_write_and_no_ledger_write(self):
        k = kvfake_merge.kvl({"1": row()})
        before = dict(k.bucket.d)
        rows = k.rows()
        rep = qt.run(rows, Fake(), apply=True)
        self.assertEqual(rep["labelled"], 1)
        self.assertEqual((k.bucket.updates, k.bucket.d), ([], before))
        src = open(qt.__file__).read()
        for word in ("ledger.submit", "guard.write", ".update(", ".put("):
            self.assertNotIn(word, src)


class Cli(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)

    def main(self, argv, rows, fake):
        k = kvfake_merge.kvl(rows)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(kv_ledger, "cli_open", lambda by: k), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = qt.main(argv, send=fake)
        return rc, out.getvalue(), err.getvalue()

    def test_apply_twice_labels_once_and_dry_writes_no_file(self):
        fake = Fake()
        rc, out, _ = self.main(["--kv", "--state", self.d], {"1": row()}, fake)
        self.assertEqual((rc, fake.labels(), list(Path(self.d).iterdir())), (0, [], []))
        rc, out, _ = self.main(["--kv", "--state", self.d, "--apply"], {"1": row()}, fake)
        self.assertEqual((rc, len(fake.labels())), (0, 1))
        self.assertEqual(json.loads((Path(self.d) / "queue-done.json").read_text()), ["queue:7:" + HEAD[:8]])
        rc, out, _ = self.main(["--kv", "--state", self.d, "--apply"], {"1": row()}, fake)
        self.assertEqual((rc, len(fake.labels())), (0, 1))
        self.assertIn("labelled=0", out)

    def test_flags_and_refusals(self):
        self.assertEqual(self.main(["--apply", "--kv"], {}, Fake())[0], 2)                 # --apply needs --state
        self.assertEqual(self.main([], {}, Fake())[0], 2)                                  # --kv is required
        (Path(self.d) / "queue-done.json").write_text("{not json")
        rc, _, err = self.main(["--kv", "--state", self.d], {"1": row()}, Fake())
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", err)

    def test_the_check_name_flag(self):
        fake = Fake(checks={7: [run_obj(name="Tests passed")]})
        rc, out, _ = self.main(["--kv", "--check-name", "Tests passed"], {"1": row()}, fake)
        self.assertIn("would label", out)


if __name__ == "__main__":
    unittest.main()
