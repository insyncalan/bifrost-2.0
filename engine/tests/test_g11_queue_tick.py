"""G11 R2 (row 1887): tools/queue_tick.py labels `queue` through an injected Dum-E send, only for stage 4 rows whose read_record APPROVE is on the current head and whose check is green. Dry by default; a done file makes a rerun call nothing. Fakes only: no GitHub, no KV, no ledger."""
import contextlib
import copy
import io
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import queue_tick as qt  # noqa: E402
from bifrost import kv_ledger  # noqa: E402
from tests import gh_facts_samples as samples, kvfake_merge  # noqa: E402

HEAD = "a" * 8 + "b" * 32
NEW = "c" * 8 + "d" * 32
AT = 1700000000


def rec(sha8=HEAD[:8], verdict="APPROVE", by="reader-b", commenter=None, at=AT):
    return {"sha8": sha8, "head": {HEAD[:8]: HEAD, NEW[:8]: NEW}.get(sha8, sha8 + "e" * 32), "verdict": verdict, "by": by, "commenter": by if commenter is None else commenter, "at": at}


def row(pr=7, stage=4, **kw):
    d = {"stage": stage, "stage_numbering": 2, "sub_state": "ready_to_merge", "pr": pr, "read_record": rec()}
    d.update(kw)
    return d


def cm(by, verdict="APPROVE", sha8=HEAD[:8], login=None, at=AT + 10, pr=7, line=None):
    """One issue comment: a READ line (or the whole line given) by login (default: the named reader)."""
    return {"user": {"login": login or by}, "created_at": at, "body": line or "READ %d %s %s (%s, test)" % (pr, sha8, verdict, by)}


def run_obj(name="engine", conclusion="success"):
    """A check run in the REAL layout (gh_facts_samples.REAL_CHECKS): no head_sha of its own."""
    return {"name": name, "status": "completed", "conclusion": conclusion, "started_at": "2026-12-01T09:59:00Z", "completed_at": "2026-12-01T10:00:00Z", "app": "github-actions"}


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
            r = copy.deepcopy(samples.REAL_PRGET)      # the real layout: detail.pr.head_sha; the author is the Built by line (built_by), as the tower gives it
            r["detail"]["pr"].update(head_sha=h, draft=False, state="open", built_by=["Built by: %s" % self.author] if self.author else [])
            return r
        if op == "issue.comments.list":
            if self.comments_reply is not None:
                return self.comments_reply
            cs = self.comments.get(target, [])
            r = copy.deepcopy(samples.REAL_COMMENTS)
            r["detail"].update(count=len(cs), last=cs)
            return r
        if op == "commit.checks":
            runs = self.checks.get(target, [run_obj()])
            r = copy.deepcopy(samples.REAL_CHECKS)
            r["detail"].update(sha=payload["sha"], check_runs=runs, check_total=len(runs) if isinstance(runs, list) else 0, statuses=[], status_total=0)
            return r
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
            "10": row(stage=5, sub_state=None),                 # merged
            "11": row(hold=False),                              # taken (falsy hold)
        }
        got, nc = qt.candidates(rows)
        self.assertEqual([t for t, _, _ in got], ["1", "11"])
        self.assertEqual(nc, [])

    def test_a_row_outside_the_rules_is_not_checked(self):
        got, nc = qt.candidates({"1": row(stage=4, sub_state="qa"), "2": row(stage=99)})
        self.assertEqual(got, [])
        self.assertEqual(len(nc), 2)
        self.assertTrue(all(x.startswith("NOT CHECKED: ") for x in nc))


