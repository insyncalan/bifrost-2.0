"""G11 R6 part A: the READ half. Facts files of tools/gh_facts_collect.py -> read_record entries (engine/bifrost/read_tick.py) -> the existing writer; read_record -> the QA `reads` list. A fake bucket only (kvfake_merge); no network, no GitHub client."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
from bifrost import kv_ledger, qa_reads, read_record, read_tick  # noqa: E402
import kvfake_merge  # noqa: E402
import read_tick as cli  # noqa: E402

HEAD = "a" * 40
H8 = "a" * 8
T0 = "2020-01-01T00:00:00Z"
T1 = "2020-01-01T00:10:00Z"


def row(**kw):
    return dict(dict(stage=4, stage_numbering=2, pr=12, owner="Owner-x", gh_state=dict(head_sha=HEAD)), **kw)


def comment(cid=1, login="Reader", body="READ 12 %s APPROVE (Reader, looked)" % H8, at=T0, **kw):
    return dict({"id": cid, "user": {"login": login}, "body": body, "created_at": at}, **kw)


def facts(ticket="7", reads=None, **kw):
    f = {"ticket": ticket, "pr": 12, "head_sha": HEAD, "head8": H8, "read_at": T1, "pr_author": "Builder",
         "reads": [comment()] if reads is None else reads, "not_checked": [], "not_checked_why": {}}
    f.update(kw)
    return f


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def kvl(self, rows):
        k = kvfake_merge.kvl(rows)
        self.addCleanup(k.loop.close)
        return k

    def file(self, obj, name="7-aaaaaaaa.json"):
        p = os.path.join(self.tmp.name, name)
        Path(p).write_text(obj if isinstance(obj, str) else json.dumps(obj))
        return p


class Reads(Base):
    def test_comments_of_a_facts_file_become_read_record_entries(self):
        e, notes = read_tick.entries_of("7", facts(reads=[comment(2, at=T1), comment(1, at=T0)]))
        self.assertEqual(notes, [])
        self.assertEqual([x["comment"]["id"] for x in e], [1, 2])      # oldest first
        self.assertEqual(e[0], {"ticket": "7", "pr": 12, "pr_author": "Builder",
                                "comment": {"id": 1, "user": {"login": "Reader"}, "body": comment()["body"], "created_at": T0}})
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": facts()})], apply=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("7")["read_record"], {"sha8": H8, "head": HEAD, "verdict": "APPROVE", "by": "Reader", "commenter": "Reader", "at": 1577836800})

    def test_the_commenter_is_the_comment_login_never_a_caller_field(self):
        c = comment(login="Poster", commenter="Reader", at_by="Reader")      # extra fields beside the comment are dropped
        e, _ = read_tick.entries_of("7", facts(reads=[c]))
        self.assertNotIn("commenter", e[0])
        self.assertNotIn("commenter", e[0]["comment"])
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": facts(reads=[c])})], apply=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("7")["read_record"]["commenter"], "Poster")      # stored as posted; the gate compares it with `by`
        self.assertEqual(k.bucket.row("7")["read_record"]["by"], "Reader")

    def test_author_repost_and_wrong_pr_comments_are_refused(self):
        for body, why in (("READ 12 %s APPROVE (Builder, mine)" % H8, "PR's author"),
                          ("READ 12 %s APPROVE (Owner-x, mine)" % H8, "row's owner"),
                          ("READ 12 %s APPROVE (repost, copy)" % H8, "repost"),
                          ("READ 99 %s APPROVE (Reader, x)" % H8, "PR is 12")):
            k = self.kvl({"7": row()})
            out, rc = cli.run(k, [self.file({"7": facts(reads=[comment(body=body)])})], apply=True)
            self.assertEqual(rc, 1, (body, out))
            self.assertTrue(any("REFUSED" in x and why.split()[0] in x for x in out), (body, out))
            self.assertEqual(k.bucket.updates, [])

    def test_a_read_on_another_head_is_skipped_and_a_non_read_comment_is_ignored(self):
        e, notes = read_tick.entries_of("7", facts(reads=[comment(1, body="READ 12 bbbbbbbb APPROVE (Reader, x)"), comment(2, body="looks fine")]))
        self.assertEqual(e, [])
        self.assertEqual(notes, ["7: skipped: 1 READ comment(s) on another head"])

    def test_a_bad_comment_object_is_not_checked_by_the_writer(self):
        k = self.kvl({"7": row()})
        c = comment()
        c["user"] = None
        out, rc = cli.run(k, [self.file({"7": facts(reads=[c])})], apply=True)
        self.assertEqual(rc, 2, out)
        self.assertEqual(k.bucket.updates, [])


class Commenter(Base):
    """Ruling 17:53: the shared account posts every comment, so the commenter login proves nothing; only the NAMED reader is checked."""
    OLD = {"sha8": H8, "verdict": "CHANGES", "by": "Other", "commenter": "Other", "at": 1577836000}

    def run_one(self, c, rows=None, **fkw):
        k = self.kvl({"7": rows or row(read_record=dict(self.OLD))})
        out, rc = cli.run(k, [self.file({"7": facts(reads=[c], **fkw)})], apply=True)
        return k, out, rc

    def line(self, who):
        return "READ 12 %s APPROVE (%s, x)" % (H8, who)

    def assert_refused(self, c, why="REFUSED", rows=None, **fkw):
        k, out, rc = self.run_one(c, rows, **fkw)
        self.assertEqual(rc, 1, (c, out))
        self.assertTrue(any(why in x for x in out), out)
        self.assertEqual(k.bucket.updates, [])
        self.assertEqual(k.bucket.row("7")["read_record"], self.OLD)      # the real CHANGES stays

    def assert_writes(self, c, commenter, **fkw):
        k, out, rc = self.run_one(c, **fkw)
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("7")["read_record"]["commenter"], commenter)
        self.assertEqual(k.bucket.row("7")["read_record"]["verdict"], "APPROVE")

    def test_a_pr_author_owner_or_relay_login_as_commenter_now_writes(self):
        for lg in ("Builder", "builder-gh", "Owner-x", "dume", "DUME", "insyncalan"):
            self.assert_writes(comment(login=lg, at=T1), lg)      # the named reader (Reader) differs: only the name is checked

    def test_a_named_reader_that_is_the_pr_author_is_refused_and_keeps_changes(self):
        for who in ("Builder", "BUILDER", "\uff22\uff55\uff49\uff4c\uff44\uff45\uff52", "Build\u200ber"):
            self.assert_refused(comment(login="insyncalan", body=self.line(who), at=T1), "the PR's author")
        self.assert_refused(comment(login="Third", body=self.line("Builder"), at=T1), "the PR's author", pr_author="Builder (Sonnet)")

    def test_a_named_reader_that_is_the_row_owner_is_refused(self):
        for who in ("Owner-x", "OWNER-X"):
            self.assert_refused(comment(login="insyncalan", body=self.line(who), at=T1), "the row's owner")

    def test_an_owner_text_naming_several_people_refuses_each_of_them(self):
        for owner in ("Owner-x, Other", "Owner-x and Other", "Other; Owner-x (PM)", "Owner-x\uff0cOther", "Owner-x AND Other"):
            for who in ("Other", "Owner-x"):
                self.assert_refused(comment(login="Third", body=self.line(who), at=T1), "row's owner", rows=row(owner=owner, read_record=dict(self.OLD)))

    def test_an_author_text_naming_several_people_refuses_each_of_them(self):
        for author in ("Builder and Helper", "Builder, Helper", "Helper\uff0cBuilder (x)"):
            for who in ("Helper", "Builder"):
                self.assert_refused(comment(login="Third", body=self.line(who), at=T1), "PR's author", pr_author=author)

    def test_a_reader_not_in_the_owner_or_author_list_still_writes(self):
        k, out, rc = self.run_one(comment(login="Third", at=T1), row(owner="Owner-x, Other", read_record=dict(self.OLD)), pr_author="Builder and Helper")
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("7")["read_record"]["verdict"], "APPROVE")

    def test_an_unreadable_owner_list_is_still_not_checked(self):
        k, out, rc = self.run_one(comment(login="Third", at=T1), row(owner=" , and ;", read_record=dict(self.OLD)))
        self.assertEqual(rc, 2, out)
        self.assertEqual(k.bucket.updates, [])

    def test_a_relay_login_as_the_named_reader_is_refused(self):
        for who in ("dume", "DUME", "insyncalan", "InSyncAlan", "\uff49\uff4e\uff53\uff59\uff4e\uff43\uff41\uff4c\uff41\uff4e"):
            self.assert_refused(comment(login="Third", body=self.line(who), at=T1), "relay/bot")

    def test_one_refused_comment_does_not_stop_the_rest(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": facts(reads=[comment(1, login="insyncalan", body=self.line("Builder")), comment(2, login="insyncalan")])})], apply=True)
        self.assertEqual(rc, 1, out)
        self.assertEqual(k.bucket.row("7")["read_record"]["by"], "Reader")
        self.assertEqual(k.bucket.row("7")["read_record"]["commenter"], "insyncalan")
        self.assertEqual(len(k.bucket.updates), 1)

    def test_a_shared_account_commenter_naming_a_normal_reader_writes(self):
        self.assert_writes(comment(login="insyncalan", at=T1), "insyncalan")
        k, out, rc = self.run_one(comment(login="insyncalan", at=T1), **{})
        self.assertEqual(k.bucket.row("7")["read_record"]["by"], "Reader")      # read_record_patch takes commenter != reader

    def test_a_facts_file_without_pr_login_works(self):
        f = facts(reads=[comment(login="insyncalan")])
        self.assertNotIn("pr_login", f)
        e, notes = read_tick.entries_of("7", f, owner="Owner-x")
        self.assertEqual((len(e), notes), (1, []))

    def test_an_unreadable_author_or_owner_is_not_checked_and_writes_nothing(self):
        for fkw, r in (({"pr_author": "not checked"}, None), ({"pr_author": None}, None), ({}, row(owner=None, read_record=dict(self.OLD))), ({}, row(owner="not checked", read_record=dict(self.OLD)))):
            k, out, rc = self.run_one(comment(login="insyncalan", at=T1), r, **fkw)
            self.assertEqual(rc, 2, (fkw, out))
            self.assertTrue(any("NOT CHECKED" in x for x in out), out)
            self.assertEqual(k.bucket.updates, [])
            self.assertEqual(k.bucket.row("7")["read_record"], self.OLD)

    def test_entries_of_without_owner_does_not_compare_the_owner(self):
        e, notes = read_tick.entries_of("7", facts(reads=[comment(body=self.line("Owner-x"))]))
        self.assertEqual((len(e), notes), (1, []))
        e, notes = read_tick.entries_of("7", facts(reads=[comment(body=self.line("Owner-x"))]), owner="Owner-x")
        self.assertEqual(e, [])
        self.assertIn("REFUSED", notes[0])


class Facts(Base):
    def test_partial_comments_are_not_checked_for_that_pr_no_entry(self):
        for f in (facts(reads="not checked", not_checked=["reads"], not_checked_why={"reads": "only the last 3 of 5 comments were read"}),
                  facts(not_checked=["reads"]), facts(reads=None) | {"reads": None}):
            e, notes = read_tick.entries_of("7", f)
            self.assertEqual(e, [])
            self.assertTrue(notes[0].startswith("7: NOT CHECKED: the PR comments were not read in full"), notes)
        self.assertIn("only the last 3 of 5", read_tick.entries_of("7", facts(reads="not checked", not_checked=["reads"], not_checked_why={"reads": "only the last 3 of 5 comments were read"}))[1][0])
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": facts(reads="not checked", not_checked=["reads"])})], apply=True)
        self.assertEqual(rc, 2, out)
        self.assertEqual(k.bucket.updates, [])

    def test_a_ticket_key_that_the_facts_do_not_name_is_not_checked(self):
        e, notes = read_tick.entries_of("8", facts())
        self.assertEqual(e, [])
        self.assertIn("NOT CHECKED", notes[0])

    def test_a_pr_author_that_is_not_a_name_gives_no_pass(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": facts(pr_author="not checked")})], apply=True)
        self.assertEqual(rc, 2, out)
        self.assertEqual(k.bucket.updates, [])

    def test_a_row_at_stage_1_or_7_is_skipped_and_2_to_6_are_written(self):
        for st, written in ((0, 0), (1, 0), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 0), (8, 0)):
            k = self.kvl({"7": row(stage=st)})
            out, rc = cli.run(k, [self.file({"7": facts()})], apply=True)
            self.assertEqual((rc, len(k.bucket.updates)), (0, written), (st, out))
            if not written:
                self.assertIn("skipped: KV stage %s is not 2 to 6" % st, out[0])

    def test_the_stage_set_equals_the_collectors(self):
        src = open(os.path.join(HERE, "..", "..", "tools", "gh_facts_collect.py")).read()
        m = re.search(r'rows\[t\]\["stage"\] not in \(([0-9, ]+)\)', src)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(int(x) for x in m.group(1).split(",")), read_tick.STAGES)

    def test_facts_for_another_head_than_the_row_are_skipped(self):
        k = self.kvl({"7": row(gh_state=dict(head_sha="b" * 40))})
        out, rc = cli.run(k, [self.file({"7": facts()})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, []), out)
        self.assertIn("skipped: facts are for head aaaaaaaa, the row's head is bbbbbbbb", out[0])

    def test_read_record_becomes_a_qa_read_with_a_made_id(self):
        rr = {"sha8": H8, "head": HEAD, "verdict": "APPROVE", "by": "Reader", "commenter": "Reader", "at": 1577836800}
        got = read_tick.qa_reads_of(row(read_record=rr))
        self.assertEqual(got, [{"sha8": H8, "head": HEAD, "verdict": "APPROVE", "reader": "Reader", "id": "rr:%s:1577836800" % H8, "ts": 1577836800}])
        self.assertEqual(qa_reads._good(got[0], ("APPROVE", "CHANGES")), None)      # qa_reads takes it
        self.assertEqual(read_tick.qa_reads_of(row(read_record=dict(rr, at="2020-01-01T00:00:00Z")))[0]["ts"], 1577836800)
        self.assertEqual(read_tick.qa_reads_of(row(read_record=dict(rr, at=1577836800.9)))[0]["id"], "rr:%s:1577836800" % H8)

    def test_no_read_record_or_a_bad_at_gives_an_empty_list(self):
        rr = {"sha8": H8, "head": HEAD, "verdict": "APPROVE", "by": "Reader", "commenter": "Reader", "at": 5}
        for bad in (None, "x", [], {}, dict(rr, at=None), dict(rr, at="soon"), dict(rr, at=0), dict(rr, at=-5), dict(rr, at=True), dict(rr, at=float("nan")),
                    dict(rr, verdict="MAYBE"), dict(rr, by=""), dict(rr, by=None), dict(rr, sha8="")):
            self.assertEqual(read_tick.qa_reads_of(row(read_record=bad)), [], bad)
        self.assertEqual(read_tick.qa_reads_of(row()), [])
        self.assertEqual(read_tick.qa_reads_of(None), [])


class Retract(Base):
    """A RETRACTED comment cancels its own named reader's earlier APPROVE in the entries (rule of live_gates._read); read_record, gh_facts and live_gates are not touched."""
    T2 = "2020-01-01T00:20:00Z"

    def rb(self, who="Reader"):
        return "READ 12 %s RETRACTED (%s, took it back)" % (H8, who)

    def seq(self, *cs):
        return facts(reads=list(cs))

    def hc(self):      # reader H: CHANGES at T0
        return comment(1, login="Reader-H", body="READ 12 %s CHANGES (Reader-H, no)" % H8, at=T0)

    def ra(self, at=T1):
        return comment(2, login="Reader-R", body="READ 12 %s APPROVE (Reader-R, ok)" % H8, at=at)

    def test_changes_then_approve_then_retracted_stores_the_changes(self):
        f = self.seq(self.hc(), self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        e, notes = read_tick.entries_of("7", f)
        self.assertEqual((notes, [x["comment"]["id"] for x in e]), ([], [1]))
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)
        self.assertEqual(rc, 0, out)
        self.assertEqual(k.bucket.row("7")["read_record"]["verdict"], "CHANGES")
        self.assertEqual(k.bucket.row("7")["read_record"]["by"], "Reader-H")

    def test_approve_then_retracted_alone_gives_no_entry_and_a_not_checked_line_rc_2(self):
        f = self.seq(self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        e, notes = read_tick.entries_of("7", f)
        self.assertEqual(e, [])
        self.assertEqual(notes, ["7: NOT CHECKED: 1 APPROVE retracted, no standing read: stored record, if any, is left as it is"])
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, []), out)

    def test_a_stored_record_stays_as_it_is_when_all_reads_are_retracted(self):
        old = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-R", "commenter": "Reader-R", "at": 1577836800}
        k = self.kvl({"7": row(read_record=old)})
        f = self.seq(self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("7")["read_record"]), (2, [], old), out)
        self.assertTrue(any("left as it is" in x for x in out))

    def test_entries_and_cancelled_lists_the_cancelled_approve_identity_and_entries_of_is_its_front(self):
        f = self.seq(self.hc(), self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        e, notes, gone = read_tick.entries_and_cancelled("7", f)
        self.assertEqual((e, notes), read_tick.entries_of("7", f))
        self.assertEqual(gone, [("Reader-R", H8, T1, comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2), "Reader-R")])
        self.assertEqual(read_tick.entries_and_cancelled("7", self.seq(self.hc()))[2], [])
        self.assertEqual(read_tick.entries_and_cancelled("8", f)[2], [])

    def test_stored_record_matching_the_retracted_approve_with_a_survivor_is_replaced_in_the_tick(self):
        old = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-R", "commenter": "Reader-R", "at": 1577837400}      # = T1
        k = self.kvl({"7": row(read_record=old)})
        f = self.seq(self.hc(), self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)
        self.assertEqual((rc, k.bucket.row("7")["read_record"]["by"]), (0, "Reader-H"), out)
        self.assertFalse(any("nothing replaces it" in x for x in out))

    BADS = (("repost marker", "READ 12 %s APPROVE (repost)" % H8), ("no reader name", "READ 12 %s APPROVE" % H8), ("name with a space", "READ 12 %s APPROVE (Reader X, ok)" % H8))

    def stuck(self, bad_body, apply=True):
        old = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-R", "commenter": "Reader-R", "at": 1577837400}      # = T1
        k = self.kvl({"7": row(read_record=old)})
        f = self.seq(self.ra(), comment(4, login="Reader-X", body=bad_body, at="2020-01-01T00:15:00Z"), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        return k, f, old

    def test_survivor_lines_the_writer_rejects_do_not_keep_the_retracted_approve(self):
        for why, body in self.BADS:
            k, f, old = self.stuck(body)
            self.assertEqual([x["comment"]["id"] for x in read_tick.entries_of("7", f)[0]], [4], why)      # the rejected line is a survivor
            out, rc = cli.run(k, [self.file({"7": f})], apply=True)
            rr = k.bucket.row("7")["read_record"]
            self.assertEqual((rr["verdict"], rr["by"], rr["at"]), ("CHANGES", "Reader-R", 1577837400 + 600), (why, out))
            self.assertEqual(k.bucket.updates, ["7"], why)
            self.assertIn("7: retracted: APPROVE of Reader-R replaced by a CHANGES record by Reader-R (retraction comment 3)", out, why)
            self.assertNotEqual(qa_reads.read_line("7", HEAD, read_tick.qa_reads_of(k.bucket.row("7")), "Builder")["line"]["result"], "pass", why)
            for _ in range(2):      # ticks 3 and 4: stable, no second write
                out, rc = cli.run(k, [self.file({"7": f})], apply=True)
                self.assertEqual((k.bucket.updates, k.bucket.row("7")["read_record"]["verdict"]), (["7"], "CHANGES"), (why, out))
                self.assertFalse(any("retracted:" in x for x in out), (why, out))

    def test_survivor_rejected_dry_run_says_would_write_and_writes_nothing(self):
        for why, body in self.BADS:
            k, f, old = self.stuck(body)
            out, rc = cli.run(k, [self.file({"7": f})])
            self.assertEqual((k.bucket.updates, k.bucket.row("7")["read_record"]), ([], old), why)
            self.assertIn("7: retracted: APPROVE of Reader-R replaced by a CHANGES record by Reader-R (retraction comment 3)", out, why)
            self.assertIn("7: would write read_record CHANGES on %s" % H8, out, why)

    def test_good_survivor_dry_run_prints_no_second_retracted_line(self):
        old = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-R", "commenter": "Reader-R", "at": 1577837400}
        k = self.kvl({"7": row(read_record=old)})
        f = self.seq(self.hc(), self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        out, rc = cli.run(k, [self.file({"7": f})])
        self.assertEqual((k.bucket.updates, [x for x in out if "retracted:" in x], [x for x in out if "would write" in x]), ([], [], ["7: would write read_record CHANGES on %s" % H8]), out)

    def test_survivor_rejected_and_a_stored_record_that_is_not_the_retracted_one_is_left_alone(self):
        other = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-C", "commenter": "Reader-C", "at": 1577837400}
        for why, body in self.BADS:
            k, f, _ = self.stuck(body)
            k = self.kvl({"7": row(read_record=other)})
            out, rc = cli.run(k, [self.file({"7": f})], apply=True)
            self.assertEqual((k.bucket.updates, k.bucket.row("7")["read_record"]), ([], other), (why, out))
            self.assertFalse(any("retracted:" in x for x in out), why)

    def test_retraction_entry_is_a_changes_by_the_retracter_only_for_the_exact_stored_approve(self):
        f = self.seq(self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        _, _, gone = read_tick.entries_and_cancelled("7", f)
        stored = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-R", "commenter": "Reader-R", "at": 1577837400}
        e, line = read_tick.retraction_entry("7", f, gone, stored)
        self.assertEqual((e["comment"]["id"], e["comment"]["created_at"], e["comment"]["user"], e["comment"]["body"]), (3, self.T2, {"login": "Reader-R"}, "READ 12 %s CHANGES (Reader-R, retracted APPROVE)" % H8))
        self.assertEqual(line, "7: retracted: APPROVE of Reader-R replaced by a CHANGES record by Reader-R (retraction comment 3)")
        for bad in (dict(stored, at=1577837401), dict(stored, by="Reader-C"), dict(stored, verdict="CHANGES"), dict(stored, sha8="bbbbbbbb"), None):
            self.assertEqual(read_tick.retraction_entry("7", f, gone, bad), (None, None), bad)

    def test_no_survivor_stored_retracted_approve_becomes_a_changes_by_the_retracter_rc_0(self):
        old = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-R", "commenter": "Reader-R", "at": 1577837400}
        k = self.kvl({"7": row(read_record=old)})
        f = self.seq(self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)
        rr = k.bucket.row("7")["read_record"]
        self.assertEqual((rc, rr["verdict"], rr["by"], rr["commenter"], rr["at"], rr["sha8"]), (0, "CHANGES", "Reader-R", "Reader-R", 1577837400 + 600, H8), out)
        self.assertIn("7: retracted: APPROVE of Reader-R replaced by a CHANGES record by Reader-R (retraction comment 3)", out)
        self.assertFalse(any("NOT CHECKED" in x for x in out), out)
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)      # second tick: the stored CHANGES is not the retracted APPROVE, nothing more is written
        self.assertEqual((rc, len(k.bucket.updates)), (2, 1), out)

    def test_no_survivor_and_a_stored_record_that_is_not_the_retracted_one_writes_nothing(self):
        other = {"sha8": H8, "verdict": "APPROVE", "by": "Reader-C", "commenter": "Reader-C", "at": 1577837400}
        k = self.kvl({"7": row(read_record=other)})
        f = self.seq(self.ra(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        out, rc = cli.run(k, [self.file({"7": f})], apply=True)
        self.assertEqual((rc, k.bucket.updates, k.bucket.row("7")["read_record"]), (2, [], other), out)

    def test_a_retracted_from_a_reader_who_never_approved_is_harmless(self):
        f = self.seq(self.hc(), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2))
        e, notes = read_tick.entries_of("7", f)
        self.assertEqual((notes, [x["comment"]["id"] for x in e]), ([], [1]))

    def test_equal_time_the_retraction_wins_and_an_earlier_retraction_does_not_cancel(self):
        f = self.seq(self.hc(), self.ra(T1), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=T1))
        self.assertEqual([x["comment"]["id"] for x in read_tick.entries_of("7", f)[0]], [1])
        f = self.seq(self.hc(), self.ra(self.T2), comment(3, login="Reader-R", body=self.rb("Reader-R"), at=T1))
        self.assertEqual([x["comment"]["id"] for x in read_tick.entries_of("7", f)[0]], [1, 2])      # retraction older than the APPROVE: the fresh APPROVE counts

    def test_a_changes_is_never_cancelled_and_only_the_named_readers_approve_is(self):
        f = self.seq(self.ra(), comment(4, login="Reader-C", body="READ 12 %s APPROVE (Reader-C, ok)" % H8, at=T1),
                     comment(3, login="Reader-R", body=self.rb("Reader-R"), at=self.T2), comment(5, login="Reader-H", body=self.rb("Reader-H"), at=self.T2),
                     self.hc())
        self.assertEqual(sorted(x["comment"]["id"] for x in read_tick.entries_of("7", f)[0]), [1, 4])

    def test_a_relay_login_may_post_the_retraction_for_the_named_reader_but_a_stranger_may_not(self):
        f = self.seq(self.hc(), self.ra(), comment(3, login="dume", body=self.rb("Reader-R"), at=self.T2))
        self.assertEqual([x["comment"]["id"] for x in read_tick.entries_of("7", f)[0]], [1])
        f = self.seq(self.hc(), self.ra(), comment(3, login="Stranger", body=self.rb("Reader-R"), at=self.T2))
        e, notes = read_tick.entries_of("7", f)
        self.assertEqual([x["comment"]["id"] for x in e], [1, 2])
        self.assertTrue(any("skipped: RETRACTED comment 3" in n for n in notes), notes)

    def test_a_retracted_naming_the_author_owner_or_a_relay_is_refused_and_cancels_nothing(self):
        for who in ("Builder", "Owner-x", "dume"):
            f = self.seq(self.ra(), comment(3, login=who, body=self.rb(who), at=self.T2))
            e, notes = read_tick.entries_of("7", f, owner="Owner-x")
            self.assertEqual([x["comment"]["id"] for x in e], [2], who)
            self.assertTrue(any("REFUSED: RETRACTED comment 3" in n for n in notes), (who, notes))
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"7": self.seq(self.ra(), comment(3, login="Builder", body=self.rb("Builder"), at=self.T2))})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (1, ["7"]), out)

    def test_a_retracted_on_another_head_or_pr_is_ignored(self):
        for body in ("READ 12 bbbbbbbb RETRACTED (Reader-R, x)", "READ 99 %s RETRACTED (Reader-R, x)" % H8):
            f = self.seq(self.ra(), comment(3, login="Reader-R", body=body, at=self.T2))
            e, notes = read_tick.entries_of("7", f)
            self.assertEqual(([x["comment"]["id"] for x in e], notes), ([2], []), body)