class Reads(unittest.TestCase):
    def test_read_record_becomes_one_read_and_no_record_gives_none(self):
        self.assertEqual(qt.reads_of(row()), ([{"sha8": HEAD[:8], "head": HEAD, "verdict": "APPROVE", "reader": "reader-b", "id": "rr:%s:%d" % (HEAD[:8], AT), "ts": AT}], None))
        self.assertEqual(qt.reads_of({"stage": 4, "stage_numbering": 2}), ([], None))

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
        kw.setdefault("check_name", "engine")
        return qt.run(rows, fake, **kw), fake

    def test_done_not_ready_and_not_checked_are_three_different_lines(self):
        rows = {"1": row(pr=1), "2": row(pr=2, read_record=rec(verdict="CHANGES")), "3": row(pr=3)}
        fake = Fake(checks={3: "not a list"})
        rep, _ = self.go(rows, fake, live=True)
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
        rep, fake = self.go({"1": row()}, Fake(heads={7: NEW}), live=True)
        self.assertIn("not_ready stale (head moved)", rep["lines"][0])
        self.assertIn("the head is " + NEW[:8], rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_a_red_check_is_not_ready(self):
        rep, fake = self.go({"1": row()}, Fake(checks={7: [run_obj(conclusion="failure")]}), live=True)
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_the_check_name_is_passed_through(self):
        fake = Fake(checks={7: [run_obj(name="Tests passed")]})
        self.assertIn("not_ready", self.go({"1": row()}, fake)[0]["lines"][0])          # the helper go() passes engine; the tool itself has no default
        fake = Fake(checks={7: [run_obj(name="Tests passed")]})
        self.assertIn("would label", self.go({"1": row()}, fake, check_name="Tests passed")[0]["lines"][0])

    def test_the_repo_is_passed_to_every_op_in_place_of_code(self):
        rep, fake = self.go({"1": row()}, live=True, repo="some/repo")
        self.assertEqual({c[1] for c in fake.calls}, {"some/repo"})
        self.assertEqual({c[4] for c in fake.calls}, {"queue_tick"})
        self.assertEqual(fake.labels()[0][3], {"labels": ["queue"]})
        self.assertEqual(fake.labels()[0][5], "queue:7:" + HEAD[:8])

    def test_rerun_makes_no_second_label_call_and_a_new_head_is_a_new_key(self):
        rep, fake = self.go({"1": row()}, live=True)
        self.assertEqual((rep["labelled"], rep["keys"], len(fake.labels())), (1, {"queue:7:" + HEAD[:8]}, 1))
        rep2, fake2 = self.go({"1": row()}, live=True, done=rep["keys"])
        self.assertEqual((rep2["labelled"], fake2.calls, rep2["rc"]), (0, [], 0))
        self.assertIn("already labelled", rep2["lines"][0])
        new = {"1": row(read_record=rec(sha8=NEW[:8]))}
        rep3, fake3 = self.go(new, Fake(heads={7: NEW}), live=True, done=rep["keys"])
        self.assertEqual((rep3["labelled"], len(fake3.labels())), (1, 1))

    def test_dry_run_makes_no_label_call(self):
        rep, fake = self.go({"1": row()})
        self.assertEqual(fake.labels(), [])
        self.assertEqual({c[0] for c in fake.calls}, {"pr.get", "commit.checks", "issue.comments.list"})
        self.assertIn("would label", rep["lines"][0])
        self.assertEqual((rep["would"], rep["labelled"], rep["keys"]), (1, 0, set()))
        rep2, fake2 = self.go({"1": row()}, live="yes")      # only exactly True is live
        self.assertEqual(fake2.labels(), [])

    def test_a_failed_label_call_and_a_raising_client_are_not_checked_for_that_ticket_only(self):
        rep, fake = self.go({"1": row(pr=1), "2": row(pr=2)}, Fake(label_reply={"status": "failed"}), live=True)
        self.assertEqual((rep["not_checked"], rep["labelled"], rep["keys"]), (2, 0, set()))

        def boom(op, repo, target, *a, **k):
            if target == 1:
                raise RuntimeError("secret detail")
            return Fake()(op, repo, target, *a)
        rep = qt.run({"1": row(pr=1), "2": row(pr=2)}, boom, "engine", live=True)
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
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(by="owner-o"))}, fake, live=True)
        self.assertIn("not_ready the reader owner-o is the row owner", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake(comments={7: [cm("owner-o", at=AT + 50)]})      # an owner APPROVE in a comment never counts either
        rep, _ = self.go({"1": row(owner="Owner-O (lead)", read_record=rec(verdict="CHANGES"))}, fake, live=True)
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        self.assertEqual(len(self.go({"1": row(owner="owner-o")})[1].labels()), 0)
        rep, fake = self.go({"1": row(owner="owner-o")}, live=True)      # control: another reader labels
        self.assertEqual(len(fake.labels()), 1)

    def test_the_pr_author_is_excluded_as_a_reader(self):
        fake = Fake(comments={7: [cm("author-x", at=AT + 50)]})
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(verdict="CHANGES"))}, fake, live=True)      # a later APPROVE by the author does not beat the CHANGES
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake()
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(by="author-x"))}, fake, live=True, reader_rule="exact")
        self.assertIn("the reader author-x is the PR author", rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_the_newest_read_wins(self):
        fake = Fake(comments={7: [cm("reader-c", "CHANGES")]})      # a later CHANGES beats the earlier record APPROVE
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
        self.assertIn("not_ready READ CHANGES by reader-c", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake(comments={7: [cm("reader-b", "CHANGES", at=AT - 10)]})      # an older CHANGES by the record's own reader loses to the record APPROVE (AP2)
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
        self.assertEqual(len(fake.labels()), 1)
        fake = Fake(comments={7: [cm("reader-c", "CHANGES", at=AT + 5), cm("reader-d", "APPROVE", at=AT + 9)]})      # AP2: a comment APPROVE never re-opens a CHANGES (only a new read_record does)
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 0)

    def test_comment_user_as_plain_string_and_dict_both_block(self):
        """(a) the Dum-E shape: user is a plain string login."""
        for mk in (lambda c: dict(c, user=c["user"]["login"]), lambda c: c):
            line = "READ 7 %s RETRACTED (reader-b, test)" % HEAD[:8]
            for c in (cm("reader-c", "CHANGES"), cm("reader-b", line=line)):
                fake = Fake(comments={7: [mk(c)]})
                rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
                self.assertIn("not_ready", rep["lines"][0])
                self.assertEqual(fake.labels(), [])

    KEY = "comments.bifrost-2.0.648"
    T0 = 1000.0

    def reply4(self, shown=None, count=4, complete=True):
        reply = copy.deepcopy(samples.REAL_COMMENTS)
        reply["detail"].update(count=count, complete=complete, store=self.KEY, last=shown if shown is not None else [{"id": i} for i in range(3)])
        return reply

    def store(self, comments=None, **kw):
        cs = comments if comments is not None else [{"id": i, "user": "reader-e", "created_at": AT + i, "body": "fine"} for i in range(4)]
        d = {"comments": cs, "complete": True, "fetched_at": self.T0 + 5}
        d.update(kw)
        return d

    def tick4(self, doc, reply=None, **kw):
        calls = []

        def store_get(key):
            calls.append(key)
            if isinstance(doc, Exception):
                raise doc
            return doc
        fake = Fake(comments_reply=reply or self.reply4())
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True, store_get=store_get, clock=lambda: self.T0, **kw)
        return rep, fake, calls

    def test_four_comments_the_newest_changes_only_in_the_store_blocks_the_label(self):
        cs = self.store()["comments"]
        cs[3] = cm("reader-c", "CHANGES", at=AT + 50, login="reader-c")      # newest, not among the last 3 the reply names
        cs[3]["user"] = "reader-c"
        rep, fake, calls = self.tick4(self.store(cs))
        self.assertEqual(calls, [self.KEY])
        self.assertIn("not_ready", rep["lines"][0])
        self.assertEqual(fake.labels(), [])

    def test_four_comments_all_fine_and_a_good_store_labels_once(self):
        rep, fake, calls = self.tick4(self.store())
        self.assertEqual((calls, len(fake.labels()), rep["rc"]), ([self.KEY], 1, 0))
        self.assertIn("done", rep["lines"][0])

    def test_four_comments_a_bad_store_is_not_checked_no_label_exit_2(self):
        bad = {
            "incomplete": self.store(complete=False),
            "len != count": self.store(self.store()["comments"][:3]),
            "stale fetched_at": self.store(fetched_at=self.T0 - 0.5),
            "older fetched_at": self.store(fetched_at=self.T0 - 1),
            "no fetched_at": {k: v for k, v in self.store().items() if k != "fetched_at"},
            "missing": None,
            "not an object": [1],
            "raising": RuntimeError("x"),
        }
        for name, doc in bad.items():
            rep, fake, calls = self.tick4(doc)
            self.assertIn("not_checked issue.comments.list: 4 comments, 3 shown: full list not read: ", rep["lines"][0], name)
            self.assertEqual((fake.labels(), rep["rc"]), ([], 2), name)
        rep, fake, _ = self.tick4(self.store(), reply=self.reply4(complete=False))      # reply not complete: no store call
        self.assertIn("4 comments, 3 shown: full list not read: the reply is not complete", rep["lines"][0])
        rep, fake, calls = self.tick4(self.store(), reply=dict(self.reply4(), detail=dict(self.reply4()["detail"], store=None)))
        self.assertIn("names no store", rep["lines"][0])
        self.assertEqual(calls, [])

    SIGNERS = {
        "pm": lambda **k: cm("pm-p", "CHANGES", **k),
        "owner": lambda **k: cm("owner-o", "CHANGES", **k),
        "shared login": lambda **k: cm("owner-o", "CHANGES", login="insyncalan", **k),
        "[bot] name": lambda **k: cm("ci-helper[bot]", "CHANGES", **k),
        "no name": lambda **k: cm("x", "CHANGES", line="READ 7 %s CHANGES" % HEAD[:8], **k),
    }
    QUEUE = r"a newer CHANGES comment \(id %d\) after the record APPROVE"      # the queue's own block (the gate does not count the owner's or a shared login's read)
    WHY = {      # the expected wording per signer: no signer accepts another signer's wording
        "pm": r"READ CHANGES by pm-p on head aaaaaaaa%.0s",
        "owner": QUEUE,
        "shared login": QUEUE,
        "[bot] name": r"READ CHANGES by ci-helper\[bot\] on head aaaaaaaa%.0s",
        "no name": r"READ CHANGES by \(no name\) on head aaaaaaaa%.0s",
    }

    def test_any_newer_changes_comment_blocks_the_label_whoever_signs_it(self):
        """17:59 ruling: ANY CHANGES blocks (PM, owner, shared login, [bot] name, no name)."""
        for name, mk in self.SIGNERS.items():
            fake = Fake(comments={7: [dict(mk(at=AT + 10), id=41)]})
            rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
            self.assertRegex(rep["lines"][0], r"not_ready " + self.WHY[name] % 41, name)      # row 1892: the expected wording PER signer (the gate itself fails for a normal reader, a [bot] name and no name; the queue blocks the owner and the shared login)
            self.assertEqual(fake.labels(), [], name)
            fake = Fake(comments={7: [dict(mk(at=AT - 10), id=41)]})      # older than the record APPROVE, by another reader than the record's: blocks too (AP2)
            self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 0, name)
            fake = Fake(comments={7: [mk(at=AT + 10)]})      # dry run blocks too
            self.assertIn("not_ready", self.go({"1": row(owner="owner-o")}, fake)[0]["lines"][0], name)

    def test_a_newer_changes_comment_in_the_full_store_list_also_blocks(self):
        for name, mk in self.SIGNERS.items():
            cs = self.store()["comments"]
            c = mk(at=AT + 50)
            if isinstance(c["user"], dict):
                c["user"] = c["user"]["login"]
            c["id"] = 3
            cs[3] = c      # not among the last 3 the reply names
            rep, fake, calls = self.tick4(self.store(cs))
            self.assertEqual(calls, [self.KEY], name)
            self.assertRegex(rep["lines"][0], r"not_ready " + self.WHY[name] % 3, name)      # row 1892: the expected wording PER signer
            self.assertEqual(fake.labels(), [], name)

    def test_a_changes_that_names_another_head_does_not_block_and_the_same_head_does(self):
        """Round 7: a read counts only for the head it names (sha8 compared case-folded)."""
        for name, mk in self.SIGNERS.items():
            for sha, blocks in ((NEW[:8], False), (HEAD[:8].upper(), True), (HEAD[:8], True)):
                c = mk(at=AT + 10)
                c["body"] = c["body"].replace(HEAD[:8], sha)
                self.assertIn(sha, c["body"], name)
                fake = Fake(comments={7: [c]})
                rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
                self.assertEqual(len(fake.labels()), 0 if blocks else 1, (name, sha, rep["lines"][0]))
        cs = self.store()["comments"]      # a different head in the full store list: labels
        c = self.SIGNERS["owner"](at=AT + 50)
        c["user"], c["id"] = "owner-o", 3
        c["body"] = c["body"].replace(HEAD[:8], NEW[:8])
        cs[3] = c
        self.assertEqual(len(self.tick4(self.store(cs))[1].labels()), 1)
        c["body"] = c["body"].replace(NEW[:8], HEAD[:8].upper())      # uppercase sha8 of the same head in the store list: blocks
        self.assertEqual(len(self.tick4(self.store(cs))[1].labels()), 0)

    def test_a_changes_with_a_colon_or_a_7_12_40_hex_or_bold_head_blocks_the_label(self):
        """AP1: a CHANGES for this PR blocks in the colon, 7/12/40 hex and bold forms; the same forms naming ANOTHER head do not."""
        forms = ["READ 7 CHANGES: (Reader-A, no) text", "READ 7 CHANGES: text", "READ 7 {h} CHANGES (Reader-A, x)", "READ 7 {h} CHANGES: (Reader-A, x)", "READ 7 **{h}** CHANGES (Reader-A, x)"]
        for form in forms:
            for h in (HEAD[:7], HEAD[:8], HEAD[:12], HEAD):
                c = dict(cm("x", at=AT + 10), body=form.format(h=h))
                fake = Fake(comments={7: [c]})
                rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
                self.assertEqual(len(fake.labels()), 0, (form, h))
                if "{h}" not in form:
                    break
            if "{h}" in form:
                other = dict(cm("x", at=AT + 10), body=form.format(h=NEW[:12]))
                fake = Fake(comments={7: [other]})
                self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 1, form)
        c = dict(cm("x", at=AT + 10), body="READ 8 CHANGES: text")      # another PR
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, Fake(comments={7: [c]}), live=True)[1].labels()), 1)
        c = dict(cm("x", at=AT + 10), body="READ 7 %s APPROVE: fine" % HEAD[:12])      # a tolerant APPROVE never blocks and never approves
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, Fake(comments={7: [c]}), live=True)[1].labels()), 1)

    BOLD_FORMS = ["**READ 7 {h} CHANGES** (reader-b, x)", "**READ 7 {h} CHANGES (reader-b, x)**", "__READ 7 {h} CHANGES__ (reader-b, x)", "READ 7 {h} **CHANGES** (reader-b, x)"]

    def test_a_changes_line_in_bold_blocks_the_label(self):
        """AP1 (row 1931): a CHANGES line that starts in bold, or bolds the verb, blocks the label after an APPROVE record; a 7, 8 or 40 hex head."""
        for form in self.BOLD_FORMS:
            for h in (HEAD[:7], HEAD[:8], HEAD):
                c = dict(cm("x", at=AT + 10), body=form.format(h=h))
                fake = Fake(comments={7: [c]})
                self.go({"1": row(owner="owner-o")}, fake, live=True)
                self.assertEqual(len(fake.labels()), 0, (form, h))

    def test_a_bold_changes_for_another_head_or_pr_does_not_block(self):
        """AP2 (row 1931): the same bold forms naming another head or another PR give 1 label."""
        for form in self.BOLD_FORMS:
            for body in (form.format(h=NEW[:8]), form.format(h=NEW[:7]), form.format(h=NEW), form.format(h=HEAD[:8]).replace("READ 7", "READ 8")):
                c = dict(cm("x", at=AT + 10), body=body)
                fake = Fake(comments={7: [c]})
                self.go({"1": row(owner="owner-o")}, fake, live=True)
                self.assertEqual(len(fake.labels()), 1, body)

    def test_a_bold_approve_line_gives_no_label(self):
        """AP3 (row 1931): with no record, a bold APPROVE line is no read: 0 labels."""
        c = dict(cm("x", at=AT + 10), body="**READ 7 %s APPROVE** (reader-b, x)" % HEAD[:8])
        r = row(owner="owner-o")
        del r["read_record"]
        fake = Fake(comments={7: [c]})
        self.go({"1": r}, fake, live=True)
        self.assertEqual(len(fake.labels()), 0)

    def test_an_older_changes_by_another_reader_blocks_and_an_own_approve_clears_only_own(self):
        """AP2: an older CHANGES blocks unless its reader is the record's `by`; no readable reader = blocks."""
        old = lambda by, **k: dict(cm(by, "CHANGES", at=AT - 10, **k), id=5)
        for c, n in ((old("Reader-A"), 0), (old("reader-b"), 1), (old("READER-B"), 1), (old("x", line="READ 7 %s CHANGES" % HEAD[:8]), 0), (old("x", line="READ 7 CHANGES: no name"), 0)):
            fake = Fake(comments={7: [c]})
            self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), n, c["body"])
        fake = Fake(comments={7: [old("reader-b"), old("Reader-A")]})      # the own CHANGES is cleared, the other reader's still blocks
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 0)

    def test_a_name_after_changes_colon_is_not_a_reader_name(self):
        """Ruling 2: after 'CHANGES:' the text is a comment, never a reader name (reader None, so an older one blocks, AP2); the paren form of the record's reader is cleared; names compare by read_record.norm_name."""
        def labels(body):
            c = dict(cm("x", at=AT - 10), body=body, id=5)
            return len(self.go({"1": row(owner="owner-o")}, Fake(comments={7: [c]}), live=True)[1].labels())
        for body in ("READ 7 CHANGES: reader-b looks wrong", "READ 7 CHANGES: (reader-b, looks wrong)", "READ 7 %s CHANGES: (reader-b, x)" % HEAD[:8], "READ 7 **%s** CHANGES: (reader-b)" % HEAD[:12]):
            self.assertEqual(labels(body), 0, body)      # older, reader None: blocks
        self.assertEqual(labels("READ 7 %s CHANGES (Reader-B)" % HEAD[:8]), 1)      # the record's own reader: cleared
        for name in ("READER-B", "reader-b ", "Reader\u200b-B"):      # norm_name equates these with the record's `by`
            self.assertEqual(labels("READ 7 %s CHANGES (%s)" % (HEAD[:8], name)), 1, repr(name))
        self.assertEqual(labels("READ 7 %s CHANGES (reader-bb)" % HEAD[:8]), 0)
        fake = Fake(comments={7: [dict(cm("x", at=AT - 10), body="READ 7 %s CHANGES (Reader-B)" % HEAD[:8], id=5)]})
        r = row(owner="owner-o")
        r["read_record"] = rec(by=" READER-B ", commenter="reader-b")      # the record's `by` is normalised too
        self.assertEqual(len(self.go({"1": r}, fake, live=True)[1].labels()), 1)

    def test_a_space_before_the_colon_is_still_the_colon_form(self):
        """'CHANGES :' (spaces or a tab before the colon) is the colon form: reader None, an older one blocks even when the text after the colon looks like the record's own reader; the proper paren form of that reader still clears."""
        def labels(body):
            c = dict(cm("x", at=AT - 10), body=body, id=5)
            return len(self.go({"1": row(owner="owner-o")}, Fake(comments={7: [c]}), live=True)[1].labels())
        for body in ("READ 7 CHANGES : (reader-b, x)", "READ 7 %s CHANGES : (reader-b, x)" % HEAD[:8], "READ 7 CHANGES\t: (reader-b, x)", "READ 7 %s CHANGES \t : (reader-b, x)" % HEAD[:8], "READ 7 CHANGES : x"):
            self.assertEqual(labels(body), 0, repr(body))
        self.assertEqual(labels("READ 7 %s CHANGES (Reader-B)" % HEAD[:8]), 1)

    def test_a_changes_naming_no_head_blocks_when_newer_than_the_approve(self):
        """Round 8 (Jarvis 18:14): 'READ <PR> CHANGES text' (no sha8) blocks when newer than the approve; an older one blocks too unless it is by the record's own reader (row 1894 AP2); another PR does not; an APPROVE without a head never counts."""
        nohead = lambda mk, **k: dict(mk(**k), body="READ 7 CHANGES not the right fix")
        for name, mk in self.SIGNERS.items():
            fake = Fake(comments={7: [nohead(mk, at=AT + 10)]})
            rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
            self.assertEqual(len(fake.labels()), 0, name)
            self.assertRegex(rep["lines"][0], r"not_ready", name)
            fake = Fake(comments={7: [nohead(mk, at=AT - 10)]})      # older, another reader than the record's: blocks (AP2)
            self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 0, name)
            c = nohead(mk, at=AT + 10)
            c["body"] = "READ 8 CHANGES text"      # another PR
            self.assertEqual(len(self.go({"1": row(owner="owner-o")}, Fake(comments={7: [c]}), live=True)[1].labels()), 1, name)
            cs = self.store()["comments"]      # the full store list
            c = nohead(mk, at=AT + 50)
            c["user"], c["id"] = (c["user"]["login"] if isinstance(c["user"], dict) else c["user"]), 3
            cs[3] = c
            self.assertEqual(len(self.tick4(self.store(cs))[1].labels()), 0, name)
        fake = Fake(comments={7: [dict(self.SIGNERS["owner"](at=AT + 10), body="READ 7 APPROVE fine")]})
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 1)
        rep, _ = self.go({"1": row(owner="owner-o")}, Fake(comments={7: [dict(self.SIGNERS["owner"](at=AT + 10), body="READ 7 CHANGES")]}), live=True)
        self.assertIn("a newer CHANGES comment (id None) after the record APPROVE", rep["lines"][0])      # bare verb, no text, no id on the comment

    def test_fetched_at_in_the_request_second_passes_and_one_second_earlier_is_refused(self):
        calls = []
        for v, n in ((1000, 1), ("1000", 1), (999, 0), ("999", 0)):
            fake = Fake(comments_reply=self.reply4())
            rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True, store_get=lambda k, v=v: self.store(fetched_at=v), clock=lambda: 1000.7)
            self.assertEqual(len(fake.labels()), n, v)
            if not n:
                self.assertIn("the store is older than the request (fetched_at %s)" % v, rep["lines"][0])

    def test_fetched_at_as_iso_text_is_read(self):
        import datetime as _d
        iso = _d.datetime.fromtimestamp(self.T0 + 5, _d.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.assertEqual(len(self.tick4(self.store(fetched_at=iso))[1].labels()), 1)
        self.assertEqual(len(self.tick4(self.store(fetched_at="garbage"))[1].labels()), 0)

    def test_three_or_fewer_comments_make_no_store_call(self):
        calls = []
        fake = Fake(comments={7: [cm("reader-c", "CHANGES", at=AT - 10)] * 3})
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True, store_get=lambda k: calls.append(k))
        self.assertEqual(calls, [])
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, Fake(), live=True, store_get=lambda k: calls.append(k))[1].labels()), 1)
        self.assertEqual(calls, [])

    def test_a_complete_false_reply_with_count_equal_shown_is_still_not_checked(self):
        cs = [dict(cm("reader-c", "CHANGES", at=AT - 10), user="reader-c")] * 3
        reply = copy.deepcopy(samples.REAL_COMMENTS)
        reply["detail"].update(count=3, last=cs, complete=False)
        rep, _ = self.go({"1": row(owner="owner-o")}, Fake(comments_reply=reply), live=True)
        self.assertIn("3 comments, 3 shown (complete False)", rep["lines"][0])

    def test_the_default_store_reader_with_no_reader_is_not_checked(self):
        with mock.patch.object(qt, "_is_exe", lambda p: False), mock.patch.object(qt.subprocess, "run", side_effect=AssertionError("no process")):
            rep, _ = self.go({"1": row(owner="owner-o")}, Fake(comments_reply=self.reply4()), live=True, clock=lambda: self.T0)
        self.assertIn("full list not read: the store read failed (RuntimeError)", rep["lines"][0])
        self.assertEqual(rep["rc"], 2)

    def test_fetched_at_as_epoch_seconds_string_is_read(self):
        before, after = str(int(self.T0 - 1)), str(int(self.T0 + 5))
        self.assertEqual(len(self.tick4(self.store(fetched_at=after))[1].labels()), 1)
        self.assertEqual(len(self.tick4(self.store(fetched_at=after + ".5"))[1].labels()), 1)
        self.assertEqual(len(self.tick4(self.store(fetched_at=before))[1].labels()), 0)
        self.assertEqual(qt._epoch("1796133505"), 1796133505.0)
        self.assertEqual(qt._epoch(" 1796133505.25 "), 1796133505.25)
        for bad in (True, "", "  ", "12abc", "1.2.3", "-5", None, [], "garbage"):
            self.assertIsNone(qt._epoch(bad), repr(bad))

    def test_store_python_order_and_failures(self):
        home = os.path.expanduser("~")
        a, b = home + "/wo/venv/bin/python", home + "/wo-venv/bin/python"
        self.assertEqual(qt._store_python(lambda p: True, {"QUEUE_TICK_STORE_PYTHON": "/x/py"}), "/x/py")
        self.assertEqual(qt._store_python(lambda p: p != "/x/py", {"QUEUE_TICK_STORE_PYTHON": "/x/py"}), a)
        self.assertEqual(qt._store_python(lambda p: True, {}), a)
        self.assertEqual(qt._store_python(lambda p: p == b, {}), b)
        with self.assertRaisesRegex(RuntimeError, "no store reader python"):
            qt._store_python(lambda p: False, {"QUEUE_TICK_STORE_PYTHON": "/x/py"})

    def test_default_store_get_runs_the_chosen_interpreter(self):
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)
            return types.SimpleNamespace(returncode=self.rc, stdout=self.out)
        home = os.path.expanduser("~")
        self.rc, self.out = 0, '{"a": 1}'
        self.assertEqual(qt.default_store_get("k.1", runner, lambda p: True, {"QUEUE_TICK_STORE_PYTHON": "/x/py"}), {"a": 1})
        self.assertEqual(calls[0], ["/x/py", home + "/wo/dume_store.py", "get", "k.1"])
        qt.default_store_get("k.1", runner, lambda p: p.endswith("wo-venv/bin/python"), {})
        self.assertEqual(calls[1][0], home + "/wo-venv/bin/python")
        n = len(calls)
        with self.assertRaisesRegex(RuntimeError, "no store reader python"):
            qt.default_store_get("k.1", runner, lambda p: False, {})
        self.assertEqual(len(calls), n)
        self.rc = 3
        with self.assertRaisesRegex(RuntimeError, "exit 3"):
            qt.default_store_get("k.1", runner, lambda p: True, {})
        self.rc, self.out = 0, "not json"
        with self.assertRaises(ValueError):
            qt.default_store_get("k.1", runner, lambda p: True, {})

    def test_a_comment_approve_never_labels_without_a_read_record(self):
        """(c) AP2: the APPROVE comes from the read_record only."""
        r = row(owner="owner-o")
        r.pop("read_record")
        fake = Fake(comments={7: [cm("reader-d", "APPROVE")]})
        rep, _ = self.go({"1": r}, fake, live=True)
        self.assertIn("not_ready no read_record", rep["lines"][0])
        self.assertEqual((fake.calls, fake.labels()), ([], []))
        fake = Fake(comments={7: [cm("reader-d", "APPROVE", at=AT + 50)]})      # a newer comment APPROVE does not replace a record CHANGES
        rep, _ = self.go({"1": row(owner="owner-o", read_record=rec(verdict="CHANGES"))}, fake, live=True)
        self.assertEqual(fake.labels(), [])

    def test_a_retracted_read_does_not_label(self):
        line = "READ 7 %s RETRACTED (reader-b, test)" % HEAD[:8]
        fake = Fake(comments={7: [cm("reader-b", line=line)]})
        rep, _ = self.go({"1": row(owner="owner-o")}, fake, live=True)
        self.assertIn("retracted", rep["lines"][0])
        self.assertEqual(fake.labels(), [])
        fake = Fake(comments={7: [cm("reader-z", line=line)]})      # a stranger cannot retract another reader's read
        self.assertEqual(len(self.go({"1": row(owner="owner-o")}, fake, live=True)[1].labels()), 1)

    def test_a_head_that_moves_before_the_label_gets_no_label(self):
        fake = Fake(heads={7: [HEAD, NEW]})
        rep, _ = self.go({"1": row()}, fake, live=True)
        self.assertIn("not_ready head moved %s -> %s" % (HEAD[:8], NEW[:8]), rep["lines"][0])
        self.assertEqual((fake.labels(), rep["labelled"], rep["keys"], rep["rc"]), ([], 0, set(), 0))
        self.assertEqual([c[0] for c in fake.calls][-1], "pr.get")      # the re-read is the last call before the (absent) label
        fake = Fake()
        rep, _ = self.go({"1": row()}, fake, live=True)
        ops = [c[0] for c in fake.calls]
        self.assertEqual(ops[-2:], ["pr.get", "issue.label.add"])      # same head: re-read, then label
        fake = Fake(heads={7: [HEAD, NEW]})
        self.assertIn("would label", self.go({"1": row()}, fake)[0]["lines"][0])      # dry never re-reads and never labels

    def test_comments_not_read_is_not_checked_and_never_labels(self):
        for reply in ({"status": "failed"}, {"status": "done", "detail": {"count": 3, "complete": True, "last": []}}):
            fake = Fake(comments_reply=reply)
            rep, _ = self.go({"1": row()}, fake, live=True)
            self.assertIn("not_checked issue.comments.list", rep["lines"][0])
            self.assertEqual((fake.labels(), rep["rc"]), ([], 2))

    def test_no_kv_write_and_no_ledger_write(self):
        k = kvfake_merge.kvl({"1": row()})
        before = dict(k.bucket.d)
        rows = k.rows()
        rep = qt.run(rows, Fake(), "engine", live=True)
        self.assertEqual(rep["labelled"], 1)
        self.assertEqual((k.bucket.updates, k.bucket.d), ([], before))
        src = open(qt.__file__).read()
        for word in ("ledger.submit", "guard.write", ".update(", ".put("):
            self.assertNotIn(word, src)


class DedupFake(Fake):
    """Dum-E dedup by key: the first result of a key is served again for the same key (JetStream Nats-Msg-Id; an existing result is never overwritten)."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.seen = {}

    def __call__(self, op, repo, target, payload, requester, key, *a, **k):
        if key in self.seen:
            self.calls.append(("DEDUPED", op, key))
            return self.seen[key]
        r = self.seen[key] = super().__call__(op, repo, target, payload, requester, key, *a, **k)
        return r


class Keys(unittest.TestCase):
    def test_two_runs_use_no_common_read_key_and_a_dedup_never_serves_the_old_head(self):
        fake = DedupFake(heads={7: HEAD})
        rep1 = qt.run({"1": row()}, fake, "engine", live=True)
        self.assertEqual(rep1["labelled"], 1)
        fake.heads[7] = NEW      # a head pushed after the first run
        rep2 = qt.run({"1": row(read_record=rec(sha8=NEW[:8]))}, fake, "engine", live=True)
        self.assertEqual((rep2["labelled"], rep2["keys"]), (1, {"queue:7:" + NEW[:8]}))
        self.assertNotIn("DEDUPED", [c[0] for c in fake.calls])
        keys = [c[5] for c in fake.calls if c[0] != "DEDUPED"]
        self.assertEqual(len(keys), len(set(keys)))

    def test_every_read_key_has_the_run_nonce_and_the_head_keys_have_the_head8(self):
        fake = Fake()
        qt.run({"1": row()}, fake, "engine", live=True, nonce="N1")
        by_op = {}
        for c in fake.calls:
            by_op.setdefault(c[0], []).append(c[5])
        self.assertEqual(by_op["pr.get"], ["queue-read:7:N1", "queue-reread:7:%s:N1" % HEAD[:8]])
        self.assertEqual(by_op["commit.checks"], ["queue-checks:7:%s:N1" % HEAD[:8]])
        self.assertEqual(by_op["issue.comments.list"], ["queue-comments:7:%s:N1" % HEAD[:8]])
        self.assertEqual(by_op["issue.label.add"], ["queue:7:" + HEAD[:8]])
        fake2 = Fake()
        qt.run({"1": row()}, fake2, "engine", live=True, nonce="N2")
        k1, k2 = {c[5] for c in fake.calls if c[0] != "issue.label.add"}, {c[5] for c in fake2.calls if c[0] != "issue.label.add"}
        self.assertEqual(k1 & k2, set())

    def test_the_default_nonce_differs_between_runs(self):
        a, b = Fake(), Fake()
        qt.run({"1": row()}, a, "engine")
        qt.run({"1": row()}, b, "engine")
        self.assertEqual({c[5] for c in a.calls} & {c[5] for c in b.calls}, set())

    def test_a_cached_first_read_with_a_reused_nonce_is_the_hazard_the_nonce_prevents(self):
        fake = DedupFake(heads={7: HEAD})
        qt.run({"1": row()}, fake, "engine", nonce="same")
        fake.heads[7] = NEW
        rep = qt.run({"1": row()}, fake, "engine", live=True, nonce="same")      # same nonce: the old head is served from the cache (proof the key is what matters)
        self.assertIn("DEDUPED", [c[0] for c in fake.calls])      # the first read came from the cache (old head) ...
        self.assertEqual((rep["labelled"], fake.labels()), (0, []))      # ... and the fresh re-read (its own key) caught the new head: no label
        self.assertIn("head moved %s -> %s" % (HEAD[:8], NEW[:8]), rep["lines"][0])

    def test_the_label_is_for_the_head_of_the_fresh_reread_and_a_new_head_is_a_new_label_key(self):
        fake = Fake(heads={7: [HEAD, HEAD]})
        qt.run({"1": row()}, fake, "engine", live=True)
        self.assertEqual(fake.labels()[0][5], "queue:7:" + HEAD[:8])
        fake = Fake(heads={7: [NEW, NEW]})
        qt.run({"1": row(read_record=rec(sha8=NEW[:8]))}, fake, "engine", live=True)
        self.assertEqual(fake.labels()[0][5], "queue:7:" + NEW[:8])
        fake = Fake(heads={7: [HEAD, NEW]})      # pushed after the read: no label, no key
        qt.run({"1": row()}, fake, "engine", live=True)
        self.assertEqual(fake.labels(), [])


class RealShapes(unittest.TestCase):
    """The replies are copies of the real layout in gh_facts_samples (pr get, commit checks, comments list); anything else is NOT CHECKED."""
    def test_the_fixtures_are_the_real_layout(self):
        f = Fake()
        pr = f("pr.get", "r", 7, {}, "t", "k1")
        self.assertEqual(set(pr["detail"]), set(samples.REAL_PRGET["detail"]))
        self.assertEqual(set(pr["detail"]["pr"]) - {"built_by"}, set(samples.REAL_PRGET["detail"]["pr"]))
        ck = f("commit.checks", "r", 7, {"sha": HEAD}, "t", "k2")
        self.assertEqual(set(ck["detail"]), set(samples.REAL_CHECKS["detail"]))
        self.assertNotIn("head_sha", ck["detail"]["check_runs"][0])
        self.assertEqual(set(f("issue.comments.list", "r", 7, {}, "t", "k3")["detail"]), set(samples.REAL_COMMENTS["detail"]))

    def test_an_open_pr_with_a_green_check_and_one_approve_reaches_would_label_and_done(self):
        rep = qt.run({"1": row()}, Fake(), "engine")
        self.assertIn("would label READ APPROVE by read_record of reader-b on head aaaaaaaa", rep["lines"][0])
        self.assertEqual((rep["would"], rep["rc"]), (1, 0))
        fake = Fake()
        rep = qt.run({"1": row()}, fake, "engine", live=True)
        self.assertTrue(rep["lines"][0].startswith("queue 1 pr 7 done "))
        self.assertEqual((rep["labelled"], len(fake.labels())), (1, 1))

    def test_a_real_sample_that_is_a_draft_with_an_unfinished_check_is_not_ready(self):
        class Raw(Fake):
            def __call__(self, op, repo, target, payload, requester, key, *a, **k):
                self.calls.append((op, repo, target, payload, requester, key))
                if op == "pr.get":
                    r = copy.deepcopy(samples.REAL_PRGET)      # untouched: draft True, other head, no built_by
                    return r
                return self.label_reply
        fake = Raw()
        rep = qt.run({"1": row()}, fake, "engine", live=True)
        self.assertEqual((rep["labelled"], fake.labels()), (0, []))
        self.assertIn("not_ready PR is a draft or not open", rep["lines"][0])

    def test_unknown_reply_shapes_are_not_checked_and_never_label(self):
        def pr_with(**kw):
            r = Fake().__call__("pr.get", "r", 7, {}, "t", "k")
            r["detail"]["pr"].update(kw)
            return r
        old_pr = {"status": "done", "detail": {"head": {"sha": HEAD}, "draft": False, "state": "open", "user": {"login": "author-x"}}}      # an invented layout
        bad_pr = (old_pr, {"status": "done", "detail": {"pr": {"state": "open", "draft": False}}}, pr_with(built_by=[]), pr_with(draft=None), pr_with(state=None), {"status": "failed"}, None)
        for reply in bad_pr:
            class F(Fake):
                def __call__(self, op, *a, **k):
                    return reply if op == "pr.get" else super().__call__(op, *a, **k)
            fake = F()
            rep = qt.run({"1": row()}, fake, "engine", live=True)
            self.assertEqual(fake.labels(), [], reply)
            self.assertEqual((rep["labelled"], rep["would"]), (0, 0), reply)
            self.assertTrue(" not_checked " in rep["lines"][0] or " not_ready " in rep["lines"][0], reply)
        for reply in (old_pr,):
            fake = type("F", (Fake,), {"__call__": lambda self, op, *a, **k: reply if op == "pr.get" else Fake.__call__(self, op, *a, **k)})()
            self.assertEqual(qt.run({"1": row()}, fake, "engine", live=True)["rc"], 2)

    def test_unknown_checks_shapes_are_not_checked_and_never_label(self):
        good = Fake()("commit.checks", "r", 7, {"sha": HEAD}, "t", "k")
        def mod(**kw):
            r = copy.deepcopy(good)
            r["detail"].update(kw)
            return r
        run_ok = run_obj()
        bare = {"status": "done", "detail": [dict(run_ok, head_sha=HEAD)]}      # a list with a head_sha per run: the invented layout
        legacy = {"status": "done", "detail": {"check_runs": [dict(run_ok, head_sha=HEAD)]}}      # no sha, no flags
        for reply in (bare, legacy, mod(complete=False), mod(statuses_complete=None), mod(check_total=2), mod(sha=NEW), mod(sha=None), mod(check_runs="x"), mod(next_page=2), {"status": "failed"}, None):
            class F(Fake):
                def __call__(self, op, *a, **k):
                    return reply if op == "commit.checks" else super().__call__(op, *a, **k)
            fake = F()
            rep = qt.run({"1": row()}, fake, "engine", live=True)
            self.assertEqual((fake.labels(), rep["labelled"], rep["rc"]), ([], 0, 2), reply)
            self.assertIn("not_checked commit.checks", rep["lines"][0], reply)

    def test_unknown_comments_shapes_are_not_checked_and_never_label(self):
        c = cm("reader-c", "CHANGES", at=AT - 10)
        for reply in ([c], {"status": "done", "detail": [c]}, {"status": "done", "detail": {"comments": [c]}}, {"status": "done", "detail": {"count": 1, "complete": True, "last": "x"}},
                      {"status": "done", "detail": {"count": 1, "complete": False, "last": [c]}}, {"status": "done", "detail": {"count": 2, "complete": True, "last": [c]}}):
            fake = Fake(comments_reply=reply)
            rep = qt.run({"1": row(owner="owner-o")}, fake, "engine", live=True)
            self.assertEqual((fake.labels(), rep["rc"]), ([], 2), reply)
            self.assertIn("not_checked issue.comments.list", rep["lines"][0])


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

    def test_send_twice_labels_once_and_dry_writes_no_file(self):
        fake = Fake()
        rc, out, _ = self.main(["--kv", "--check-name", "engine", "--state", self.d], {"1": row()}, fake)
        self.assertEqual((rc, fake.labels(), list(Path(self.d).iterdir())), (0, [], []))
        rc, out, _ = self.main(["--kv", "--check-name", "engine", "--state", self.d, "--send"], {"1": row()}, fake)
        self.assertEqual((rc, len(fake.labels())), (0, 1))
        self.assertEqual(json.loads((Path(self.d) / "queue-done.json").read_text()), ["queue:7:" + HEAD[:8]])
        rc, out, _ = self.main(["--kv", "--check-name", "engine", "--state", self.d, "--send"], {"1": row()}, fake)
        self.assertEqual((rc, len(fake.labels())), (0, 1))
        self.assertIn("labelled=0", out)

    def test_flags_and_refusals(self):
        self.assertEqual(self.main(["--send", "--kv", "--check-name", "engine"], {}, Fake())[0], 2)                 # --send needs --state
        self.assertEqual(self.main([], {}, Fake())[0], 2)                                  # --kv is required
        (Path(self.d) / "queue-done.json").write_text("{not json")
        rc, _, err = self.main(["--kv", "--check-name", "engine", "--state", self.d], {"1": row()}, Fake())
        self.assertEqual(rc, 2)
        self.assertIn("NOT CHECKED", err)

    def test_the_check_name_is_required_and_apply_is_gone(self):
        fake = Fake()
        for argv in (["--kv"], ["--kv", "--state", self.d, "--send"], ["--kv", "--check-name", "engine", "--apply"], ["--kv", "--check-name", "engine", "--state", self.d, "--apply"]):
            rc, out, err = self.main(argv, {"1": row()}, fake)
            self.assertEqual((rc, out, fake.calls), (2, "", []), argv)
        self.assertFalse(hasattr(qt, "DEFAULT_CHECK"))
        self.assertIn("--check-name", err)
        self.assertNotIn("--apply", qt.__doc__)
        self.assertIn("--send", qt.__doc__)

    def test_the_check_name_flag(self):
        fake = Fake(checks={7: [run_obj(name="Tests passed")]})
        rc, out, _ = self.main(["--kv", "--check-name", "Tests passed"], {"1": row()}, fake)
        self.assertIn("would label", out)


if __name__ == "__main__":
    unittest.main()