class Tick(Base):
    def test_dry_run_writes_nothing_and_apply_writes_once_then_zero(self):
        k = self.kvl({"7": row()})
        p = self.file({"7": facts()})
        out, rc = cli.run(k, [p])
        self.assertEqual((rc, k.bucket.updates), (0, []))
        self.assertTrue(out[0].startswith("entry {"))
        self.assertIn("7: would write read_record APPROVE on %s" % H8, out)
        out, rc = cli.run(k, [p], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, ["7"]), out)
        out, rc = cli.run(k, [p], apply=True)
        self.assertEqual((rc, k.bucket.updates), (0, ["7"]), out)      # the second apply writes 0
        self.assertIn("no change", out[0])

    def test_a_failed_read_for_one_pr_does_not_stop_the_others(self):
        k = self.kvl({"7": row(), "8": row(pr=13), "9": row()})
        bad = self.file("{not json", "6-aaaaaaaa.json")
        good8 = self.file({"8": facts("8", pr=13, reads=[comment(body="READ 13 %s APPROVE (Reader, x)" % H8)])}, "8-aaaaaaaa.json")
        nc9 = self.file({"9": facts("9", reads="not checked", not_checked=["reads"])}, "9-aaaaaaaa.json")
        missing = os.path.join(self.tmp.name, "nope.json")
        out, rc = cli.run(k, [bad, missing, nc9, good8, self.file({"7": facts()})], apply=True)
        self.assertEqual(rc, 2, out)
        self.assertEqual(sorted(k.bucket.updates), ["7", "8"])
        self.assertTrue(any("6-aaaaaaaa.json: NOT CHECKED: facts file" in x for x in out))

    def test_a_ticket_with_no_kv_row_is_not_checked_and_the_rest_goes_on(self):
        k = self.kvl({"7": row()})
        out, rc = cli.run(k, [self.file({"5": facts("5")}, "5-aaaaaaaa.json"), self.file({"7": facts()})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, ["7"]), out)
        self.assertIn("5: NOT CHECKED: no KV row", out)

    def test_a_kv_read_that_raises_is_that_ticket_only(self):
        k = self.kvl({"7": row(), "8": row()})
        real = k.get

        def get(t):
            if t == "8":
                raise RuntimeError("boom")
            return real(t)
        k.get = get
        out, rc = cli.run(k, [self.file({"8": facts("8")}, "8-aaaaaaaa.json"), self.file({"7": facts()})], apply=True)
        self.assertEqual((rc, k.bucket.updates), (2, ["7"]), out)

    def test_main_needs_kv_and_opens_the_kv_only_through_the_one_way_in(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.main([]), 2)
        k = self.kvl({"7": row()})
        k.close = lambda: None
        out = io.StringIO()
        with mock.patch.object(kv_ledger, "cli_open", lambda by: k), contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["--kv", "--facts", self.file({"7": facts()}), "--apply"]), 0)
        self.assertEqual(k.bucket.updates, ["7"])
        with mock.patch.object(kv_ledger, "cli_open", lambda by: None), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["--kv", "--facts", "x.json"]), 2)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["--kv", "--facts-dir", os.path.join(self.tmp.name, "none")]), 2)

    def test_no_github_client_or_network_is_imported(self):
        root = Path(HERE, "..", "..")
        for f in (root / "engine" / "bifrost" / "read_tick.py", root / "tools" / "read_tick.py"):
            src = f.read_text()
            imports = re.findall(r"^\s*(?:from|import)\s+([\w.]+)", src, re.M)
            for bad in ("dume", "dume_client", "gh_facts_collect", "subprocess", "urllib", "requests", "http", "socket", "nats"):
                self.assertFalse([i for i in imports if i.split(".")[0] == bad], (f.name, bad))
            self.assertNotRegex(src, r"\bgh\s|subprocess|dume\s")


if __name__ == "__main__":
    unittest.main()
